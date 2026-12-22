import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from api import db, payout, store
from api.tests.records import decide


def headings(client, document):
    return client.get(f"/api/documents/{document}/sections").json()


def test_the_policy_wording_has_its_preamble_and_twelve_sections(client):
    sections = headings(client, "policy_wording")
    assert [s["number"] for s in sections] == list(range(13))
    assert sections[0]["title"] == "About this document"
    assert sections[1]["title"] == "Your plan"
    assert sections[-1]["title"] == "Definitions"
    assert "Electronics Plus" in sections[8]["topics"]
    assert "text" not in sections[0]


def test_the_claims_manual_has_its_preamble_and_fourteen_sections(client):
    sections = headings(client, "claims_manual")
    assert [s["number"] for s in sections] == list(range(15))
    assert sections[7]["title"] == "Interpretation notes"
    assert "Wild animals" in sections[7]["topics"]
    assert "Pairs and sets" in sections[7]["topics"]


def test_the_plans_and_the_documents_are_seeded_from_the_context_layer(client):
    rows = store.scan("documents")
    rules = payout.rules()
    versions = {row["name"]: row["version"] for row in rows}
    assert versions == {"policy_wording": "2026.1", "claims_manual": "2026.2"}
    assert all(row["text"].startswith("# UnderCover") for row in rows)
    assert payout.plan(rules, "premium")["deductible"] == 50.0
    assert payout.electronics_plus_limit(rules) == 1200.0


def test_nothing_in_the_backend_names_the_old_files():
    for module in Path(db.__file__).parent.glob("*.py"):
        text = module.read_text(encoding="utf-8")
        for name in ["plans.json", "policy_wording.md", "claims_manual.md"]:
            assert name not in text, module


def test_the_app_never_reads_the_context_folder_once_seeded(client, monkeypatch):
    monkeypatch.setattr(db, "CONTEXT", Path("nowhere"))
    client.post("/api/claims/CLM-1001/start", json={"thread_id": "thread-1"})
    line = {"description": "Hotel", "amount": 420.0, "kind": "expense"}
    worked_out = client.post(
        "/api/claims/CLM-1001/payout",
        json={
            "benefit": "trip_delay",
            "lines": [{**line, "quantity": 1, "nights": 0, "hours": 0}],
            "paid_by_others": 0.0,
        },
    ).json()
    assert worked_out["payout"] == 420.0
    decided = decide(client, "CLM-1001", "decline", 0)
    assert decided.json()["manual_version"] == "2026.2"


def test_the_app_imports_without_the_context_folder(tmp_path):
    ignored = shutil.ignore_patterns("tests", "__pycache__", "*.db")
    copied = tmp_path / "api"
    shutil.copytree(Path(db.__file__).parent, copied, ignore=ignored)
    command = [sys.executable, "-c", "import api.main"]
    subprocess.run(command, cwd=tmp_path, check=True)  # noqa: S603 - our own code


@pytest.mark.parametrize(
    "path",
    ["/api/documents/handbook/sections"],
)
def test_an_unknown_document_is_refused(client, path):
    assert client.get(path).status_code == 422
