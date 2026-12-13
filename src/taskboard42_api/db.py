"""Postgres access: pool, schema creation, liveness probe and outage mapping."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import LiteralString

import psycopg
import structlog
from psycopg_pool import ConnectionPool

SCHEMA_LOCK_ID = 4242002

log = structlog.get_logger(__name__)

_CREATE_TABLE: LiteralString = """
CREATE TABLE IF NOT EXISTS tasks (
    id         uuid        PRIMARY KEY,
    seq        bigint      GENERATED ALWAYS AS IDENTITY UNIQUE,
    title      text        NOT NULL,
    due_date   date        NULL,
    created_at timestamptz NOT NULL DEFAULT now()
)
"""


class StorageUnavailable(Exception):  # noqa: N818 - name fixed by design.md
    """The database cannot be reached; the only error routes see for an outage."""


def conninfo_from_env() -> str:
    """DATABASE_URL with any ``+driver`` scheme suffix stripped, or "" (libpq reads PG*)."""
    url = os.environ.get("DATABASE_URL", "")
    return re.sub(r"^([A-Za-z][A-Za-z0-9.-]*)\+[A-Za-z0-9_]+://", r"\1://", url)


def create_pool(conninfo: str | None = None) -> ConnectionPool:
    """Build a closed pool; the caller opens and closes it."""
    return ConnectionPool(
        conninfo if conninfo is not None else conninfo_from_env(),
        min_size=1,
        max_size=10,
        timeout=1.5,
        reconnect_timeout=5.0,
        check=ConnectionPool.check_connection,
        open=False,
        name="taskboard42-api",
        kwargs={
            "connect_timeout": 3,
            "options": "-c statement_timeout=3000",
            "application_name": "taskboard42-api",
        },
    )


@contextmanager
def storage_errors() -> Iterator[None]:
    """Map connection-level psycopg errors (and pool timeouts) to StorageUnavailable."""
    try:
        yield
    except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
        log.warning("storage_unavailable", error=type(exc).__name__)
        raise StorageUnavailable from exc


def ensure_schema(pool: ConnectionPool) -> None:
    """Create the tasks table once, serialised across instances by an advisory lock."""
    with storage_errors(), pool.connection() as conn:
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK_ID,))
            conn.execute(_CREATE_TABLE)


def ping(pool: ConnectionPool) -> bool:
    """True when the database answers within about a second; never raises."""
    try:
        with pool.connection(timeout=1.0) as conn, conn.transaction():
            conn.execute("SET LOCAL statement_timeout = 1000")
            conn.execute("SELECT 1")
    except psycopg.Error:
        return False
    return True
