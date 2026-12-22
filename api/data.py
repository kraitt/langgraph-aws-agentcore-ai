"""The Data page's routes: our records as they're stored, read-only, for any signed-in
handler. The tables come from api/tables.py, so nothing asks AWS to list them, and
a page is one scan through api/store.py."""

import base64
import binascii
import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from api import auth, store, tables
from api.models import DataPage, DataTable

UNREADABLE = "That page marker can't be read. Start again from the first page."
HANDLER = [Depends(auth.signed_in)]
# The most a sort key may hold, and so the most this takes for any key.
KEY_BYTES = 1024

router = APIRouter()


def described(table: tables.Table) -> DataTable:
    keys = [key[0] for key in (table.hash_key, table.range_key) if key]
    return DataTable(name=table.name, table_name=table.table_name, keys=keys)


def marker(key: store.Item) -> str:
    """The last key of a page, as text to put in an address."""
    return base64.urlsafe_b64encode(json.dumps(key).encode()).decode()


def unmarked(table: tables.Table, after: str) -> store.Item | None:
    """The key a marker holds, or None for the first page; a 400 when it can't be
    read as a key of this table that DynamoDB takes."""
    if not after:
        return None
    try:
        key = json.loads(base64.urlsafe_b64decode(after))
    except (binascii.Error, ValueError):
        raise HTTPException(400, UNREADABLE) from None
    kinds = dict(part for part in (table.hash_key, table.range_key) if part)
    if not isinstance(key, dict) or sorted(key) != sorted(kinds):
        raise HTTPException(400, UNREADABLE)
    if not all(fits(key[field], kind) for field, kind in kinds.items()):
        raise HTTPException(400, UNREADABLE)
    return key


def fits(value: Any, kind: str) -> bool:
    """Whether DynamoDB takes this as a key's value: text of 1 to 1,024 bytes, or a
    whole number of at most 38 digits."""
    if kind == tables.S:
        return type(value) is str and 0 < len(value.encode()) <= KEY_BYTES
    return type(value) is int and abs(value) < 10**38


@router.get("/api/data", operation_id="list_data_tables", dependencies=HANDLER)
def list_data_tables() -> list[DataTable]:
    """List our tables in DynamoDB, each with its key fields."""
    return [described(table) for table in tables.TABLES]


@router.get("/api/data/{table}", operation_id="read_data_table", dependencies=HANDLER)
def read_data_table(table: str, after: Annotated[str, Query()]) -> DataPage:
    """Read a page of a table's items as they're stored, from the page marker given."""
    if table not in tables.BY_NAME:
        raise HTTPException(404, f"Table {table} not found")
    shown = described(tables.BY_NAME[table])
    items, last = store.page(table, unmarked(tables.BY_NAME[table], after))
    return DataPage(table=shown, items=items, next=marker(last) if last else None)
