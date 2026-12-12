"""Read-only smoke check: GET /tasks answers with a JSON array.

It reaches the service only through its URL and never writes, so it runs in every environment.
It does not assert on contents, because other data may exist.
"""

from __future__ import annotations

import json
import urllib.request

import pytest


@pytest.mark.smoke
def test_list_tasks_answers_with_an_array(smoke_base_url: str) -> None:
    with urllib.request.urlopen(smoke_base_url + "/tasks", timeout=10) as response:
        assert response.status == 200
        assert isinstance(json.load(response), list)
