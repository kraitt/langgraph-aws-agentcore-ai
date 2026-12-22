import difflib

import pytest

from api import prompts, store
from api.tests import records
from api.tests.prompt_library import shipped
from api.tests.records import decide
from api.tests.tokens import DANA, MARCUS

LAB_SETTINGS = {
    "approval_limit": 1000.0,
    "objectives": {"accuracy": 0.6, "grade": 1.0},
    "noise": {
        "accuracy": 0.1,
        "grade": 0.15,
        "cost_per_claim": 0.15,
        "seconds_per_claim": 0.15,
    },
    "tolerance": {
        "accuracy": 0.1,
        "grade": 0.15,
        "cost_per_claim": 1.0,
        "seconds_per_claim": 0.25,
    },
    "round_spending_limit": 5.0,
    "round_concurrency": 25,
}
LARGE = "CLM-1003"
MODEL = "/api/configuration/model"
NOVA = {"model": "global.amazon.nova-2-lite-v1:0", "reasoning_effort": "default"}
ERGO = {"model": "global.amazon.ergo-1.0", "reasoning_effort": "default"}
OPUS = {"model": "anthropic.claude-opus-4-6-v1", "reasoning_effort": "medium"}


def values(settings):
    return {k: v for k, v in settings.items() if k not in {"changes", "judge"}}


def add_version(number, instructions, status="kept", **fields):
    """A version made directly in the records and in Bedrock, as the improver's would
    be."""
    named = prompts.publish("claim", instructions, f"test {number}", lambda: None)
    store.put(
        "configurations",
        {
            "version": number,
            **named,
            "model": fields.get("model", "anthropic.claude-opus-4-6-v1"),
            "reasoning_effort": fields.get("reasoning_effort", "low"),
            "status": status,
            "proposed_from": number - 1,
            "reason": "Read the wording first.",
            "created_at": "2026-12-07T10:00:00+00:00",
        },
    )


def held(client, claim_id, payout=1500.0):
    client.post(f"/api/claims/{claim_id}/start", json={"thread_id": "t"})
    return decide(client, claim_id, "approve", payout).json()


def test_the_seed_makes_version_1_recipe_1_and_the_settings(client):
    versions = client.get("/api/configuration/versions", headers=DANA).json()
    assert len(versions) == 1
    first = versions[0]
    assert first["instructions"] == shipped("claim")
    assert (first["model"], first["reasoning_effort"]) == (
        "global.amazon.ergo-1.0",
        "default",
    )
    assert (first["status"], first["current"], first["approved_by"]) == (
        "kept",
        True,
        None,
    )
    assert first["diff"] == []
    [recipe] = store.scan("recipes")
    assert recipe["version"] == 1
    assert recipe["prompt_version"] == 1
    assert recipe["prompt_digest"] == prompts.digest(shipped("recipe"))
    settings = client.get("/api/settings", headers=DANA).json()
    assert values(settings) == LAB_SETTINGS
    assert all(c["changed_by"] is None for c in settings["changes"].values())


def test_the_models_allowed_have_their_efforts_and_prices(client):
    found = client.get("/api/models", headers=DANA).json()
    assert {
        m["model"]: (m["reasoning_efforts"], m["input_price"], m["output_price"])
        for m in found
    } == {
        "global.amazon.nova-2-lite-v1:0": (["default"], 0.3, 2.5),
        "anthropic.claude-opus-4-6-v1": (["low", "medium"], 5.5, 27.5),
        "global.amazon.ergo-1.0": (["default"], 1.0, 3.0),
        "deepseek.v3.2": (["default"], 0.74, 2.22),
        "google.gemma-3-27b-it": (["default"], 0.36, 0.59),
        "nvidia.nemotron-super-3-120b": (["default"], 0.23, 1.01),
        "anthropic.claude-sonnet-4-6": (["low", "medium"], 3.3, 16.5),
    }


def test_a_change_is_recorded_for_each_setting_that_differs(client):
    changed = {
        **LAB_SETTINGS,
        "round_spending_limit": 0.75,
        "noise": {**LAB_SETTINGS["noise"], "grade": 0.2},
    }
    settings = client.put("/api/settings", json=changed, headers=DANA).json()
    assert values(settings) == changed
    for name in ["round_spending_limit", "noise"]:
        assert settings["changes"][name]["changed_by_name"] == "Dana Whitfield"
        assert settings["changes"][name]["changed_at"]
    for name in ["approval_limit", "objectives", "tolerance", "round_concurrency"]:
        assert settings["changes"][name]["changed_by"] is None
    count = len(store.scan("settings"))
    assert count == len(LAB_SETTINGS) + 2


@pytest.mark.parametrize(
    ("headers", "status"), [(MARCUS, 403), ({}, 401)], ids=["Marcus", "no token"]
)
def test_only_a_handler_who_can_sign_off_over_the_limit_changes_them(
    client, anonymous, headers, status
):
    changed = {**LAB_SETTINGS, "approval_limit": 2000.0}
    response = anonymous.put("/api/settings", json=changed, headers=headers)
    assert response.status_code == status
    if status == 403:
        assert response.json()["detail"] == (
            "You can't change the settings. Dana Whitfield can."
        )
    assert values(client.get("/api/settings", headers=DANA).json()) == LAB_SETTINGS


@pytest.mark.parametrize(
    "change",
    [
        {"approval_limit": 0},
        {"round_spending_limit": -0.01},
        {"round_concurrency": 0},
        {"round_concurrency": 26},
        {"noise": {**LAB_SETTINGS["noise"], "accuracy": -0.1}},
        {"tolerance": {**LAB_SETTINGS["tolerance"], "cost_per_claim": -1}},
    ],
)
def test_settings_out_of_range_are_refused(client, change):
    response = client.put(
        "/api/settings", json={**LAB_SETTINGS, **change}, headers=DANA
    )
    assert response.status_code == 422


def test_a_new_approval_limit_applies_to_the_decisions_after_it(client):
    first = held(client, LARGE)
    assert first["status"] == "awaiting_sign_off"
    assert first["approval_limit"] == 1000.0
    raised = {**LAB_SETTINGS, "approval_limit": 2000.0}
    client.put("/api/settings", json=raised, headers=DANA)

    second = held(client, "CLM-1011")
    assert second["status"] == "decided"
    assert second["approval_limit"] == 2000.0
    paid = client.post("/api/claims/CLM-1011/payment", json={"amount": 1500.0})
    assert paid.json()["paid_amount"] == 1500.0
    medical = [
        {
            "description": "Treatment",
            "amount": 1550.0,
            "quantity": 1,
            "kind": "expense",
            "nights": 0,
            "hours": 0,
        }
    ]
    payout = client.post(
        "/api/claims/CLM-1003/payout",
        json={"benefit": "emergency_medical", "lines": medical, "paid_by_others": 0},
    ).json()
    assert payout["payout"] == 1500.0
    assert payout["needs_sign_off"] is False
    response = client.post(f"/api/claims/{LARGE}/payment", json={"amount": 1500.0})
    assert response.status_code == 403
    client.post(f"/api/claims/{LARGE}/sign-off", headers=DANA)
    paid = client.post(f"/api/claims/{LARGE}/payment", json={"amount": 1500.0})
    assert paid.json()["paid_amount"] == 1500.0


def test_the_current_version_is_the_newest_kept(client):
    add_version(2, "Version two.")
    add_version(3, "Version three.", status="rolled_back")
    current = client.get("/api/configuration/current").json()
    assert current == {
        "version": 2,
        "instructions": "Version two.",
        "model": "anthropic.claude-opus-4-6-v1",
        "reasoning_effort": "low",
    }
    assert client.get("/api/configuration/versions/3").json() == {
        "version": 3,
        "instructions": "Version three.",
        "model": "anthropic.claude-opus-4-6-v1",
        "reasoning_effort": "low",
    }
    assert client.get("/api/configuration/versions/9").status_code == 404
    listed = client.get("/api/configuration/versions", headers=DANA).json()
    assert [(v["version"], v["current"]) for v in listed] == [
        (3, False),
        (2, True),
        (1, False),
    ]


def test_a_versions_diff_is_from_the_version_it_was_proposed_from(client):
    first = shipped("claim")
    lines = first.splitlines()
    second = "\n".join([*lines[:3], "Read the policy wording first.", *lines[4:]])
    add_version(2, second)
    version_2 = client.get("/api/configuration/versions", headers=DANA).json()[0]
    expected = [
        line
        for line in difflib.unified_diff(lines, second.splitlines(), lineterm="", n=3)
        if not line.startswith(("---", "+++"))
    ]
    signs = {"hunk": "", "added": "+", "removed": "-", "context": " "}
    assert [
        line["text"] if line["kind"] == "hunk" else signs[line["kind"]] + line["text"]
        for line in version_2["diff"]
    ] == expected
    assert {"kind": "added", "text": "Read the policy wording first."} in version_2[
        "diff"
    ]


def test_the_seed_stores_the_settings_as_values(client):
    found = store.scan("settings")
    assert {item["name"]: item["value"] for item in found} == LAB_SETTINGS


def current(client):
    return client.get("/api/configuration/current").json()


def test_a_model_chosen_is_a_new_version_with_the_same_instructions(client):
    first = current(client)
    response = client.put(MODEL, json=OPUS, headers=DANA)
    assert response.status_code == 200
    assert current(client) == {**first, **OPUS, "version": 2}
    assert response.json() == current(client)


def test_a_model_chosen_is_recorded_with_the_handler_who_chose_it(client):
    client.put(MODEL, json=OPUS, headers=DANA)
    newest, first = client.get("/api/configuration/versions", headers=DANA).json()
    assert (newest["status"], newest["current"], first["current"]) == (
        "kept",
        True,
        False,
    )
    assert newest["proposed_from"] == 1
    assert newest["round_id"] is None
    assert newest["approved_by_name"] == "Dana Whitfield"
    assert newest["approved_at"] == newest["created_at"]
    assert newest["reason"] == "Dana Whitfield chose this model in the settings."
    assert newest["diff"] == []


def test_the_next_run_uses_the_model_chosen(client):
    client.put(MODEL, json=OPUS, headers=DANA)
    run = records.dispatch()
    assert {name: run[name] for name in ["version", *OPUS]} == {"version": 2, **OPUS}


def test_choosing_the_model_it_already_has_makes_no_version(client):
    response = client.put(MODEL, json=ERGO, headers=DANA)
    assert response.status_code == 200
    assert response.json()["version"] == 1
    assert len(store.scan("configurations")) == 1


@pytest.mark.parametrize(
    "choice",
    [
        {"model": "openai.gpt-5", "reasoning_effort": "default"},
        {**OPUS, "reasoning_effort": "default"},
        {**NOVA, "reasoning_effort": "low"},
    ],
    ids=["another model", "an effort Opus lacks", "an effort Nova lacks"],
)
def test_a_model_or_effort_that_isnt_allowed_is_refused(client, choice):
    response = client.put(MODEL, json=choice, headers=DANA)
    assert response.status_code == 422
    assert response.json()["detail"] == (
        f"{choice['model']} at {choice['reasoning_effort']} isn't one of the models"
        " allowed."
    )
    assert current(client)["version"] == 1


@pytest.mark.parametrize(
    ("headers", "status"), [(MARCUS, 403), ({}, 401)], ids=["Marcus", "no token"]
)
def test_only_a_handler_who_can_sign_off_over_the_limit_chooses_the_model(
    client, anonymous, headers, status
):
    response = anonymous.put(MODEL, json=OPUS, headers=headers)
    assert response.status_code == status
    if status == 403:
        assert response.json()["detail"] == (
            "You can't choose the claim agent's model. Dana Whitfield can."
        )
    assert current(client)["version"] == 1


JUDGE = "/api/settings/judge"
OPUS_LOW = {**OPUS, "reasoning_effort": "low"}


def get_settings(client):
    return client.get("/api/settings", headers=DANA).json()


def test_the_judge_is_opus_at_low_effort_until_a_handler_chooses_another(client):
    settings = get_settings(client)
    assert settings["judge"] == OPUS_LOW
    assert "judge" not in settings["changes"]
    allowed = {m["model"]: m for m in client.get("/api/models", headers=DANA).json()}
    assert "low" in allowed[OPUS_LOW["model"]]["reasoning_efforts"]

    response = client.put(JUDGE, json=NOVA, headers=DANA)
    assert response.status_code == 200
    settings = get_settings(client)
    assert response.json() == settings
    assert settings["judge"] == NOVA
    assert settings["changes"]["judge"]["changed_by_name"] == "Dana Whitfield"
    assert values(settings) == LAB_SETTINGS

    client.put(JUDGE, json=OPUS_LOW, headers=DANA)
    assert get_settings(client)["judge"] == OPUS_LOW


def test_choosing_the_judge_there_is_records_no_change(client):
    client.put(JUDGE, json=OPUS_LOW, headers=DANA)
    assert "judge" not in get_settings(client)["changes"]
    client.put(JUDGE, json=NOVA, headers=DANA)
    client.put(JUDGE, json=NOVA, headers=DANA)
    assert len(store.scan("settings")) == len(LAB_SETTINGS) + 1


def test_changing_the_other_settings_leaves_the_judge(client):
    client.put(JUDGE, json=OPUS, headers=DANA)
    changed = {**LAB_SETTINGS, "round_spending_limit": 0.75}
    client.put("/api/settings", json=changed, headers=DANA)
    assert get_settings(client)["judge"] == OPUS


def test_the_judge_leaves_the_claim_agents_version_alone(client):
    client.put(JUDGE, json=OPUS, headers=DANA)
    assert current(client)["version"] == 1
    assert current(client)["model"] == ERGO["model"]


def test_a_judge_that_isnt_allowed_is_refused(client):
    choice = {**NOVA, "reasoning_effort": "low"}
    response = client.put(JUDGE, json=choice, headers=DANA)
    assert response.status_code == 422
    assert "isn't one of the models allowed" in response.json()["detail"]
    assert get_settings(client)["judge"] == OPUS_LOW


def test_only_a_handler_who_can_sign_off_over_the_limit_chooses_the_judge(client):
    response = client.put(JUDGE, json=OPUS, headers=MARCUS)
    assert response.status_code == 403
    assert response.json()["detail"] == (
        "You can't choose the evaluations' judge. Dana Whitfield can."
    )
    assert get_settings(client)["judge"] == OPUS_LOW
