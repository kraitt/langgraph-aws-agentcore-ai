"""Create the Cognito user pool our handlers and the agent sign in to, in the AWS CLI's
account and region, with an account for each handler in data/handlers.json and an app
client each for the dashboard and the agent, and print the settings for .env:

    uv run --env-file .env -m cognito.create_user_pool

Each account's username is the handler's email, which the backend finds them by, and
they all sign in with one password, which it generates and prints. Nothing else keeps
that password, so note it down. Run it again to add a handler or to set the passwords
again: it makes only what's missing, but every handler gets the new password. To choose
the password, or keep the one they have, give it with --password '<password>', and it
isn't printed. The agent's client has a secret, which stays in Cognito: the agent reads
it there.

`cdk deploy` runs this as its last step, with the id of the stack's own pool as --pool.
"""

import argparse
import secrets
import string
from contextlib import suppress
from typing import Any

import boto3

from api import db

POOL = "undercover-handlers"
CLIENT = "undercover-frontend"
AGENT_CLIENT = "undercover-agent"
RESOURCE_SERVER = "undercover"
SCOPE = "agent"

PASSWORD_LENGTH = 24
PASSWORD_CHARACTERS = string.ascii_letters + string.digits


def find_pool(cognito: Any) -> str | None:
    """Our pool's id, if it's been made."""
    pages = cognito.get_paginator("list_user_pools").paginate(MaxResults=60)
    pools = (pool for page in pages for pool in page["UserPools"])
    return next((pool["Id"] for pool in pools if pool["Name"] == POOL), None)


def create_pool(cognito: Any) -> str:
    """A pool with no sign-up and no password resets, since we add each handler."""
    made = cognito.create_user_pool(
        PoolName=POOL,
        AdminCreateUserConfig={"AllowAdminCreateUserOnly": True},
        UsernameConfiguration={"CaseSensitive": False},
        AccountRecoverySetting={
            "RecoveryMechanisms": [{"Name": "admin_only", "Priority": 1}]
        },
        Policies={
            "PasswordPolicy": {
                "MinimumLength": 8,
                "RequireUppercase": False,
                "RequireLowercase": False,
                "RequireNumbers": False,
                "RequireSymbols": False,
            }
        },
    )
    return made["UserPool"]["Id"]


def add_domain(cognito: Any, pool_id: str) -> None:
    """The domain the pool gives the agent its tokens at, if there's none, named for the
    pool's id so that the agent can work it out."""
    if "Domain" not in cognito.describe_user_pool(UserPoolId=pool_id)["UserPool"]:
        domain = f"undercover-{pool_id.split('_')[1].lower()}"
        cognito.create_user_pool_domain(UserPoolId=pool_id, Domain=domain)


def add_scope(cognito: Any, pool_id: str) -> None:
    """The scope undercover/agent, if there's none, which marks a token as the
    agent's."""
    found = cognito.list_resource_servers(UserPoolId=pool_id, MaxResults=50)
    if RESOURCE_SERVER not in [s["Identifier"] for s in found["ResourceServers"]]:
        cognito.create_resource_server(
            UserPoolId=pool_id,
            Identifier=RESOURCE_SERVER,
            Name=RESOURCE_SERVER,
            Scopes=[
                {"ScopeName": SCOPE, "ScopeDescription": "Work claims as our agent"}
            ],
        )


def find_client(cognito: Any, pool_id: str, name: str) -> str | None:
    """An app client's id, if it's been made."""
    found = cognito.list_user_pool_clients(UserPoolId=pool_id, MaxResults=60)
    clients = found["UserPoolClients"]
    return next((c["ClientId"] for c in clients if c["ClientName"] == name), None)


def create_client(cognito: Any, pool_id: str) -> str:
    """The dashboard's app client, with no secret, since a browser can't keep one."""
    made = cognito.create_user_pool_client(
        UserPoolId=pool_id,
        ClientName=CLIENT,
        GenerateSecret=False,
        ExplicitAuthFlows=["ALLOW_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"],
        PreventUserExistenceErrors="ENABLED",
    )
    return made["UserPoolClient"]["ClientId"]


def create_agent_client(cognito: Any, pool_id: str) -> str:
    """The agent's app client, which signs in as itself with its secret, and is the only
    one given the agent's scope. Cognito would let users sign in through it too if
    ExplicitAuthFlows were left out."""
    made = cognito.create_user_pool_client(
        UserPoolId=pool_id,
        ClientName=AGENT_CLIENT,
        GenerateSecret=True,
        AllowedOAuthFlowsUserPoolClient=True,
        AllowedOAuthFlows=["client_credentials"],
        AllowedOAuthScopes=[f"{RESOURCE_SERVER}/{SCOPE}"],
        ExplicitAuthFlows=["ALLOW_REFRESH_TOKEN_AUTH"],
        AccessTokenValidity=1,  # In hours.
    )
    return made["UserPoolClient"]["ClientId"]


def add_handler(cognito: Any, pool_id: str, email: str, password: str) -> None:
    """An account for a handler, if there's none, with a password that lasts."""
    account = {"UserPoolId": pool_id, "Username": email}
    with suppress(cognito.exceptions.UsernameExistsException):
        cognito.admin_create_user(**account, MessageAction="SUPPRESS")
    cognito.admin_set_user_password(**account, Password=password, Permanent=True)


def generate_password() -> str:
    """A random password of letters and digits, which are easy to copy and to type."""
    return "".join(secrets.choice(PASSWORD_CHARACTERS) for _ in range(PASSWORD_LENGTH))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="uv run -m cognito.create_user_pool")
    parser.add_argument(
        "--password",
        help="the password every handler signs in with, in place of a generated one",
    )
    parser.add_argument(
        "--pool", help="the id of the pool to use, in place of finding or making ours"
    )
    options = parser.parse_args(argv)
    given = options.password
    if given == "":
        parser.error("--password is empty")
    password = given or generate_password()
    cognito = boto3.client("cognito-idp")
    pool_id = options.pool or find_pool(cognito) or create_pool(cognito)
    add_domain(cognito, pool_id)
    add_scope(cognito, pool_id)
    client_id = find_client(cognito, pool_id, CLIENT) or create_client(cognito, pool_id)
    agent_client_id = find_client(
        cognito, pool_id, AGENT_CLIENT
    ) or create_agent_client(cognito, pool_id)
    for handler in db.load("handlers.json"):
        add_handler(cognito, pool_id, handler["email"], password)
        print(f"{handler['name']} signs in as {handler['email']}")
    if not given:
        print(f"They all sign in with this password: {password}")
    print("\nThe settings for .env:\n")
    print(f"COGNITO_USER_POOL_ID={pool_id}")
    print(f"COGNITO_CLIENT_ID={client_id}")
    print(f"UNDERCOVER_AGENT_CLIENT_ID={agent_client_id}")


if __name__ == "__main__":
    main()
