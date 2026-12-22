"""DynamoDB in moto, with credentials and a region of the tests' own, so no test can
reach AWS."""

import copy
from collections.abc import Generator
from contextlib import contextmanager
from threading import RLock

import pytest
from moto import mock_aws
from moto.core.botocore_stubber import BotocoreStubber
from moto.core.config import DefaultConfig
from moto.core.models import DEFAULT_ACCOUNT_ID
from moto.dynamodb.models import dynamodb_backends
from moto.dynamodb.models.table import Table

from api import db, prompts, store
from api.tests.prompt_library import Library

REGION = "eu-west-2"
PROMPTS = ["UNDERCOVER_CLAIM_PROMPT", "UNDERCOVER_RECIPE_PROMPT"]

# DynamoDB applies each request whole. moto doesn't when threads call it at once: a
# transaction checks and writes item by item, and one cancelled puts back a copy of
# its tables from before it began. So the tests' moto takes one request at a time.
ONE_AT_A_TIME = RLock()
answer = BotocoreStubber.__call__


def one_at_a_time(self, *args, **kwargs):
    with ONE_AT_A_TIME:
        return answer(self, *args, **kwargs)


# Every AWS service is moto's but AgentCore Runtime and Bedrock Prompt Management, whose
# stand-ins sit beneath boto3, and moto leaves the tests' own credentials in place.
CONFIG: DefaultConfig = {
    "core": {
        "mock_credentials": False,
        "passthrough": {"urls": [], "services": ["bedrockagentcore", "bedrockagent"]},
        "reset_boto3_session": True,
        "service_whitelist": None,
    }
}


@contextmanager
def offline(monkeypatch: pytest.MonkeyPatch) -> Generator[Library]:
    """DynamoDB in moto, and the prompts in a library of the test's own."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-key-id")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret")
    monkeypatch.setenv("AWS_REGION", REGION)
    for name in ["AWS_PROFILE", "AWS_SESSION_TOKEN", "DYNAMODB_ENDPOINT", *PROMPTS]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(BotocoreStubber, "__call__", one_at_a_time)
    forget()
    with mock_aws(config=CONFIG):
        library = Library()
        library.stand_beneath(prompts.client())
        yield library
    forget()


def forget() -> None:
    """A new process, with no client and no text read yet."""
    for kept in [store.client, prompts.client, prompts.identifier, prompts.unchanging]:
        kept.cache_clear()


# moto's tables as the first seed left them.
SEEDED: dict[str, Table] = {}


def seeded() -> None:
    """Freshly seeded records. The first test to ask seeds them; each later one gets a
    copy of moto's tables as they were then, which takes a fraction of a seed's time."""
    store.client()  # A seed makes the client, before a test can take its keys away.
    tables = dynamodb_backends[DEFAULT_ACCOUNT_ID][REGION].tables
    if not SEEDED:
        db.seed()
        SEEDED.update(copy.deepcopy(tables))
    tables.update(copy.deepcopy(SEEDED))
