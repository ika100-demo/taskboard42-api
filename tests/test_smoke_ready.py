"""Read-only smoke check: GET /ready answers 200 when the database is reachable.

It reaches the service only through its URL and never writes, so it runs in every environment.
"""

from __future__ import annotations

import json
import urllib.request

import pytest


@pytest.mark.smoke
def test_ready_reports_ready(smoke_base_url: str) -> None:
    with urllib.request.urlopen(smoke_base_url + "/ready", timeout=10) as response:
        assert response.status == 200
        assert json.load(response) == {"status": "ready"}
