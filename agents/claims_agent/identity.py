"""The agent's own sign-in: an access token from our Cognito user pool, which the agent
asks for as its app client, with OAuth's client credentials grant. It reads the client's
secret from Cognito with its AWS credentials, so no file or setting holds it.
"""

import os
import threading
import time
from typing import Any

import boto3
import httpx

SCOPE = "undercover/agent"
RENEW = 5 * 60  # A token is renewed once it has fewer seconds left than this.
TIMEOUT = 30


class SignInFailed(Exception):
    """Cognito wouldn't give the agent a token."""


class Kept:
    """The token in use, and when it ends."""

    token = ""
    ends = 0.0


kept = Kept()
lock = threading.Lock()


def token() -> str:
    """The agent's access token, which every claim agent in the process shares."""
    with lock:
        if kept.ends - time.time() < RENEW:
            renew()
        return kept.token


def renew() -> None:
    asked = time.time()
    with client() as http:
        response = http.post(
            token_url(),
            data={"grant_type": "client_credentials", "scope": SCOPE},
            auth=(os.environ["UNDERCOVER_AGENT_CLIENT_ID"], client_secret()),
        )
    if response.is_error:
        raise SignInFailed(f"Cognito refused the agent's sign-in: {response.text}")
    given = response.json()
    kept.token = given["access_token"]
    kept.ends = asked + given["expires_in"]


def client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT)


def client_secret() -> str:
    """The agent's app client's secret, read each time, since it may be changed."""
    found = cognito().describe_user_pool_client(
        UserPoolId=os.environ["COGNITO_USER_POOL_ID"],
        ClientId=os.environ["UNDERCOVER_AGENT_CLIENT_ID"],
    )
    return found["UserPoolClient"]["ClientSecret"]


def cognito() -> Any:
    """Cognito in the pool's own region, which may not be the agent's."""
    region, _ = pool()
    return boto3.Session().client("cognito-idp", region_name=region)


def token_url() -> str:
    """The pool's token endpoint, at the domain cognito/create_user_pool.py makes."""
    region, name = pool()
    domain = f"undercover-{name.lower()}.auth.{region}.amazoncognito.com"
    return f"https://{domain}/oauth2/token"


def pool() -> tuple[str, str]:
    """The pool's region and its own name, the two parts of its id."""
    region, name = os.environ["COGNITO_USER_POOL_ID"].split("_")
    return region, name
