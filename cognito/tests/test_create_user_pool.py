import re
from typing import Any

import boto3
import jwt
import pytest
import requests
from botocore.client import BaseClient
from fastapi.testclient import TestClient

from api import auth
from api.main import app
from api.tests import aws, tokens
from cognito import create_user_pool

CHOSEN = "the-tests-own-password"
GIVEN = ["--password", CHOSEN]


@pytest.fixture(autouse=True)
def on_moto(monkeypatch):
    monkeypatch.delenv("COGNITO_ENDPOINT", raising=False)
    with aws.offline(monkeypatch):
        yield


@pytest.fixture
def cognito():
    return boto3.client("cognito-idp")


def settings(capsys) -> dict[str, str]:
    """The settings the script says to put in .env."""
    return dict(re.findall(r"^([A-Z_]+)=(.+)$", capsys.readouterr().out, re.MULTILINE))


def usernames(cognito, pool_id: str) -> set[str]:
    users = cognito.list_users(UserPoolId=pool_id)["Users"]
    return {user["Username"] for user in users}


def sign_in(cognito, client_id: str, email: str, password: str = CHOSEN) -> str:
    """Sign in as the dashboard does, for the access token."""
    result = cognito.initiate_auth(
        ClientId=client_id,
        AuthFlow="USER_PASSWORD_AUTH",
        AuthParameters={"USERNAME": email, "PASSWORD": password},
    )
    return result["AuthenticationResult"]["AccessToken"]


def test_it_makes_the_pool_with_an_account_for_each_handler(cognito, capsys):
    create_user_pool.main(GIVEN)
    made = settings(capsys)
    pool_id = made["COGNITO_USER_POOL_ID"]
    assert usernames(cognito, pool_id) == set(tokens.EMAILS.values())
    pool = cognito.describe_user_pool(UserPoolId=pool_id)["UserPool"]
    assert pool["AdminCreateUserConfig"]["AllowAdminCreateUserOnly"] is True
    assert pool["UsernameConfiguration"] == {"CaseSensitive": False}
    client = cognito.describe_user_pool_client(
        UserPoolId=pool_id, ClientId=made["COGNITO_CLIENT_ID"]
    )["UserPoolClient"]
    assert "ClientSecret" not in client


def agents_client(cognito, made: dict[str, str]) -> dict[str, Any]:
    return cognito.describe_user_pool_client(
        UserPoolId=made["COGNITO_USER_POOL_ID"],
        ClientId=made["UNDERCOVER_AGENT_CLIENT_ID"],
    )["UserPoolClient"]


def test_it_makes_the_agents_client(cognito, capsys):
    """One that can only sign in as itself, for the agent's scope, and never as a
    user."""
    create_user_pool.main(GIVEN)
    client = agents_client(cognito, settings(capsys))
    assert client["ClientName"] == "undercover-agent"
    assert client["ClientSecret"]
    assert client["AllowedOAuthFlowsUserPoolClient"] is True
    assert client["AllowedOAuthFlows"] == ["client_credentials"]
    assert client["AllowedOAuthScopes"] == ["undercover/agent"]
    assert client["ExplicitAuthFlows"] == ["ALLOW_REFRESH_TOKEN_AUTH"]
    assert client["AccessTokenValidity"] == 1


def test_it_makes_the_scope_and_the_domain_the_token_endpoint_needs(cognito, capsys):
    create_user_pool.main(GIVEN)
    pool_id = settings(capsys)["COGNITO_USER_POOL_ID"]
    server = cognito.describe_resource_server(
        UserPoolId=pool_id, Identifier="undercover"
    )["ResourceServer"]
    assert [scope["ScopeName"] for scope in server["Scopes"]] == ["agent"]
    pool = cognito.describe_user_pool(UserPoolId=pool_id)["UserPool"]
    assert pool["Domain"] == f"undercover-{pool_id.split('_')[1].lower()}"


def test_the_secret_is_never_printed(cognito, capsys):
    create_user_pool.main(GIVEN)
    printed = capsys.readouterr()
    made = dict(re.findall(r"^([A-Z_]+)=(.+)$", printed.out, re.MULTILINE))
    secret = agents_client(cognito, made)["ClientSecret"]
    assert secret not in printed.out + printed.err


def test_a_second_run_makes_nothing_new(cognito, capsys, monkeypatch):
    create_user_pool.main(GIVEN)
    first = settings(capsys)
    called = []
    call = BaseClient._make_api_call

    def noted(client, operation, given):
        called.append(operation)
        return call(client, operation, given)

    monkeypatch.setattr(BaseClient, "_make_api_call", noted)
    create_user_pool.main(GIVEN)
    assert [name for name in called if name.startswith("Create")] == []
    assert settings(capsys) == first
    assert len(first) == 3
    assert len(cognito.list_user_pools(MaxResults=10)["UserPools"]) == 1
    pool_id = first["COGNITO_USER_POOL_ID"]
    clients = cognito.list_user_pool_clients(UserPoolId=pool_id, MaxResults=10)
    assert len(clients["UserPoolClients"]) == 2
    servers = cognito.list_resource_servers(UserPoolId=pool_id, MaxResults=10)
    assert len(servers["ResourceServers"]) == 1


def generated(capsys) -> tuple[str, str]:
    """The dashboard's client, and the password the script says it generated."""
    printed = capsys.readouterr().out
    [client_id] = re.findall(r"^COGNITO_CLIENT_ID=(.+)$", printed, re.MULTILINE)
    [password] = re.findall(r"password: (\S+)$", printed, re.MULTILINE)
    return client_id, password


def test_it_generates_the_password_every_handler_signs_in_with(cognito, capsys):
    create_user_pool.main([])
    client_id, password = generated(capsys)
    assert re.fullmatch(r"[A-Za-z0-9]{24}", password)
    for email in tokens.EMAILS.values():
        assert sign_in(cognito, client_id, email, password)


def test_each_run_generates_a_new_password_in_place_of_the_last(cognito, capsys):
    create_user_pool.main([])
    _, first = generated(capsys)
    create_user_pool.main([])
    client_id, second = generated(capsys)
    for email in tokens.EMAILS.values():
        assert sign_in(cognito, client_id, email, second)
        with pytest.raises(cognito.exceptions.NotAuthorizedException):
            sign_in(cognito, client_id, email, first)


def test_a_password_given_to_it_is_used_and_not_printed(cognito, capsys):
    create_user_pool.main(GIVEN)
    printed = capsys.readouterr().out
    assert CHOSEN not in printed
    [client_id] = re.findall(r"^COGNITO_CLIENT_ID=(.+)$", printed, re.MULTILINE)
    assert sign_in(cognito, client_id, tokens.EMAILS["HND-01"])


def test_it_adds_the_handlers_to_the_pool_it_is_given(cognito):
    """Not to another with our name, which finding it by name could give."""
    first, ours = [create_user_pool.create_pool(cognito) for _ in range(2)]
    for pool_id, other in [(ours, first), (first, ours)]:
        before = usernames(cognito, other)
        create_user_pool.main(["--pool", pool_id, *GIVEN])
        assert usernames(cognito, pool_id) == set(tokens.EMAILS.values())
        assert usernames(cognito, other) == before
    assert len(cognito.list_user_pools(MaxResults=10)["UserPools"]) == 2


def test_it_prints_who_signs_in_but_not_a_password_it_was_given(capsys):
    """The deploy runs it where what it prints is kept in a log."""
    create_user_pool.main(GIVEN)
    printed = capsys.readouterr().out
    assert CHOSEN not in printed
    for email in tokens.EMAILS.values():
        assert email in printed


def test_it_prints_a_password_it_generated(capsys):
    create_user_pool.main([])
    printed = capsys.readouterr().out
    assert len(re.findall(r"password: [A-Za-z0-9]{24}$", printed, re.MULTILINE)) == 1


def test_it_refuses_an_empty_password(cognito, capsys):
    with pytest.raises(SystemExit):
        create_user_pool.main(["--password", ""])
    assert "--password" in capsys.readouterr().err
    assert cognito.list_user_pools(MaxResults=10)["UserPools"] == []


class MotoKeys:
    """moto's public keys, from the pool's address. PyJWKClient fetches them with
    urllib, which moto doesn't answer."""

    def get_signing_key_from_jwt(self, token: str) -> jwt.PyJWK:
        found = requests.get(auth.keys_url(), timeout=5).json()
        keys = jwt.PyJWKSet.from_dict(found)
        return keys[jwt.get_unverified_header(token)["kid"]]


def test_the_backend_finds_each_handler_who_signs_in_to_it(
    cognito, capsys, monkeypatch
):
    aws.seeded()
    create_user_pool.main(GIVEN)
    made = settings(capsys)
    for name, value in made.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(auth, "keys", MotoKeys)
    for handler_id, email in tokens.EMAILS.items():
        token = sign_in(cognito, made["COGNITO_CLIENT_ID"], email)
        me = TestClient(app).get("/api/me", headers=tokens.bearer(token))
        assert me.json()["handler_id"] == handler_id
