import pytest

import agents.claims_agent.__main__ as cli
from agents.claims_agent import claim_agent
from api.tests.records import decide
from api.tests.tokens import DANA


@pytest.fixture(autouse=True)
def no_dotenv(monkeypatch):
    """Keep the real .env out of the tests."""
    monkeypatch.setattr(cli, "load_dotenv", lambda override: None)


@pytest.fixture
def worked(client, monkeypatch):
    """Replace the agent's run with one that records which claims it was given."""
    claim_ids = []

    def run(claim_id, thread_id, run_id, llm=None, checker=None):
        claim_ids.append(claim_id)
        client.post(f"/api/claims/{claim_id}/start", json={"thread_id": thread_id})
        if claim_id == "CLM-1004":
            raise RuntimeError("The model is unavailable")
        decide(client, claim_id, "approve", 420.0)
        client.post(f"/api/claims/{claim_id}/payment", json={"amount": 420.0})
        return "Done."

    monkeypatch.setattr(claim_agent, "run", run)
    return claim_ids


def test_without_a_claim_id_it_says_to_start_a_dispatch(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main([])
    assert exit_info.value.code == 2
    assert "start a dispatch from the queue page" in capsys.readouterr().err


@pytest.mark.parametrize("option", ["--limit", "--limit=5"])
def test_there_is_no_limit_any_more(capsys, option):
    with pytest.raises(SystemExit):
        cli.main(["CLM-1001", option])
    assert "unrecognized arguments" in capsys.readouterr().err


def test_works_one_claim_without_a_run(client, worked, capsys):
    cli.main(["CLM-1001"])
    assert worked == ["CLM-1001"]
    assert client.get("/api/dispatches/latest", headers=DANA).json() is None
    assert capsys.readouterr().out == (
        "CLM-1001  decided  approve  $420.00  Section 3, Trip Delay\n"
    )


def test_a_failure_on_one_claim_is_reported(client, worked, capsys):
    cli.main(["CLM-1004"])
    assert capsys.readouterr().out == (
        "CLM-1004  waiting  failed, back in the queue:"
        " RuntimeError: The model is unavailable\n"
    )


def test_carries_on_with_a_claim_in_progress_on_its_thread(client, worked):
    client.post("/api/claims/CLM-1001/start", json={"thread_id": "t"})
    cli.main(["CLM-1001"])
    assert worked == ["CLM-1001"]
    assert client.get("/api/claims/CLM-1001").json()["thread_id"] == "t"


def test_does_not_work_a_decided_claim(client, worked, capsys):
    cli.main(["CLM-1001"])
    capsys.readouterr()
    cli.main(["CLM-1001"])
    assert worked == ["CLM-1001"]
    assert capsys.readouterr().out == (
        "CLM-1001  decided  approve  $420.00  Section 3, Trip Delay  (already worked)\n"
    )


def test_shows_a_claim_waiting_for_sign_off(client, worked, capsys):
    client.post("/api/claims/CLM-1002/start", json={"thread_id": "t"})
    decide(client, "CLM-1002", "approve", 1100.0)
    cli.main(["CLM-1002"])
    assert worked == []
    assert (
        "CLM-1002  waiting for sign-off  approve  $1,100.00" in capsys.readouterr().out
    )
