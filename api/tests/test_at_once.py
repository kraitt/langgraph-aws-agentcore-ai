from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.routing import APIRoute

from api import auth, store
from api.main import app
from api.tests.records import calculated, complete
from api.tests.tokens import DANA

APPROVE = complete("approve", 420.0)
DECLINE = complete("decline", 0)


def at_once(client, *requests):
    """Send the requests at the same moment and return their status codes, sorted."""
    barrier = Barrier(len(requests))

    def send(request):
        path, body = request
        barrier.wait()
        return client.post(path, json=body, headers=headers(path)).status_code

    with ThreadPoolExecutor(len(requests)) as pool:
        return sorted(pool.map(send, requests))


def headers(path):
    """A handler's sign-in for a handler's route, and the client's own otherwise."""
    [route] = [
        route
        for route in app.routes
        if isinstance(route, APIRoute)
        and "POST" in (route.methods or ())
        and route.path_regex.match(path)
    ]
    guards = {dependency.call for dependency in route.dependant.dependencies}
    return None if auth.agent_only in guards else DANA


def start(client, claim_id="CLM-1001", payout=420.0):
    client.post(f"/api/claims/{claim_id}/start", json={"thread_id": "thread-1"})
    calculated(claim_id, payout)


def revision(claim_id="CLM-1001"):
    """The claim's revision, which each write to it raises by one."""
    return store.found("claims", "Claim", claim_id=claim_id)["revision"]


def test_two_decisions_at_once_decide_the_claim_once(client):
    start(client)
    path = "/api/claims/CLM-1001/decision"
    assert at_once(client, (path, APPROVE), (path, DECLINE)) == [200, 409]


def test_two_identical_decisions_at_once_decide_the_claim_once(client):
    start(client)
    before = revision()
    path = "/api/claims/CLM-1001/decision"
    assert at_once(client, (path, APPROVE), (path, APPROVE)) == [200, 200]
    assert client.get("/api/claims/CLM-1001").json()["decision"] == "approve"
    assert revision() == before + 1


def test_two_payments_at_once_pay_the_claim_once(client):
    start(client)
    client.post("/api/claims/CLM-1001/decision", json=APPROVE)
    before = revision()
    path = "/api/claims/CLM-1001/payment"
    body = {"amount": 420.0}
    assert at_once(client, (path, body), (path, body)) == [200, 200]
    assert client.get("/api/claims/CLM-1001").json()["paid_amount"] == 420.0
    assert revision() == before + 1


def test_two_sign_offs_at_once_sign_off_the_claim_once(client):
    start(client, "CLM-1003", 1500.0)
    client.post("/api/claims/CLM-1003/decision", json={**APPROVE, "payout": 1500.0})
    path = "/api/claims/CLM-1003/sign-off"
    body = {"handler_id": "HND-01"}
    assert at_once(client, (path, body), (path, body)) == [200, 409]


def test_two_failures_at_once_count_once(client):
    start(client)
    path = "/api/claims/CLM-1001/failure"
    body = {"thread_id": "thread-1", "error": "ReadTimeout"}
    assert at_once(client, (path, body), (path, body)) == [200, 409]
    assert client.get("/api/claims/CLM-1001").json()["failures"] == 1


def test_a_sign_off_and_a_send_back_at_once_do_one_of_them(client):
    start(client, "CLM-1003", 1500.0)
    client.post("/api/claims/CLM-1003/decision", json={**APPROVE, "payout": 1500.0})
    sign_off = ("/api/claims/CLM-1003/sign-off", {})
    send_back = ("/api/claims/CLM-1003/send-back", {"note": "Check the receipts."})
    assert at_once(client, sign_off, send_back) == [200, 409]
    claim = client.get("/api/claims/CLM-1003").json()
    assert claim["status"] in {"decided", "sent_back"}
    signed = claim["status"] == "decided"
    assert (claim["paid_amount"], len(claim["sent_back"])) == (
        (1500.0, 0) if signed else (None, 1)
    )


def test_a_decision_made_after_anothers_read_refuses_the_other(client, monkeypatch):
    start(client)
    path = "/api/claims/CLM-1001/decision"
    transact = store.transact

    def declined_meanwhile(*writes):
        # The approval has read the claim, in progress, and is about to write.
        monkeypatch.setattr(store, "transact", transact)
        assert client.post(path, json=DECLINE).status_code == 200
        transact(*writes)

    monkeypatch.setattr(store, "transact", declined_meanwhile)
    refused = client.post(path, json=APPROVE)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Claim CLM-1001 is decided",
    )
    assert client.get("/api/claims/CLM-1001").json()["decision"] == "decline"
