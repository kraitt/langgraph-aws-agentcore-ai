"""Getting ready, on the agent's first request, on the laptop and on Runtime."""

import importlib
import random
import socket
import sys

import botocore.session
import pytest

from agents.claims_agent import entrypoint, harness, ready
from agents.claims_agent.tests.asking import ask, post

HEALTH = {"operation": "health"}
HEALTHY = (200, {"healthy": True})


def test_importing_the_agent_opens_no_connection_and_makes_no_client(monkeypatch):
    def never(*_, **__):
        raise AssertionError("Importing the agent opened something")

    monkeypatch.setattr(socket.socket, "connect", never)
    monkeypatch.setattr(botocore.session.Session, "create_client", never)
    ours = [name for name in sys.modules if name.split(".")[0] == "agents"]
    for name in ours:
        monkeypatch.delitem(sys.modules, name)
    fresh = importlib.import_module("agents.claims_agent.entrypoint")
    assert fresh.app is not entrypoint.app


@pytest.mark.parametrize("runtime", [True, False], ids=["on runtime", "off it"])
@pytest.mark.usefixtures("client")
def test_the_first_request_opens_the_saver_once_and_on_runtime_seeds_random(
    monkeypatch, runtime
):
    """On Runtime every session starts from one snapshot, random's state included."""
    if runtime:
        monkeypatch.setenv(ready.ON_RUNTIME, "true")
    seeds, opened = [], []
    monkeypatch.setattr(random, "seed", lambda *given: seeds.append(given))
    monkeypatch.setattr(harness, "checkpointer", lambda: opened.append(True))
    assert post(HEALTH, {}) == HEALTHY
    assert post(HEALTH, {}) == HEALTHY
    assert (seeds, opened) == ([()] if runtime else [], [True])


@pytest.mark.usefixtures("client")
def test_a_failure_getting_ready_is_the_answer_and_the_next_request_tries_again(
    monkeypatch,
):
    def out_of_reach():
        raise RuntimeError("DynamoDB is out of reach")

    monkeypatch.setattr(harness, "checkpointer", out_of_reach)
    assert post(HEALTH, {}) == (500, {"error": "DynamoDB is out of reach"})
    monkeypatch.setattr(harness, "checkpointer", lambda: None)
    assert post(HEALTH, {}) == HEALTHY


@pytest.mark.usefixtures("client")
@pytest.mark.parametrize("client_id", [None, ""], ids=["unset", "empty"])
def test_the_agent_isnt_ready_without_its_app_client(monkeypatch, client_id):
    monkeypatch.delenv("UNDERCOVER_AGENT_CLIENT_ID")
    if client_id is not None:
        monkeypatch.setenv("UNDERCOVER_AGENT_CLIENT_ID", client_id)
    missing = {"error": "UNDERCOVER_AGENT_CLIENT_ID is missing. Add it to .env."}
    assert post(HEALTH, {}) == (500, missing)
    assert post({"operation": "work_run"}, {"Authorization": "Bearer"}) == (
        500,
        missing,
    )


def test_the_agent_is_ready_with_the_app_out_of_reach(monkeypatch):
    monkeypatch.setenv("UNDERCOVER_API", "http://127.0.0.1:9")
    assert ask("health") == HEALTHY
