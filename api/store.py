"""Our records in DynamoDB, in the tables of api/tables.py, named undercover_<name>.

Numbers go in as Decimal and come out as int or float, nested maps included, and a None
is left out of an item, so nothing outside this module sees DynamoDB's types. Reads by
key and queries on a table are strongly consistent; an index catches up a moment later.

An operation that must not interleave with another request reads what it guards, makes
its checks, and writes everything in one transaction, each guarded write conditioned on
the revision it read. `retrying` runs it again from its reads when another request got
there first.
"""

import base64
import os
from collections.abc import Callable, Iterable, Iterator
from decimal import Decimal
from functools import cache
from typing import Any

from boto3.dynamodb.conditions import Attr, ConditionBase, ConditionExpressionBuilder
from boto3.dynamodb.types import Binary, TypeDeserializer, TypeSerializer
from boto3.session import Session
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import HTTPException

from api import tables

ATTEMPTS = 5
CONFLICT = "Another request changed this at the same moment. Try again."
# Why DynamoDB cancels a transaction when another request got there first.
RACED = {"ConditionalCheckFailed", "TransactionConflict"}
BATCH_READ = 100
BATCH_WRITE = 25
# The items on a page of a table, for reading our records as they're stored.
PAGE = 25

type Item = dict[str, Any]

serializer = TypeSerializer()
deserializer = TypeDeserializer()


@cache
def client() -> Any:
    """The process's one client, reused across requests, at DYNAMODB_ENDPOINT when
    it's set and otherwise in the AWS CLI's account and region."""
    return Session().client(
        "dynamodb",
        endpoint_url=os.getenv("DYNAMODB_ENDPOINT") or None,
        config=Config(max_pool_connections=50),
    )


def where() -> str:
    """Where the records are, to tell people."""
    endpoint = os.getenv("DYNAMODB_ENDPOINT")
    return f"DynamoDB at {endpoint}" if endpoint else f"DynamoDB in {region()}"


def region() -> str:
    return client().meta.region_name


def create_missing() -> list[str]:
    """Create any of our tables that don't exist, and wait until they're ready."""
    return tables.create_missing(client())


def name(table: str) -> str:
    return tables.BY_NAME[table].table_name


def key(table: str, item: Item) -> Item:
    """The item's key in its table."""
    definition = tables.BY_NAME[table]
    parts = [part[0] for part in (definition.hash_key, definition.range_key) if part]
    return {part: item[part] for part in parts}


def to_dynamodb(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(repr(value))
    if isinstance(value, dict):
        return {key: to_dynamodb(each) for key, each in value.items()}
    if isinstance(value, list):
        return [to_dynamodb(each) for each in value]
    return value


def from_dynamodb(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {key: from_dynamodb(each) for key, each in value.items()}
    if isinstance(value, list):
        return [from_dynamodb(each) for each in value]
    return value


def raw(item: Item) -> dict[str, Any]:
    """An item as DynamoDB takes it, leaving out each None."""
    return {
        key: serializer.serialize(to_dynamodb(value))
        for key, value in item.items()
        if value is not None
    }


def cooked(found: dict[str, Any]) -> Item:
    """An item as DynamoDB gives it, in Python's own types."""
    return {
        key: from_dynamodb(deserializer.deserialize(value))
        for key, value in found.items()
    }


def filled(item: Item, fields: Iterable[str]) -> Item:
    """An item with a None for each of these fields that it left out."""
    return {field: None for field in fields} | item


def expressions(**conditions: ConditionBase | None) -> dict[str, Any]:
    """A request's expressions, such as KeyConditionExpression, with their names and
    values."""
    builder = ConditionExpressionBuilder()
    request: dict[str, Any] = {}
    names: dict[str, str] = {}
    values: dict[str, Any] = {}
    for field, condition in conditions.items():
        if condition is None:
            continue
        built = builder.build_expression(
            condition, is_key_condition=field == "KeyConditionExpression"
        )
        request[field] = built.condition_expression
        names |= built.attribute_name_placeholders
        values |= built.attribute_value_placeholders
    if names:
        request["ExpressionAttributeNames"] = names
    if values:
        request["ExpressionAttributeValues"] = raw(values)
    return request


def get(table: str, /, **key: Any) -> Item | None:
    """The item with this key, or None."""
    found = client().get_item(TableName=name(table), Key=raw(key), ConsistentRead=True)
    return cooked(found["Item"]) if "Item" in found else None


def found(table: str, what: str, /, **key: Any) -> Item:
    """The item with this key, or a 404 that names it, such as "Policy POL-1 not
    found"."""
    item = get(table, **key)
    if item is None:
        raise HTTPException(404, f"{what} {' '.join(map(str, key.values()))} not found")
    return item


def get_many(table: str, keys: list[Item]) -> list[Item]:
    """The items with these keys, in no order, leaving out any that don't exist."""
    unique = list({tuple(sorted(key.items())): key for key in keys}.values())
    found: list[Item] = []
    for start in range(0, len(unique), BATCH_READ):
        wanted = [raw(key) for key in unique[start : start + BATCH_READ]]
        request = {name(table): {"Keys": wanted, "ConsistentRead": True}}
        while request:
            response = client().batch_get_item(RequestItems=request)
            found += [cooked(item) for item in response["Responses"][name(table)]]
            request = response["UnprocessedKeys"]
    return found


def put(table: str, item: Item) -> None:
    client().put_item(TableName=name(table), Item=raw(item))


def delete(table: str, /, **key: Any) -> None:
    client().delete_item(TableName=name(table), Key=raw(key))


def pages(operation: str, request: dict[str, Any]) -> Iterator[Item]:
    for page in client().get_paginator(operation).paginate(**request):
        yield from (cooked(item) for item in page["Items"])


def query(
    table: str,
    key: ConditionBase,
    *,
    index: str | None = None,
    forward: bool = True,
    limit: int | None = None,
) -> list[Item]:
    """Every item whose key matches, or the first few with a limit, on the table or
    one of its indexes, in the order of the sort key, or newest first with
    forward=False."""
    request = {
        "TableName": name(table),
        "ScanIndexForward": forward,
        **expressions(KeyConditionExpression=key),
    }
    if index:
        request["IndexName"] = index
    else:
        request["ConsistentRead"] = True
    if limit:
        request["PaginationConfig"] = {"MaxItems": limit}
    return list(pages("query", request))


def scan(table: str, condition: ConditionBase | None = None) -> list[Item]:
    """Every item in the table, or every one that meets the condition."""
    request = {
        "TableName": name(table),
        "ConsistentRead": True,
        **expressions(FilterExpression=condition),
    }
    return list(pages("scan", request))


def page(table: str, after: Item | None) -> tuple[list[Item], Item | None]:
    """One scan of a table, of up to PAGE items or 1 MB, after this key or from the
    start, each item as JSON holds it; and the key to start the next page after, or
    None after the last."""
    request = {"TableName": name(table), "ConsistentRead": True, "Limit": PAGE}
    if after:
        request["ExclusiveStartKey"] = raw(after)
    found = client().scan(**request)
    items = [plain(cooked(item)) for item in found["Items"]]
    last = found.get("LastEvaluatedKey")
    return items, cooked(last) if last else None


def plain(value: Any) -> Any:
    """A value as JSON holds it: binary as base64 text, and a set as a sorted list."""
    if isinstance(value, Binary):
        return base64.b64encode(value.value).decode()
    if isinstance(value, set):
        return sorted(plain(from_dynamodb(each)) for each in value)
    if isinstance(value, dict):
        return {key: plain(each) for key, each in value.items()}
    if isinstance(value, list):
        return [plain(each) for each in value]
    return value


def batch(table: str, requests: list[dict[str, Any]]) -> None:
    for start in range(0, len(requests), BATCH_WRITE):
        waiting = {name(table): requests[start : start + BATCH_WRITE]}
        while waiting:
            waiting = client().batch_write_item(RequestItems=waiting)[
                "UnprocessedItems"
            ]


def put_all(table: str, items: list[Item]) -> None:
    """Write many items, 25 to a request, with no transaction."""
    batch(table, [{"PutRequest": {"Item": raw(item)}} for item in items])


def delete_all(table: str, items: list[Item]) -> None:
    """Delete many items, 25 to a request, with no transaction."""
    batch(table, [{"DeleteRequest": {"Key": raw(key(table, item))}} for item in items])


def empty(table: str) -> None:
    """Delete every item in the table."""
    delete_all(table, scan(table))


def number(counter: str) -> int:
    """The next number for a counter, starting at 1, taken with an atomic ADD."""
    response = client().update_item(
        TableName=name("counters"),
        Key=raw({"name": counter}),
        UpdateExpression="ADD #number :one",
        ExpressionAttributeNames={"#number": "number"},
        ExpressionAttributeValues={":one": {"N": "1"}},
        ReturnValues="UPDATED_NEW",
    )
    return int(response["Attributes"]["number"]["N"])


def numbered(counter: str, after: str | None = None) -> tuple[int, Item]:
    """The next number for a counter, and the write that takes it in a transaction,
    which holds only if no one has taken a number since, so a transaction that's
    cancelled leaves no gap. A counter with no number yet goes on from the one it
    comes after, if any."""
    found = get("counters", name=counter)
    start = found or (get("counters", name=after) if after else None)
    number = start["number"] + 1 if start else 1
    return number, counted(counter, found, number)


def counted(counter: str, found: Item | None, number: int) -> Item:
    """The write of a counter's last number, for a transaction, which holds only if the
    counter is still as it was found."""
    same = Attr("number").eq(found["number"]) if found else new("name")
    return write("counters", {"name": counter, "number": number}, same)


def write(table: str, item: Item, condition: ConditionBase | None = None) -> Item:
    """A put for a transaction, which holds only if the condition does."""
    put = {"TableName": name(table), "Item": raw(item)}
    return {"Put": put | expressions(ConditionExpression=condition)}


def removal(table: str, item: Item) -> Item:
    """A delete for a transaction."""
    return {"Delete": {"TableName": name(table), "Key": raw(key(table, item))}}


def new(key: str) -> ConditionBase:
    """The condition that no item has this key yet."""
    return Attr(key).not_exists()


def revised(table: str, item: Item) -> Item:
    """A put of an item read with its revision, raising the revision by one, which
    holds only if no one has changed the item since."""
    changed = {**item, "revision": item["revision"] + 1}
    return write(table, changed, Attr("revision").eq(item["revision"]))


def change(table: str, item: Item, *others: Item, **changes: Any) -> Item:
    """Write a change to an item read with its revision, with any other writes, in one
    transaction, and return the item as it now is. A change to None leaves the field
    out."""
    changed = {**item, **changes}
    transact(revised(table, changed), *others)
    now = {**changed, "revision": item["revision"] + 1}
    return {field: value for field, value in now.items() if value is not None}


def unchanged(table: str, item: Item) -> Item:
    """A check for a transaction, which writes nothing and holds only if no one has
    changed the item since it was read with its revision."""
    check = {"TableName": name(table), "Key": raw(key(table, item))}
    condition = Attr("revision").eq(item["revision"])
    return {"ConditionCheck": check | expressions(ConditionExpression=condition)}


def transact(*writes: Item) -> None:
    """Write everything at once, or nothing if any write's condition fails."""
    client().transact_write_items(TransactItems=list(writes))


def raced(error: ClientError) -> bool:
    """Whether a transaction was cancelled because another request got there first."""
    if error.response["Error"]["Code"] != "TransactionCanceledException":
        return False
    reasons = error.response.get("CancellationReasons", [])
    return any(reason.get("Code") in RACED for reason in reasons)


def retrying[T](operation: Callable[[], T]) -> T:
    """Run an operation, and run it again from its reads each time another request
    changed what it read before its transaction, up to 5 times, then a 409."""
    for _ in range(ATTEMPTS):
        try:
            return operation()
        except ClientError as error:
            if not raced(error):
                raise
    raise HTTPException(409, CONFLICT)
