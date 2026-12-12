---
spec_id: 001-create-and-list-in-memory-tasks
shape: service-python
spec_hash: 79367852b6a1
summary: Open POST /tasks and GET /tasks backed by a per-process in-memory store
tasks:
  - id: t1
    title: Add tasks module (models, in-memory store, router) and wire it into the app
    files: [src/taskboard42_api/tasks.py, src/taskboard42_api/main.py, tests/conftest.py, tests/test_task_store.py]
    covers: [AC-001.1, AC-001.2, AC-001.3, AC-001.4, AC-001.5, AC-001.6, AC-001.7, AC-001.8]
    parallel_safe: true
    depends_on: []
    done: true
  - id: t2
    title: Add read-only smoke check for GET /tasks
    files: [tests/test_smoke_tasks_list.py]
    covers: []
    parallel_safe: true
    depends_on: []
    done: true
---

# Plan — 001 Create and list in-memory tasks

See [design.md](design.md) for the contract and module interface.

## t1 — Add tasks module (models, in-memory store, router) and wire it into the app

**Files:** src/taskboard42_api/tasks.py, src/taskboard42_api/main.py, tests/conftest.py, tests/test_task_store.py
**Covers:** AC-001.1, AC-001.2, AC-001.3, AC-001.4, AC-001.5, AC-001.6, AC-001.7, AC-001.8
**Goal:** Implement `POST /tasks` and `GET /tasks` exactly as the design's contract states, with tasks held in a `TaskStore` on `app.state.task_store`, and give every test a fresh store.

**Implementation notes:**
- `tasks.py`: `TaskCreate`, `Task`, `TaskStore`, `get_task_store`, `router` with the signatures in design.md; sync `def` handlers.
- `title`: `Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]`; `due_date`: `str | None` with the `_calendar_date` after-validator (regex then `date.fromisoformat`); keep pydantic's default `extra="ignore"`.
- `TaskStore`: list guarded by `threading.Lock`; `add` generates `str(uuid.uuid4())`; `list` returns a copy in insertion order; `clear` empties it.
- `POST /tasks` uses `status_code=201`, `response_model=Task`; `GET /tasks` uses `response_model=list[Task]`. No auth dependency on either.
- Log `task_created` with `task_id` via structlog; never log the title.
- `main.py`: `app.state.task_store = TaskStore()` and `app.include_router(router)`; leave health, ready, ping and metrics unchanged.
- `tests/conftest.py`: add an autouse fixture that sets `app.state.task_store = TaskStore()` before each test; keep `client`.
- `tests/test_task_store.py`: unit tests for `TaskStore` (order, copy semantics, clear, unique ids) and `_calendar_date` (valid date, `2027-02-30`, `tomorrow`, datetime string, `None`).

**Done when:** every acceptance test for AC-001.1 to AC-001.8 passes in-process, `tests/test_task_store.py` passes, and `devbox run quality` (ruff, strict mypy) is clean.

## t2 — Add read-only smoke check for GET /tasks

**Files:** tests/test_smoke_tasks_list.py
**Covers:** none (spec note: keeps staging and prod covered, since the AC-001.1 smoke test writes and runs only in dev)
**Goal:** A smoke test that reaches the deployed service through `smoke_base_url` and checks that `GET /tasks` answers 200 with a JSON array.

**Implementation notes:**
- Follow `tests/test_smoke_health.py`: `@pytest.mark.smoke`, `urllib.request`, timeout 10 s; no `writes` marker.
- Assert status 200 and `isinstance(json.load(response), list)`; never assert on the contents, as other data may exist.

**Done when:** the test is collected and skipped without `SMOKE_BASE_URL`, and `devbox run quality` is clean.
