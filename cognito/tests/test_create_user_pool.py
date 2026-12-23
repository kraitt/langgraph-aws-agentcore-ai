import re
import runpy
import secrets
import string
import sys
from typing import Any

import boto3
import jwt
import pytest
import requests
from botocore.client import BaseClient
from botocore.exceptions import ClientError
from botocore.stub import Stubber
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


def test_it_finds_our_pool_after_a_full_page_of_others(cognito, capsys):
    """Cognito lists at most 60 pools at a time."""
    for number in range(60):
        cognito.create_user_pool(PoolName=f"another-{number}")
    ours = create_user_pool.create_pool(cognito)
    create_user_pool.main(GIVEN)
    assert settings(capsys)["COGNITO_USER_POOL_ID"] == ours


def test_it_leaves_a_pool_of_another_name_alone(cognito, capsys):
    another = cognito.create_user_pool(PoolName="undercover-handlers-old")
    another_id = another["UserPool"]["Id"]
    create_user_pool.main(GIVEN)
    assert settings(capsys)["COGNITO_USER_POOL_ID"] != another_id
    assert usernames(cognito, another_id) == set()


def test_it_makes_only_what_a_half_made_pool_is_missing(cognito, capsys):
    """As when an earlier run stopped before the agent's client."""
    pool_id = create_user_pool.create_pool(cognito)
    client_id = create_user_pool.create_client(cognito, pool_id)
    create_user_pool.main(GIVEN)
    made = settings(capsys)
    assert made["COGNITO_USER_POOL_ID"] == pool_id
    assert made["COGNITO_CLIENT_ID"] == client_id
    assert agents_client(cognito, made)["ClientName"] == "undercover-agent"
    clients = cognito.list_user_pool_clients(UserPoolId=pool_id, MaxResults=10)
    assert len(clients["UserPoolClients"]) == 2


def test_it_keeps_the_domain_a_pool_has(cognito):
    pool_id = create_user_pool.create_pool(cognito)
    cognito.create_user_pool_domain(UserPoolId=pool_id, Domain="chosen-by-hand")
    create_user_pool.main(["--pool", pool_id, *GIVEN])
    pool = cognito.describe_user_pool(UserPoolId=pool_id)["UserPool"]
    assert pool["Domain"] == "chosen-by-hand"


def test_it_adds_our_scope_beside_another_resource_server(cognito):
    pool_id = create_user_pool.create_pool(cognito)
    cognito.create_resource_server(
        UserPoolId=pool_id, Identifier="another", Name="another"
    )
    create_user_pool.main(["--pool", pool_id, *GIVEN])
    found = cognito.list_resource_servers(UserPoolId=pool_id, MaxResults=10)
    identifiers = {server["Identifier"] for server in found["ResourceServers"]}
    assert identifiers == {"another", "undercover"}


def test_the_dashboards_client_signs_users_in_and_no_more(cognito, capsys):
    """And doesn't say whether it was the email or the password that was wrong."""
    create_user_pool.main(GIVEN)
    made = settings(capsys)
    client = cognito.describe_user_pool_client(
        UserPoolId=made["COGNITO_USER_POOL_ID"], ClientId=made["COGNITO_CLIENT_ID"]
    )["UserPoolClient"]
    assert client["ClientName"] == "undercover-frontend"
    assert set(client["ExplicitAuthFlows"]) == {
        "ALLOW_USER_PASSWORD_AUTH",
        "ALLOW_REFRESH_TOKEN_AUTH",
    }
    assert client["PreventUserExistenceErrors"] == "ENABLED"
    assert "AllowedOAuthScopes" not in client


def test_a_handler_cannot_reset_their_own_password(cognito, capsys):
    create_user_pool.main(GIVEN)
    client_id = settings(capsys)["COGNITO_CLIENT_ID"]
    with pytest.raises(cognito.exceptions.NotAuthorizedException):
        cognito.forgot_password(ClientId=client_id, Username=tokens.EMAILS["HND-01"])


def test_a_password_can_be_eight_letters_of_one_case(cognito, capsys):
    create_user_pool.main(["--password", "abcdefgh"])
    client_id = settings(capsys)["COGNITO_CLIENT_ID"]
    assert sign_in(cognito, client_id, tokens.EMAILS["HND-01"], "abcdefgh")


@pytest.mark.parametrize("password", ["ABCDEFGH", "12345678"])
def test_a_password_needs_no_lower_case_letters(cognito, capsys, password):
    create_user_pool.main(["--password", password])
    client_id = settings(capsys)["COGNITO_CLIENT_ID"]
    assert sign_in(cognito, client_id, tokens.EMAILS["HND-01"], password)


def test_a_password_of_seven_characters_is_refused(cognito):
    with pytest.raises(cognito.exceptions.InvalidPasswordException):
        create_user_pool.main(["--password", "abcdefg"])


def test_it_picks_each_character_of_a_password_with_secrets(monkeypatch):
    """From every letter and digit, and not with random, which can be guessed."""
    offered = []

    def last(characters):
        offered.append(set(characters))
        return characters[-1]

    monkeypatch.setattr(secrets, "choice", last)
    assert create_user_pool.generate_password() == "9" * 24
    assert offered == [{*string.ascii_letters, *string.digits}] * 24


def test_it_names_the_pool_as_later_runs_look_for_it(cognito, capsys):
    """Under another name, they'd miss a pool that's in use and make a second."""
    create_user_pool.main(GIVEN)
    pool_id = settings(capsys)["COGNITO_USER_POOL_ID"]
    pool = cognito.describe_user_pool(UserPoolId=pool_id)["UserPool"]
    assert pool["Name"] == "undercover-handlers"


def test_the_domain_is_in_lower_case(cognito):
    """Cognito's pool ids have capitals, which a domain can't. moto's have none, so
    this answers for it."""
    pool_id = "eu-west-2_AbCdEf123"
    with Stubber(cognito) as stubber:
        stubber.add_response(
            "describe_user_pool", {"UserPool": {}}, {"UserPoolId": pool_id}
        )
        stubber.add_response(
            "create_user_pool_domain",
            {},
            {"UserPoolId": pool_id, "Domain": "undercover-abcdef123"},
        )
        create_user_pool.add_domain(cognito, pool_id)
        stubber.assert_no_pending_responses()


def test_it_finds_our_scope_after_another_resource_server(cognito):
    pool_id = create_user_pool.create_pool(cognito)
    cognito.create_resource_server(
        UserPoolId=pool_id, Identifier="another", Name="another"
    )
    for _ in range(2):  # Making it again would fail.
        create_user_pool.add_scope(cognito, pool_id)
    found = cognito.list_resource_servers(UserPoolId=pool_id, MaxResults=10)
    assert len(found["ResourceServers"]) == 2


def test_it_prints_the_id_of_the_pool_it_is_given(cognito, capsys):
    """And not of another with our name, which finding it by name could give."""
    for pool_id in [create_user_pool.create_pool(cognito) for _ in range(2)]:
        create_user_pool.main(["--pool", pool_id, *GIVEN])
        assert settings(capsys)["COGNITO_USER_POOL_ID"] == pool_id


def test_it_makes_no_pool_in_place_of_one_that_is_not_there(cognito, capsys):
    with pytest.raises(cognito.exceptions.ResourceNotFoundException):
        create_user_pool.main(["--pool", "eu-west-2_missing", *GIVEN])
    assert capsys.readouterr().out == ""
    assert cognito.list_user_pools(MaxResults=10)["UserPools"] == []


def test_a_later_run_adds_a_new_handler(cognito, capsys, monkeypatch):
    create_user_pool.main(GIVEN)
    capsys.readouterr()
    new = {"name": "New Handler", "email": "new.handler@example.com"}
    handlers = [*create_user_pool.db.load("handlers.json"), new]
    monkeypatch.setattr(create_user_pool.db, "load", lambda name: handlers)
    create_user_pool.main(GIVEN)
    printed = capsys.readouterr().out
    assert "New Handler signs in as new.handler@example.com" in printed
    made = dict(re.findall(r"^([A-Z_]+)=(.+)$", printed, re.MULTILINE))
    expected = {*tokens.EMAILS.values(), new["email"]}
    assert usernames(cognito, made["COGNITO_USER_POOL_ID"]) == expected
    assert sign_in(cognito, made["COGNITO_CLIENT_ID"], new["email"])


def test_it_emails_no_one_about_their_account(monkeypatch):
    actions = []
    call = BaseClient._make_api_call

    def noted(client, operation, given):
        if operation == "AdminCreateUser":
            actions.append(given.get("MessageAction"))
        return call(client, operation, given)

    monkeypatch.setattr(BaseClient, "_make_api_call", noted)
    create_user_pool.main(GIVEN)
    assert actions == ["SUPPRESS"] * len(tokens.EMAILS)


def test_it_stops_when_an_account_cannot_be_made(capsys, monkeypatch):
    """Only an account that's there already is passed over."""
    call = BaseClient._make_api_call

    def refused(client, operation, given):
        if operation == "AdminCreateUser":
            error = {"Code": "TooManyRequestsException", "Message": "Slow down"}
            raise client.exceptions.TooManyRequestsException(
                {"Error": error}, operation
            )
        return call(client, operation, given)

    monkeypatch.setattr(BaseClient, "_make_api_call", refused)
    with pytest.raises(ClientError, match="TooManyRequestsException"):
        create_user_pool.main(GIVEN)
    assert capsys.readouterr().out == ""


def test_it_runs_as_a_script_with_the_options_on_its_command_line(
    cognito, capsys, monkeypatch
):
    monkeypatch.setattr(sys, "argv", ["create_user_pool", *GIVEN])
    runpy.run_path(create_user_pool.__file__, run_name="__main__")
    client_id = settings(capsys)["COGNITO_CLIENT_ID"]
    assert sign_in(cognito, client_id, tokens.EMAILS["HND-01"])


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
