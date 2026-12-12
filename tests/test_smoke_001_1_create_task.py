"""Smoke test for AC-001.1: creating a task answers 201 at the base URL."""

from __future__ import annotations

import json
import urllib.request
import uuid

import pytest


@pytest.mark.smoke
@pytest.mark.writes
def test_create_task_at_the_base_url(smoke_base_url: str) -> None:  # AC-001.1
    title = f"smoke-{uuid.uuid4()}"
    request = urllib.request.Request(
        smoke_base_url + "/tasks",
        data=json.dumps({"title": title, "due_date": "2027-01-15"}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        assert response.status == 201
        body = json.load(response)
    assert isinstance(body["id"], str) and body["id"]
    assert body["title"] == title
    assert body["due_date"] == "2027-01-15"
