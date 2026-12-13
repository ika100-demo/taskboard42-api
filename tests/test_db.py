"""Tests of the database layer against a real Postgres."""

from __future__ import annotations

import threading
import time

import pytest

from taskboard42_api.db import (
    StorageUnavailable,
    conninfo_from_env,
    create_pool,
    ensure_schema,
    ping,
    storage_errors,
)
from tests.conftest import DbProxy


def test_conninfo_from_env_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h:5432/d")
    assert conninfo_from_env() == "postgresql://u:p@h:5432/d"


def test_conninfo_from_env_strips_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@h:5432/d")
    assert conninfo_from_env() == "postgresql://u:p@h:5432/d"


def test_conninfo_from_env_unset_or_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert conninfo_from_env() == ""
    monkeypatch.setenv("DATABASE_URL", "")
    assert conninfo_from_env() == ""


def test_ensure_schema_twice(database_url: str) -> None:
    pool = create_pool(database_url)
    pool.open(wait=True, timeout=10)
    try:
        ensure_schema(pool)
        ensure_schema(pool)
        with pool.connection() as conn:
            assert conn.execute("SELECT count(*) FROM tasks").fetchone() == (0,)
    finally:
        pool.close()


def test_ensure_schema_concurrent(database_url: str) -> None:
    pool = create_pool(database_url)
    pool.open(wait=True, timeout=10)
    errors: list[BaseException] = []

    def run() -> None:
        try:
            ensure_schema(pool)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    try:
        threads = [threading.Thread(target=run) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)
        assert errors == []
    finally:
        pool.close()


def test_ping_true(database_url: str) -> None:
    pool = create_pool(database_url)
    pool.open(wait=True, timeout=10)
    try:
        assert ping(pool) is True
    finally:
        pool.close()


def test_ping_false_when_cut(db_proxy: DbProxy) -> None:
    pool = create_pool(db_proxy.url)
    pool.open(wait=True, timeout=10)
    try:
        assert ping(pool) is True
        db_proxy.cut()
        start = time.monotonic()
        assert ping(pool) is False
        assert time.monotonic() - start < 2.0
    finally:
        pool.close()


def test_storage_errors_maps_refused_connection(db_proxy: DbProxy) -> None:
    import psycopg

    db_proxy.cut()
    with pytest.raises(StorageUnavailable), storage_errors():
        psycopg.connect(db_proxy.url, connect_timeout=2)
