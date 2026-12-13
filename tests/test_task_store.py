"""Tests for the Postgres-backed TaskStore and the due_date validator."""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest
from psycopg_pool import ConnectionPool

from taskboard42_api import db
from taskboard42_api.tasks import TaskStore, _calendar_date
from tests.conftest import DbProxy


@pytest.fixture()
def pool(database_url: str) -> Iterator[ConnectionPool]:
    p = db.create_pool(database_url)
    p.open(wait=False)
    try:
        yield p
    finally:
        p.close(timeout=5)


def test_list_keeps_creation_order(pool: ConnectionPool) -> None:
    store = TaskStore(pool)
    for title in ("a", "b", "c"):
        store.add(title, None)
    assert [t.title for t in store.list()] == ["a", "b", "c"]


def test_clear_empties_store(pool: ConnectionPool) -> None:
    store = TaskStore(pool)
    store.add("a", "2027-01-15")
    store.clear()
    assert store.list() == []


def test_ids_are_unique_for_duplicate_titles(pool: ConnectionPool) -> None:
    store = TaskStore(pool)
    first = store.add("same", None)
    second = store.add("same", None)
    assert first.id != second.id


def test_due_date_round_trip(pool: ConnectionPool) -> None:
    store = TaskStore(pool)
    store.add("dated", "2027-01-15")
    store.add("undated", None)
    assert [(t.title, t.due_date) for t in store.list()] == [
        ("dated", "2027-01-15"),
        ("undated", None),
    ]


def test_dropped_table_is_recreated(pool: ConnectionPool, database_url: str) -> None:
    store = TaskStore(pool)
    store.add("a", None)
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("DROP TABLE tasks")
    assert store.list() == []
    store.add("b", None)
    assert [t.title for t in store.list()] == ["b"]


def test_cut_database_raises_storage_unavailable(db_proxy: DbProxy) -> None:
    p = db.create_pool(db_proxy.url)
    p.open(wait=False)
    try:
        store = TaskStore(p)
        store.add("a", None)
        db_proxy.cut()
        with pytest.raises(db.StorageUnavailable):
            store.list()
        with pytest.raises(db.StorageUnavailable):
            store.add("b", None)
    finally:
        p.close(timeout=5)


def test_calendar_date_valid() -> None:
    assert _calendar_date("2027-01-15") == "2027-01-15"


def test_calendar_date_none() -> None:
    assert _calendar_date(None) is None


@pytest.mark.parametrize("value", ["2027-02-30", "tomorrow", "2027-01-15T10:00:00"])
def test_calendar_date_rejects(value: str) -> None:
    with pytest.raises(ValueError, match="calendar date"):
        _calendar_date(value)
