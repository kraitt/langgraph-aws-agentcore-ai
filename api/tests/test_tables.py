"""The tables' requests against DynamoDB's own API model, and creating them on a
stubbed client, so nothing reaches AWS."""

from typing import Any

import boto3
import pytest
from botocore.stub import Stubber
from botocore.validate import validate_parameters

from api.tables import TABLES, Table, create_missing


def client() -> Any:
    return boto3.client(
        "dynamodb",
        region_name="eu-west-2",
        aws_access_key_id="test",
        aws_secret_access_key="test",  # noqa: S106
    )


def keys(request: dict[str, Any]) -> list[str]:
    schemas = [request["KeySchema"]] + [
        index["KeySchema"] for index in request.get("GlobalSecondaryIndexes", [])
    ]
    return [key["AttributeName"] for schema in schemas for key in schema]


def named(*names: str) -> list[Table]:
    return [table for table in TABLES if table.table_name in names]


@pytest.mark.parametrize("table", TABLES, ids=lambda table: table.table_name)
def test_each_request_fits_dynamodbs_api(table: Table) -> None:
    model = client().meta.service_model.operation_model("CreateTable")
    validate_parameters(table.request(), model.input_shape)


@pytest.mark.parametrize("table", TABLES, ids=lambda table: table.table_name)
def test_it_declares_each_key_attribute_and_nothing_else(table: Table) -> None:
    request = table.request()
    declared = [d["AttributeName"] for d in request["AttributeDefinitions"]]
    assert sorted(declared) == sorted(set(keys(request)))


@pytest.mark.parametrize("table", TABLES, ids=lambda table: table.table_name)
def test_a_key_attribute_has_one_type(table: Table) -> None:
    used = [table.hash_key, table.range_key]
    for index in table.indexes:
        used += [index.hash_key, index.range_key]
    types: dict[str, set[str]] = {}
    for name, kind in filter(None, used):
        types.setdefault(name, set()).add(kind)
    assert all(len(kinds) == 1 for kinds in types.values())


def test_every_table_is_in_our_schema() -> None:
    assert {table.schema for table in TABLES} == {"undercover"}


def test_table_names_are_unique() -> None:
    names = [table.table_name for table in TABLES]
    assert len(names) == len(set(names))


def test_it_creates_the_missing_tables_and_turns_on_their_ttl() -> None:
    dynamo = client()
    claims, checkpoints = named("undercover_claims", "undercover_checkpoints")
    with Stubber(dynamo) as stub:
        stub.add_response("list_tables", {"TableNames": ["undercover_claims"]})
        stub.add_response("create_table", {}, checkpoints.request())
        stub.add_response(
            "describe_table",
            {"Table": {"TableStatus": "ACTIVE"}},
            {"TableName": "undercover_checkpoints"},
        )
        ttl = {"Enabled": True, "AttributeName": "ttl"}
        stub.add_response(
            "update_time_to_live",
            {"TimeToLiveSpecification": ttl},
            {"TableName": "undercover_checkpoints", "TimeToLiveSpecification": ttl},
        )
        created = create_missing(dynamo, [claims, checkpoints])
        stub.assert_no_pending_responses()
    assert created == ["undercover_checkpoints"]
