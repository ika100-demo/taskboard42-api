"""Acceptance tests for spec 001: create and list in-memory tasks."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from taskboard42_api.main import app


@pytest.fixture(autouse=True)
def _fresh_store() -> None:
    from taskboard42_api.tasks import TaskStore

    app.state.task_store = TaskStore()


def _loc_names(response, field: str) -> bool:
    return any(e.get("loc") == ["body", field] for e in response.json()["detail"])


def test_create_task_with_due_date(client: TestClient) -> None:  # AC-001.1
    r = client.post("/tasks", json={"title": "Buy milk", "due_date": "2027-01-15"})
    assert r.status_code == 201
    body = r.json()
    assert isinstance(body["id"], str) and body["id"]
    assert body["title"] == "Buy milk"
    assert body["due_date"] == "2027-01-15"


def test_create_task_without_due_date(client: TestClient) -> None:  # AC-001.2
    r = client.post("/tasks", json={"title": "Call Bob"})
    assert r.status_code == 201
    assert r.json()["due_date"] is None


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"title": 123},
        {"title": ""},
        {"title": "   "},
        {"title": "x" * 201},
    ],
)
def test_invalid_title_rejected(client: TestClient, payload: dict) -> None:  # AC-001.3
    r = client.post("/tasks", json=payload)
    assert r.status_code == 422
    assert _loc_names(r, "title")
    after = client.get("/tasks")
    assert after.status_code == 200
    assert after.json() == []


@pytest.mark.parametrize("due", ["2027-02-30", "tomorrow", "2027-01-15T10:00:00"])
def test_invalid_due_date_rejected(client: TestClient, due: str) -> None:  # AC-001.4
    r = client.post("/tasks", json={"title": "Bad date", "due_date": due})
    assert r.status_code == 422
    assert _loc_names(r, "due_date")
    assert client.get("/tasks").json() == []


def test_list_in_creation_order(client: TestClient) -> None:  # AC-001.5
    created = []
    for title in ["A", "B", "C"]:
        r = client.post("/tasks", json={"title": title})
        assert r.status_code == 201
        created.append(r.json())
    r = client.get("/tasks")
    assert r.status_code == 200
    assert r.json() == created
    assert [t["title"] for t in r.json()] == ["A", "B", "C"]


def test_list_empty(client: TestClient) -> None:  # AC-001.6
    r = client.get("/tasks")
    assert r.status_code == 200
    assert r.json() == []


def test_restart_clears_tasks(client: TestClient) -> None:  # AC-001.7
    from taskboard42_api.tasks import TaskStore

    assert client.post("/tasks", json={"title": "Before restart"}).status_code == 201
    assert len(client.get("/tasks").json()) == 1
    app.state.task_store = TaskStore()
    r = client.get("/tasks")
    assert r.status_code == 200
    assert r.json() == []


def test_no_auth_required(client: TestClient) -> None:  # AC-001.8
    p = client.post("/tasks", json={"title": "Open"})
    assert p.status_code == 201
    g = client.get("/tasks")
    assert g.status_code == 200
