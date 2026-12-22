"""The claim agent, signing in at the stand-in for Cognito. The agent works out its
token endpoint from the pool's id and reads its secret from AWS, neither of which a
setting can change."""

import os

from agents.claims_agent import identity
from agents.claims_agent.entrypoint import app

__all__ = ["app"]

identity.token_url = lambda: f"{os.environ['COGNITO_ENDPOINT']}/oauth2/token"
identity.client_secret = lambda: os.environ["AGENT_SECRET"]
