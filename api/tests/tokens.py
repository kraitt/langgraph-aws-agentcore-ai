"""Tokens signed with a test key in place of Cognito's, so no test calls it."""

import time
from dataclasses import dataclass
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
POOL_ID = "eu-west-2_TestPool1"
CLIENT_ID = "the-tests-own-app-client"
AGENT_CLIENT_ID = "the-tests-own-agents-client"
ISSUER = f"https://cognito-idp.eu-west-2.amazonaws.com/{POOL_ID}"
EMAILS = {
    "HND-01": "dana.whitfield@undercover.com",
    "HND-02": "marcus.oyelaran@undercover.com",
    "HND-03": "priya.raman@undercover.com",
}


@dataclass
class SigningKey:
    key: Any


class Keys:
    """Stands in for PyJWKClient: every token's key is the test key's public half."""

    def get_signing_key_from_jwt(self, _token: str) -> SigningKey:
        return SigningKey(KEY.public_key())


def token(
    username: str = EMAILS["HND-01"],
    *,
    key: rsa.RSAPrivateKey = KEY,
    expires_in: int = 3600,
    changed: dict[str, str] | None = None,
) -> str:
    """An access token for a username, as Cognito signs one, with any claims changed."""
    claims = {
        "sub": "b6d2f2b4-0000-4000-8000-000000000000",
        "iss": ISSUER,
        "client_id": CLIENT_ID,
        "token_use": "access",
        "scope": "aws.cognito.signin.user.admin",
        "username": username,
        "exp": int(time.time()) + expires_in,
    }
    return jwt.encode(claims | (changed or {}), key, algorithm="RS256")


def agent_token(
    *,
    key: rsa.RSAPrivateKey = KEY,
    expires_in: int = 3600,
    changed: dict[str, str] | None = None,
) -> str:
    """An access token for the agent, as Cognito signs one for an app client that signs
    in as itself: with its scope, and no username."""
    claims = {
        "sub": AGENT_CLIENT_ID,
        "iss": ISSUER,
        "client_id": AGENT_CLIENT_ID,
        "token_use": "access",
        "scope": "undercover/agent",
        "exp": int(time.time()) + expires_in,
    }
    return jwt.encode(claims | (changed or {}), key, algorithm="RS256")


def id_token(email: str = EMAILS["HND-01"]) -> str:
    """An ID token, which Cognito gives with the access token, for the same user."""
    claims = {
        "iss": ISSUER,
        "aud": CLIENT_ID,
        "token_use": "id",
        "cognito:username": email,
        "email": email,
        "exp": int(time.time()) + 3600,
    }
    return jwt.encode(claims, KEY, algorithm="RS256")


def bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


def signed_in(handler_id: str = "HND-01") -> dict[str, str]:
    """The headers of a request from a signed-in handler."""
    return bearer(token(EMAILS[handler_id]))


AGENTS_TOKEN = agent_token()
AGENT = bearer(AGENTS_TOKEN)
DANAS_TOKEN = token(EMAILS["HND-01"])
DANA = bearer(DANAS_TOKEN)
MARCUS = signed_in("HND-02")
