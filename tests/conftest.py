"""Shared pytest fixtures."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from taskboard42_api.main import app
from taskboard42_api.tasks import TaskStore


@pytest.fixture(autouse=True)
def _fresh_task_store() -> None:
    """Give every test an empty task store."""
    app.state.task_store = TaskStore()


@pytest.fixture()
def client() -> TestClient:
    """A TestClient for the FastAPI application."""
    return TestClient(app)
