"""Shared pytest fixtures: a real Postgres, app instances and an outage proxy."""

from __future__ import annotations

import contextlib
import os
import socket
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient

MakeClient = Callable[..., AbstractContextManager[TestClient]]


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """Conninfo of a real Postgres: TEST_DATABASE_URL, else a testcontainers one."""
    override = os.environ.get("TEST_DATABASE_URL")
    if override:
        url = override
        os.environ["DATABASE_URL"] = url
        yield url
        return
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgres:16-alpine", driver=None) as pg:
        url = pg.get_connection_url()
        os.environ["DATABASE_URL"] = url
        yield url


@pytest.fixture(autouse=True)
def _clean_database(database_url: str) -> None:
    """Start every test with a database without the service's table."""
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("DROP TABLE IF EXISTS tasks")


@pytest.fixture()
def make_client(database_url: str) -> Iterator[MakeClient]:
    """Factory of app instances; leaving the block shuts the instance down."""
    from taskboard42_api.main import create_app

    def factory(conninfo: str | None = None) -> AbstractContextManager[TestClient]:
        return TestClient(create_app(conninfo or database_url))

    yield factory


@pytest.fixture()
def client(make_client: MakeClient) -> Iterator[TestClient]:
    """The default database-backed client."""
    with make_client() as c:
        yield c


class DbProxy:
    """TCP proxy in front of the database that can cut and restore the link."""

    def __init__(self, target_host: str, target_port: int, userinfo_url: str) -> None:
        self._target = (target_host, target_port)
        self._lock = threading.Lock()
        self._conns: list[socket.socket] = []
        self._accepting = True
        self._hanging = False
        self._closed = False
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(64)
        self.port: int = self._srv.getsockname()[1]
        parts = urlsplit(userinfo_url)
        auth = parts.netloc.rpartition("@")[0]
        netloc = f"{auth}@127.0.0.1:{self.port}" if auth else f"127.0.0.1:{self.port}"
        self.url = urlunsplit(parts._replace(netloc=netloc))
        threading.Thread(target=self._accept_loop, daemon=True).start()

    def _accept_loop(self) -> None:
        while not self._closed:
            try:
                conn, _ = self._srv.accept()
            except OSError:
                return
            with self._lock:
                accepting = self._accepting
                if self._hanging:
                    self._conns.append(conn)  # held open, nothing forwarded
                    continue
            if not accepting:
                conn.close()
                continue
            try:
                upstream = socket.create_connection(self._target, timeout=3)
            except OSError:
                conn.close()
                continue
            with self._lock:
                self._conns += [conn, upstream]
            threading.Thread(target=self._pipe, args=(conn, upstream), daemon=True).start()
            threading.Thread(target=self._pipe, args=(upstream, conn), daemon=True).start()

    @staticmethod
    def _pipe(src: socket.socket, dst: socket.socket) -> None:
        try:
            while data := src.recv(65536):
                dst.sendall(data)
        except OSError:
            pass
        finally:
            for s in (src, dst):
                with contextlib.suppress(OSError):
                    s.shutdown(socket.SHUT_RDWR)

    def cut(self) -> None:
        """Close every open connection and refuse new ones."""
        with self._lock:
            self._accepting = False
            conns, self._conns = self._conns, []
        for s in conns:
            with contextlib.suppress(OSError):
                s.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                s.close()

    def restore(self) -> None:
        """Accept and forward connections again."""
        with self._lock:
            self._accepting = True
            self._hanging = False

    def hang(self) -> None:
        """Accept new connections but forward nothing (a database that hangs)."""
        with self._lock:
            self._accepting = True
            self._hanging = True

    def close(self) -> None:
        self._closed = True
        self.cut()
        with contextlib.suppress(OSError):
            self._srv.close()


@pytest.fixture()
def db_proxy(database_url: str) -> Iterator[DbProxy]:
    parts = urlsplit(database_url)
    proxy = DbProxy(parts.hostname or "127.0.0.1", parts.port or 5432, database_url)
    try:
        yield proxy
    finally:
        proxy.close()


@pytest.fixture()
def contract_send(client: TestClient) -> Callable[[str, dict[str, Any]], tuple[int, Any]]:
    """Send contract-check requests through the database-backed client."""

    def send(endpoint: str, body: dict[str, Any]) -> tuple[int, Any]:
        method, path = endpoint.split(" ", 1)
        response = client.request(method, path, json=body)
        try:
            return response.status_code, response.json()
        except ValueError:
            return response.status_code, response.text

    return send
