"""Acceptance tests for spec 002: tasks persist in Postgres."""

from __future__ import annotations

import time

import psycopg
import pytest
from fastapi.testclient import TestClient

UNAVAILABLE = {"detail": "storage unavailable"}
UNREACHABLE = "postgresql://u:p@127.0.0.1:1/x"


def _wait_ready(c: TestClient, deadline_s: float = 15.0) -> bool:
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        if c.get("/ready").status_code == 200:
            return True
        time.sleep(0.3)
    return False


def test_tasks_survive_restart(make_client) -> None:  # AC-002.1
    with make_client() as first:
        a = first.post("/tasks", json={"title": "A", "due_date": "2027-01-15"})
        b = first.post("/tasks", json={"title": "B"})
        assert a.status_code == 201 and b.status_code == 201
        created = [a.json(), b.json()]
    with make_client() as second:
        r = second.get("/tasks")
        assert r.status_code == 200
        assert r.json() == created
        assert [t["title"] for t in r.json()] == ["A", "B"]
        assert r.json()[0]["due_date"] == "2027-01-15"
        assert r.json()[1]["due_date"] is None


def test_schema_created_at_startup(make_client, database_url: str) -> None:  # AC-002.2
    with psycopg.connect(database_url) as conn:
        row = conn.execute("SELECT to_regclass('public.tasks')").fetchone()
        assert row is not None and row[0] is None
    with make_client() as c:
        g = c.get("/tasks")
        assert g.status_code == 200
        assert g.json() == []
        p = c.post("/tasks", json={"title": "First"})
        assert p.status_code == 201


def test_two_instances_share_tasks(make_client) -> None:  # AC-002.3
    with make_client() as one, make_client() as two:
        created = one.post("/tasks", json={"title": "via one"})
        assert created.status_code == 201
        assert created.json() in two.get("/tasks").json()


def test_alternating_instances_keep_creation_order(make_client) -> None:  # AC-002.3
    with make_client() as one, make_client() as two:
        titles = []
        for i in range(6):
            target = one if i % 2 == 0 else two
            title = f"t{i}"
            assert target.post("/tasks", json={"title": title}).status_code == 201
            titles.append(title)
        for c in (one, two):
            r = c.get("/tasks")
            assert r.status_code == 200
            assert [t["title"] for t in r.json()] == titles


def test_unreachable_database_answers_503(make_client) -> None:  # AC-002.4
    with make_client(UNREACHABLE) as c:
        start = time.monotonic()
        p = c.post("/tasks", json={"title": "Nope"})
        assert p.status_code == 503
        assert p.json() == UNAVAILABLE
        assert time.monotonic() - start < 5
        start = time.monotonic()
        g = c.get("/tasks")
        assert g.status_code == 503
        assert g.json() == UNAVAILABLE
        assert g.headers["content-type"].startswith("application/json")
        assert p.headers["content-type"].startswith("application/json")
        assert time.monotonic() - start < 5
        assert c.get("/ready").status_code == 503
        assert c.get("/health").status_code == 200


def test_hanging_database_answers_503(make_client, db_proxy) -> None:  # AC-002.4
    db_proxy.hang()
    with make_client(db_proxy.url) as c:
        start = time.monotonic()
        p = c.post("/tasks", json={"title": "Hang"})
        assert p.status_code == 503
        assert p.json() == UNAVAILABLE
        assert time.monotonic() - start < 5
        start = time.monotonic()
        g = c.get("/tasks")
        assert g.status_code == 503
        assert g.json() == UNAVAILABLE
        assert time.monotonic() - start < 5
        assert c.get("/health").status_code == 200


def test_outage_after_storing_answers_503(make_client, db_proxy) -> None:  # AC-002.4
    with make_client(db_proxy.url) as c:
        assert c.post("/tasks", json={"title": "Before"}).status_code == 201
        db_proxy.cut()
        start = time.monotonic()
        p = c.post("/tasks", json={"title": "During"})
        assert p.status_code == 503
        assert p.json() == UNAVAILABLE
        assert time.monotonic() - start < 5
        start = time.monotonic()
        g = c.get("/tasks")
        assert g.status_code == 503
        assert g.json() == UNAVAILABLE
        assert time.monotonic() - start < 5
        assert c.get("/ready").status_code == 503
        assert c.get("/health").status_code == 200
        db_proxy.restore()
        assert _wait_ready(c)
        assert [t["title"] for t in c.get("/tasks").json()] == ["Before"]


def test_recovers_without_restart(make_client, db_proxy) -> None:  # AC-002.5
    with make_client(db_proxy.url) as c:
        before = [
            c.post("/tasks", json={"title": "one"}).json(),
            c.post("/tasks", json={"title": "two"}).json(),
        ]
        db_proxy.cut()
        assert c.get("/tasks").status_code == 503
        assert c.get("/ready").status_code == 503
        db_proxy.restore()
        assert _wait_ready(c)
        after = c.post("/tasks", json={"title": "three"})
        assert after.status_code == 201
        listed = c.get("/tasks")
        assert listed.status_code == 200
        assert listed.json() == [*before, after.json()]


def test_instance_started_during_outage_recovers(make_client, db_proxy) -> None:  # AC-002.5
    db_proxy.cut()
    with make_client(db_proxy.url) as c:
        assert c.get("/health").status_code == 200
        assert c.get("/ready").status_code == 503
        db_proxy.restore()
        assert _wait_ready(c)
        assert c.post("/tasks", json={"title": "late"}).status_code == 201
        assert [t["title"] for t in c.get("/tasks").json()] == ["late"]


def test_contract_unchanged_on_persistent_store(client: TestClient) -> None:  # AC-002.6
    p = client.post(
        "/tasks", json={"title": "  Buy milk  ", "due_date": "2027-01-15", "id": "x", "extra": 1}
    )
    assert p.status_code == 201
    body = p.json()
    assert set(body) == {"id", "title", "due_date"}
    assert body["title"] == "Buy milk"
    assert body["due_date"] == "2027-01-15"
    assert body["id"] != "x" and len(body["id"]) == 36
    assert client.get("/tasks").json() == [body]


def test_title_limits_on_persistent_store(client: TestClient) -> None:  # AC-002.6
    assert client.post("/tasks", json={"title": "x" * 200}).status_code == 201
    assert client.post("/tasks", json={"title": " " + "y" * 200 + " "}).status_code == 201
    assert client.get("/tasks").json()[1]["title"] == "y" * 200
    for bad in ({}, {"title": ""}, {"title": "   "}, {"title": "x" * 201}, {"title": 5}):
        r = client.post("/tasks", json=bad)
        assert r.status_code == 422
        assert any(e["loc"] == ["body", "title"] for e in r.json()["detail"])
    assert len(client.get("/tasks").json()) == 2


@pytest.mark.parametrize("due", ["2027-02-30", "tomorrow", "2027-01-15T10:00:00", 20270115])
def test_due_date_strict_on_persistent_store(client: TestClient, due: object) -> None:  # AC-002.6
    r = client.post("/tasks", json={"title": "Bad date", "due_date": due})
    assert r.status_code == 422
    assert any(e["loc"] == ["body", "due_date"] for e in r.json()["detail"])
    assert client.get("/tasks").json() == []


def test_past_date_and_null_accepted(client: TestClient) -> None:  # AC-002.6
    past = client.post("/tasks", json={"title": "old", "due_date": "1999-12-31"})
    assert past.status_code == 201 and past.json()["due_date"] == "1999-12-31"
    null = client.post("/tasks", json={"title": "none", "due_date": None})
    assert null.status_code == 201 and null.json()["due_date"] is None


def test_never_401_or_403_without_credentials(client: TestClient) -> None:  # AC-002.6
    responses = [
        client.post("/tasks", json={"title": "Open"}),
        client.get("/tasks"),
        client.post("/tasks", json={}),
    ]
    assert [r.status_code for r in responses] == [201, 200, 422]
    assert all(r.status_code not in (401, 403) for r in responses)
