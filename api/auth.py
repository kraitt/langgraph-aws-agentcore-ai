"""Who is calling. Every request carries an access token from our Cognito user pool,
which the backend checks against the pool's public keys. No secret is needed: Cognito
signs with a private key and publishes the public one. A handler's token, from the
dashboard's app client, has their email as its username. The agent's, from an app client
of its own, has the scope undercover/agent and no username, so neither stands in for the
other.
"""

import os
from dataclasses import dataclass
from functools import cache
from typing import Annotated, Any

import jwt
from boto3.dynamodb.conditions import Key
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.security.utils import get_authorization_scheme_param

from api import store
from api.models import Handler

SIGN_IN = "Sign in as a handler to do this."
THE_AGENTS = "Only the agent may do this."
AGENT_SCOPE = "undercover/agent"  # Cognito gives it to the agent's app client alone.

bearer = HTTPBearer(auto_error=False, description="A handler's Cognito access token")


def issuer() -> str:
    """Our user pool's address, which its tokens name. A pool's id starts with its
    region."""
    pool_id = os.environ["COGNITO_USER_POOL_ID"]
    region = pool_id.split("_")[0]
    return f"https://cognito-idp.{region}.amazonaws.com/{pool_id}"


def keys_url() -> str:
    """Where the pool's public keys are: at Cognito, or COGNITO_ENDPOINT's
    stand-in."""
    pool = issuer()
    if endpoint := os.getenv("COGNITO_ENDPOINT"):
        pool = f"{endpoint.rstrip('/')}/{os.environ['COGNITO_USER_POOL_ID']}"
    return f"{pool}/.well-known/jwks.json"


@cache
def keys() -> jwt.PyJWKClient:
    """The pool's public keys, fetched once and cached."""
    return jwt.PyJWKClient(keys_url())


def verified(token: str) -> dict[str, Any]:
    """What an access token our pool signed says, or a PyJWTError. An ID token won't
    do: a user may change the email in it, and never a username."""
    key = keys().get_signing_key_from_jwt(token)
    claims: dict[str, Any] = jwt.decode(
        token,
        key.key,
        algorithms=["RS256"],
        issuer=issuer(),
        options={"require": ["exp", "iss", "client_id", "token_use"]},
    )
    kind = claims["token_use"]
    if kind != "access":
        raise jwt.InvalidTokenError("Not an access token")
    return claims


def username(token: str) -> str:
    """The username in an access token our pool signed for our dashboard, or a 401."""
    try:
        claims = verified(token)
    except jwt.PyJWTError:
        raise unauthorized() from None
    ours = claims["client_id"] == os.environ["COGNITO_CLIENT_ID"]
    if not ours or "username" not in claims:
        raise unauthorized()
    return claims["username"]


def is_agent(token: str) -> bool:
    """Whether a token is the agent's own."""
    try:
        claims = verified(token)
    except jwt.PyJWTError:
        return False
    return "username" not in claims and AGENT_SCOPE in claims.get("scope", "").split()


def unauthorized(detail: str = SIGN_IN) -> HTTPException:
    return HTTPException(401, detail, headers={"WWW-Authenticate": "Bearer"})


def find_handler(token: str) -> Handler:
    """The handler a token belongs to, or a 401."""
    found = store.query("handlers", Key("email").eq(username(token)), index="by_email")
    if not found:
        raise unauthorized()
    return Handler.model_validate(found[0]["data"])


@dataclass
class SignIn:
    """The handler signed in, and their token, which a route may pass on to the
    Copilot, or to the agent on a laptop, but never keeps."""

    handler: Handler
    token: str


def sign_in(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> SignIn:
    """The handler signed in and their token, or a 401."""
    if credentials is None:
        raise unauthorized()
    return SignIn(find_handler(credentials.credentials), credentials.credentials)


def signed_in(given: Annotated[SignIn, Depends(sign_in)]) -> Handler:
    """The handler signed in, from the request's token, or a 401."""
    return given.handler


SignedIn = Annotated[Handler, Depends(signed_in)]
SignedInWithToken = Annotated[SignIn, Depends(sign_in)]


# The guards below read the header themselves, so they add no inputs and no security
# scheme to an operation in the API document, which the Gateway makes tools from.


def carried(request: Request) -> str:
    """The token a request carries, or nothing, which is no one's."""
    scheme, token = get_authorization_scheme_param(request.headers.get("Authorization"))
    return token if scheme.lower() == "bearer" else ""


def agent_only(request: Request) -> None:
    """Refuse a request without the agent's token."""
    if not is_agent(carried(request)):
        raise unauthorized(THE_AGENTS)


def agent_or_handler(request: Request) -> None:
    """Refuse a request with neither the agent's token nor a handler's."""
    token = carried(request)
    if not is_agent(token):
        find_handler(token)
