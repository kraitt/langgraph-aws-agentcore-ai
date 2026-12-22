import threading

import pytest
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError
from fastapi import HTTPException

from api import store

CONFLICT = "Another request changed this at the same moment. Try again."


@pytest.fixture(autouse=True)
def tables():
    store.create_missing()


def found(table, **key):
    item = store.get(table, **key)
    assert item is not None
    return item


def test_values_come_back_as_they_went_in():
    item = {
        "claim_id": "CLM-1001",
        "position": 3,
        "payout": 420.5,
        "rate": 0.1,
        "data": {"amount": 1.25, "lines": [{"nights": 2, "note": None}], "ok": True},
        "decision": None,
    }
    store.put("claims", item)
    back = found("claims", claim_id="CLM-1001")
    assert back == {name: value for name, value in item.items() if value is not None}
    assert type(back["position"]) is int
    assert type(back["payout"]) is float
    assert type(back["data"]["lines"][0]["nights"]) is int


def test_a_none_is_left_out_so_a_sparse_index_skips_the_item():
    store.put("claims", {"claim_id": "CLM-1001", "queue": "queue", "position": 0})
    store.put("claims", {"claim_id": "CLM-1001-E1", "queue": None, "position": 0})
    queued = store.query("claims", Key("queue").eq("queue"), index="by_queue")
    assert [claim["claim_id"] for claim in queued] == ["CLM-1001"]


def test_a_missing_item_is_none():
    assert store.get("claims", claim_id="CLM-9999") is None


def test_a_query_that_spans_several_pages_returns_every_item():
    big = "x" * 100_000  # 25 of them come to over 1 MB, a page's most.
    steps = [{"claim_id": "CLM-1001", "step_id": n, "content": big} for n in range(25)]
    store.put_all("steps", steps)
    found = store.query("steps", Key("claim_id").eq("CLM-1001"))
    assert [step["step_id"] for step in found] == list(range(25))
    newest = store.query("steps", Key("claim_id").eq("CLM-1001"), forward=False)
    assert [step["step_id"] for step in newest] == list(reversed(range(25)))


def test_a_scan_with_a_filter():
    store.put_all(
        "customers",
        [
            {"customer_id": "CUS-1", "name_lower": "maya patel"},
            {"customer_id": "CUS-2", "name_lower": "maya chen"},
            {"customer_id": "CUS-3", "name_lower": "omar patel"},
        ],
    )
    found = store.scan("customers", Attr("name_lower").contains("patel"))
    assert {customer["customer_id"] for customer in found} == {"CUS-1", "CUS-3"}
    assert len(store.scan("customers")) == 3


def test_many_items_by_key_with_the_missing_left_out():
    store.put_all("handlers", [{"handler_id": f"HND-{n}"} for n in range(150)])
    keys = [{"handler_id": f"HND-{n}"} for n in [*range(0, 150, 1), 999, 0]]
    found = store.get_many("handlers", keys)
    assert sorted(h["handler_id"] for h in found) == sorted(
        f"HND-{n}" for n in range(150)
    )


def test_delete_and_empty():
    store.put_all("steps", [{"claim_id": "CLM-1", "step_id": n} for n in range(30)])
    store.delete("steps", claim_id="CLM-1", step_id=0)
    assert store.get("steps", claim_id="CLM-1", step_id=0) is None
    store.empty("steps")
    assert store.scan("steps") == []


def test_counters_taken_from_10_threads_at_once_give_1_to_10():
    numbers = []
    threads = [
        threading.Thread(target=lambda: numbers.append(store.number("steps")))
        for _ in range(10)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(numbers) == list(range(1, 11))
    assert store.number("runs") == 1


def test_a_query_with_a_limit_gives_the_first_few():
    store.put_all("steps", [{"claim_id": "CLM-1001", "step_id": n} for n in range(5)])
    newest = store.query(
        "steps", Key("claim_id").eq("CLM-1001"), forward=False, limit=1
    )
    assert [step["step_id"] for step in newest] == [4]


def test_a_number_taken_in_a_cancelled_transaction_leaves_no_gap():
    first, taking = store.numbered("rounds")
    store.transact(taking)
    lost, losing = store.numbered("rounds")
    won, winning = store.numbered("rounds")
    store.transact(winning)
    with pytest.raises(ClientError):
        store.transact(losing)
    after, _ = store.numbered("rounds")
    assert (first, lost, won, after) == (1, 2, 2, 3)


def test_a_transaction_on_an_item_changed_underneath_is_cancelled_and_run_again():
    store.put("work_lock", {"lock_id": 1, "revision": 0, "run_id": "first"})
    seen = []

    def start():
        lock = found("work_lock", lock_id=1)
        seen.append(lock["run_id"])
        if len(seen) == 1:  # Another request writes after the read.
            store.put("work_lock", {**lock, "revision": 1, "run_id": "other"})
        store.transact(store.revised("work_lock", {**lock, "run_id": "mine"}))
        return lock["run_id"]

    assert store.retrying(start) == "other"
    assert seen == ["first", "other"]
    assert store.get("work_lock", lock_id=1) == {
        "lock_id": 1,
        "revision": 2,
        "run_id": "mine",
    }


def test_an_operation_that_conflicts_5_times_is_a_409():
    store.put("work_lock", {"lock_id": 1, "revision": 0})
    attempts = []

    def start():
        lock = found("work_lock", lock_id=1)
        attempts.append(lock["revision"])
        store.put("work_lock", {**lock, "revision": lock["revision"] + 1})
        store.transact(store.revised("work_lock", lock))

    with pytest.raises(HTTPException) as refused:
        store.retrying(start)
    assert (refused.value.status_code, refused.value.detail) == (409, CONFLICT)
    assert attempts == [0, 1, 2, 3, 4]


def test_a_write_to_a_new_item_holds_only_if_there_is_none():
    store.transact(store.write("work_lock", {"lock_id": 1}, store.new("lock_id")))
    with pytest.raises(HTTPException, match="at the same moment"):
        store.retrying(
            lambda: store.transact(
                store.write("work_lock", {"lock_id": 1}, store.new("lock_id"))
            )
        )


def test_any_other_error_is_not_retried():
    attempts = []

    def wrong():
        attempts.append(1)
        store.transact(store.write("work_lock", {"lock_id": "not a number"}))

    with pytest.raises(ClientError):
        store.retrying(wrong)
    assert attempts == [1]


def test_one_client_at_the_endpoint_set(monkeypatch):
    assert store.client() is store.client()
    assert store.where() == "DynamoDB in eu-west-2"
    monkeypatch.setenv("DYNAMODB_ENDPOINT", "http://127.0.0.1:8009")
    store.client.cache_clear()
    assert store.client().meta.endpoint_url == "http://127.0.0.1:8009"
    assert store.where() == "DynamoDB at http://127.0.0.1:8009"
