"""Unit tests for TaskStore and the due_date validator."""

from __future__ import annotations

import pytest

from taskboard42_api.tasks import TaskStore, _calendar_date


def test_list_keeps_creation_order() -> None:
    store = TaskStore()
    for title in ("a", "b", "c"):
        store.add(title, None)
    assert [t.title for t in store.list()] == ["a", "b", "c"]


def test_list_returns_copy() -> None:
    store = TaskStore()
    store.add("a", None)
    store.list().clear()
    assert len(store.list()) == 1


def test_clear_empties_store() -> None:
    store = TaskStore()
    store.add("a", "2027-01-15")
    store.clear()
    assert store.list() == []


def test_ids_are_unique_for_duplicate_titles() -> None:
    store = TaskStore()
    first = store.add("same", None)
    second = store.add("same", None)
    assert first.id != second.id


def test_calendar_date_valid() -> None:
    assert _calendar_date("2027-01-15") == "2027-01-15"


def test_calendar_date_none() -> None:
    assert _calendar_date(None) is None


@pytest.mark.parametrize("value", ["2027-02-30", "tomorrow", "2027-01-15T10:00:00"])
def test_calendar_date_rejects(value: str) -> None:
    with pytest.raises(ValueError, match="calendar date"):
        _calendar_date(value)
