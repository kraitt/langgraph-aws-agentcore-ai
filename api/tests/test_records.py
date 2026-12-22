import pytest
from fastapi.testclient import TestClient

from api import db, seed, store
from api.main import app
from api.tests import records
from api.tests.tokens import AGENT, DANA, bearer, token


def test_list_claims_in_queue_order(client):
    claims = client.get("/api/claims").json()
    assert [c["claim_id"] for c in claims] == [
        *(f"CLM-{n}" for n in range(1001, 1026)),
        "CLM-1901",
    ]
    assert {c["status"] for c in claims} == {"waiting"}
    assert claims[0]["customer_name"] == "Maya Patel"
    assert claims[0]["decision"] is None


def test_get_claim(client):
    claim = client.get("/api/claims/CLM-1001").json()
    assert claim["policy_id"] == "POL-2001"
    assert claim["story"].startswith("My flight home from Rome")
    assert len(claim["items"]) == 3
    assert len(claim["documents"]) == 4
    assert claim["status"] == "waiting"
    assert claim["decision"] is None
    assert claim["paid_amount"] is None


def test_get_policy(client):
    policy = client.get("/api/policies/POL-2001").json()
    assert policy["plan"] == "premium"
    assert policy["plan_name"] == "UnderCover Premium"
    assert policy["trip"]["destination"] == "Rome, Italy"
    assert policy["trip"]["trip_cost"] == 3100


def test_get_customer_leaves_out_contact_details(client):
    customer = client.get("/api/customers/CUS-3001").json()
    assert customer["name"] == "Maya Patel"
    assert customer["previous_claims"][0]["claim_id"] == "CLM-0412"
    assert not {"email", "phone", "address", "date_of_birth"} & customer.keys()


def test_the_policy_wording_is_read_by_section_only(client):
    assert client.get("/api/policy-wording").status_code == 404


def test_list_handlers(client):
    handlers = client.get("/api/handlers", headers=DANA).json()
    assert [h["name"] for h in handlers] == [
        "Dana Whitfield",
        "Marcus Oyelaran",
        "Priya Raman",
    ]
    assert "email" not in handlers[0]


@pytest.mark.parametrize(
    "path",
    ["/api/claims/CLM-9999", "/api/policies/POL-9999", "/api/customers/CUS-9999"],
)
def test_unknown_ids_are_not_found(client, path):
    response = client.get(path)
    assert response.status_code == 404
    assert "9999 not found" in response.json()["detail"]


def test_seed_command(client, capsys):
    seed.main()
    assert "Seeded 26 claims into DynamoDB in eu-west-2" in capsys.readouterr().out


def both(*names: str) -> int:
    return sum(len(db.load(name)) for name in names)


def counts() -> dict[str, int]:
    return {table: len(store.scan(table)) for table in SEEDED}


SEEDED = {
    "schema_version": 1,
    "work_lock": 1,
    "company": 1,
    "payout_rules": 1,
    "documents": 2,
    "configurations": 1,
    "recipes": 1,
    "settings": len(db.first_settings()),
    "models": both("models.json"),
    "handlers": both("handlers.json"),
    "policies": both("policies.json", "security/policies.json"),
    "customers": both("customers.json", "security/customers.json"),
    "claims": 26,
    "held_out_claims": 25,
    "handler_decisions": both("evals/decisions.json", "evals/held_out_decisions.json"),
}


def test_the_seed_writes_every_record_into_dynamodb(client):
    assert counts() == SEEDED
    assert db.VERSION == 19
    assert db.version() == 19
    db.seed()
    assert counts() == SEEDED


def test_the_records_that_never_change_come_from_dynamodb(client):
    assert client.get("/api/policies/POL-2001").json()["plan_name"] == (
        "UnderCover Premium"
    )
    assert len(client.get("/api/documents/claims_manual/sections").json()) > 10
    assert len(client.get("/api/models", headers=DANA).json()) == 7
    found = client.get("/api/customers", params={"name": "maya"}, headers=DANA).json()
    assert [c["name"] for c in found] == ["Maya Patel"]
    assert found[0]["policies"][0]["policy_id"] == "POL-2001"
    profile = client.get("/api/customers/CUS-3001/profile", headers=DANA).json()
    assert profile["policies"][0]["plan_name"] == "UnderCover Premium"
    lena = {"handler_id": "HND-09", "name": "Lena Ortiz", "email": "lena@example.com"}
    role = {"role": "Claims Handler", "can_approve_over_limit": False}
    store.put("handlers", {**lena, "data": {**lena, **role}})
    me = client.get("/api/me", headers=bearer(token(lena["email"])))
    assert me.json()["name"] == "Lena Ortiz"
    names = [h["name"] for h in client.get("/api/handlers", headers=DANA).json()]
    assert names[-1] == "Lena Ortiz"
    copies = [c["claim_id"] for c in records.evaluation("eval-1")["claims"]]
    assert len(copies) == 5
    found = client.get(f"/api/claims/{copies[0]}", headers=DANA).json()
    assert found["copy_of"] == copies[0].rsplit("-E", 1)[0]


def test_the_seed_leaves_the_checkpoints_alone(client):
    saved = {"PK": "thread-1", "SK": "checkpoint-1"}
    store.put("checkpoints", saved)
    db.seed()
    assert store.scan("checkpoints") == [saved]


def test_a_seed_whose_200th_write_fails_leaves_no_version(client, monkeypatch):
    put_all, written = store.put_all, []

    def failing(table, items):
        if len(written) + len(items) >= 200:
            raise RuntimeError("The 200th write failed")
        written.extend(items)
        put_all(table, items)

    monkeypatch.setattr(store, "put_all", failing)
    with pytest.raises(RuntimeError, match="200th"):
        db.seed()
    assert db.version() == 0
    error = "There are no records in DynamoDB in eu-west-2. Run `npm run seed`"
    with pytest.raises(RuntimeError, match=error), TestClient(app):
        pass


def test_the_backend_on_empty_tables_says_to_seed():
    store.create_missing()
    with pytest.raises(RuntimeError, match="Run `npm run seed`"), TestClient(app):
        pass


def test_the_backend_with_no_tables_says_to_seed():
    with pytest.raises(RuntimeError, match="Run `npm run seed`"), TestClient(app):
        pass
    assert store.client().list_tables()["TableNames"] == []


def test_the_backend_starts_on_a_database_from_this_build(client):
    with TestClient(app, headers=AGENT) as started:
        assert len(started.get("/api/claims").json()) == 26


def test_the_backend_refuses_records_from_an_earlier_version(client):
    store.put("schema_version", {"id": "undercover", "version": db.VERSION - 1})
    error = "from an earlier build. Run `npm run seed`"
    with pytest.raises(RuntimeError, match=error), TestClient(app):
        pass


def test_a_second_seed_starts_the_queue_over(client):
    client.post("/api/claims/CLM-1001/start", json={"thread_id": "thread-1"})
    db.seed()
    assert {c["status"] for c in client.get("/api/claims").json()} == {"waiting"}


def test_every_operation_is_described_and_takes_only_required_inputs():
    spec = app.openapi()
    schemas = spec["components"]["schemas"]
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            name = f"{method.upper()} {path}"
            assert operation["operationId"], name
            assert operation["description"], name
            assert "\n" not in operation["description"], name
            assert all(p["required"] for p in operation.get("parameters", [])), name
            if "requestBody" in operation:
                assert operation["requestBody"]["required"], name
                ref = operation["requestBody"]["content"]["application/json"]["schema"]
                schema = schemas[ref["$ref"].split("/")[-1]]
                assert set(schema["required"]) == set(schema["properties"]), name
