"""UnderCover's tables in DynamoDB: one for each kind of record, one for LangGraph's
checkpoints, and the counters that stand in for autoincrement.

DynamoDB declares only the keys, so each table here has its key and the secondary
indexes for the queries the backend makes; every other attribute needs no declaring.
Each index projects all attributes.
"""

from dataclasses import dataclass
from typing import Any

S = "S"
N = "N"

type Key = tuple[str, str]


@dataclass(frozen=True)
class Index:
    name: str
    hash_key: Key
    range_key: Key | None = None


@dataclass(frozen=True)
class Table:
    """A table, named in DynamoDB for its Postgres schema and its name there."""

    name: str
    hash_key: Key
    range_key: Key | None = None
    indexes: tuple[Index, ...] = ()
    ttl: str | None = None
    schema: str = "undercover"

    @property
    def table_name(self) -> str:
        return f"{self.schema}_{self.name}"

    def request(self) -> dict[str, Any]:
        """The CreateTable request, on-demand, declaring only the key attributes."""
        request: dict[str, Any] = {
            "TableName": self.table_name,
            "KeySchema": key_schema(self.hash_key, self.range_key),
            "AttributeDefinitions": definitions(self),
            "BillingMode": "PAY_PER_REQUEST",
        }
        if self.indexes:
            request["GlobalSecondaryIndexes"] = [
                {
                    "IndexName": index.name,
                    "KeySchema": key_schema(index.hash_key, index.range_key),
                    "Projection": {"ProjectionType": "ALL"},
                }
                for index in self.indexes
            ]
        return request


def key_schema(hash_key: Key, range_key: Key | None) -> list[dict[str, str]]:
    schema = [{"AttributeName": hash_key[0], "KeyType": "HASH"}]
    if range_key:
        schema.append({"AttributeName": range_key[0], "KeyType": "RANGE"})
    return schema


def definitions(table: Table) -> list[dict[str, str]]:
    """Each attribute that a key uses, once, in the order first used."""
    keys = [table.hash_key, table.range_key]
    for index in table.indexes:
        keys += [index.hash_key, index.range_key]
    types = dict(key for key in keys if key)
    return [{"AttributeName": name, "AttributeType": t} for name, t in types.items()]


TABLES = [
    # One item, {"id": "undercover", "version": 18}, written last by the seed.
    Table("schema_version", ("id", S)),
    Table("company", ("name", S)),
    # One item, {"id": "current", "data": ...}.
    Table("payout_rules", ("id", S)),
    Table("documents", ("name", S)),
    # Sign-in finds a handler by email. An index doesn't enforce the email's
    # uniqueness as the SQL did, so the seed keeps the emails unique.
    Table("handlers", ("handler_id", S), indexes=(Index("by_email", ("email", S)),)),
    # A customer's policies, in order.
    Table(
        "policies",
        ("policy_id", S),
        indexes=(Index("by_customer", ("customer_id", S), ("policy_id", S)),),
    ),
    # Finding customers by name scans with contains() on name_lower.
    Table("customers", ("customer_id", S)),
    # by_queue is sparse: the app sets queue = "queue" on the customers' claims only,
    # not on evaluation copies, for the queue in order and the payouts over the limit.
    # by_customer gives a customer's claims in order, and is sparse in the same way: a
    # copy has its customer_id in its data alone. Postgres's FOR UPDATE becomes a
    # conditional write.
    Table(
        "claims",
        ("claim_id", S),
        indexes=(
            Index("by_queue", ("queue", S), ("position", N)),
            Index("by_customer", ("customer_id", S), ("position", N)),
        ),
    ),
    # The answer key: a few dozen items, read whole.
    Table("held_out_claims", ("claim_id", S)),
    Table(
        "handler_decisions",
        ("claim_id", S),
        indexes=(Index("by_eval_set", ("eval_set", S), ("claim_id", S)),),
    ),
    # number comes from the counters, the dispatches' and the evaluations' each from
    # its own. by_kind gives the evaluations newest first and the latest dispatch,
    # by_status the runs still running, and by_round, sparse, a round's runs.
    Table(
        "runs",
        ("run_id", S),
        indexes=(
            Index("by_kind", ("kind", S), ("number", N)),
            Index("by_status", ("status", S), ("number", N)),
            Index("by_round", ("round_id", S), ("number", N)),
        ),
    ),
    # A claim's steps, in order.
    Table("steps", ("claim_id", S), ("step_id", N)),
    # by_run, sparse, sums a run's cost and time for each claim.
    Table(
        "model_calls",
        ("claim_id", S),
        ("call_id", N),
        indexes=(Index("by_run", ("run_id", S), ("call_id", N)),),
    ),
    Table(
        "work_times",
        ("claim_id", S),
        ("time_id", N),
        indexes=(Index("by_run", ("run_id", S), ("time_id", N)),),
    ),
    # One item, {"lock_id": 1}, which a start takes as a lease with a conditional
    # write, since DynamoDB holds no lock across reads.
    Table("work_lock", ("lock_id", N)),
    # A setting's value is its latest change: query its name newest first, limit 1.
    Table("settings", ("name", S), ("change_id", N)),
    Table("models", ("model", S)),
    # by_status gives the open rounds and the finished ones, in order.
    Table(
        "rounds",
        ("round_id", S),
        indexes=(Index("by_status", ("status", S), ("number", N)),),
    ),
    Table("improver_calls", ("round_id", S), ("call_id", N)),
    Table(
        "grades",
        ("claim_id", S),
        indexes=(Index("by_run", ("run_id", S), ("claim_id", S)),),
    ),
    # by_status gives the current version: the newest kept.
    Table(
        "configurations",
        ("version", N),
        indexes=(Index("by_status", ("status", S), ("version", N)),),
    ),
    Table("recipes", ("version", N)),
    # A handler's conversations, newest first.
    Table(
        "conversations",
        ("conversation_id", S),
        indexes=(Index("by_handler", ("handler_id", S), ("created_at", S)),),
    ),
    # A conversation names its turns in order, so a turn is only read by its key.
    Table("turns", ("turn_id", S)),
    Table("copilot_steps", ("conversation_id", S), ("step_id", N)),
    # The last number given out for each table whose records are numbered in order,
    # such as steps or configurations, by name, each taken with an atomic ADD.
    Table("counters", ("name", S)),
    # LangGraph's four Postgres tables become one, for DynamoDBSaver from
    # langgraph-checkpoint-aws, which sets ttl when given ttl_seconds.
    Table("checkpoints", ("PK", S), ("SK", S), ttl="ttl"),
]
BY_NAME = {table.name: table for table in TABLES}


def create_missing(client: Any, tables: list[Table] = TABLES) -> list[str]:
    """Create the tables that don't exist, wait until each is active, and return the
    names of those created."""
    there: set[str] = set()
    for page in client.get_paginator("list_tables").paginate():
        there.update(page["TableNames"])
    created = [table for table in tables if table.table_name not in there]
    for table in created:
        client.create_table(**table.request())
    waiter = client.get_waiter("table_exists")
    for table in created:
        waiter.wait(TableName=table.table_name)
        if table.ttl:
            client.update_time_to_live(
                TableName=table.table_name,
                TimeToLiveSpecification={"Enabled": True, "AttributeName": table.ttl},
            )
    return [table.table_name for table in created]
