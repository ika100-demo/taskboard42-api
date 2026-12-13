---
spec_id: 002-persist-tasks-in-postgres
shape: service-python
spec_hash: a026abeb6b68
summary: Replace the in-memory TaskStore with a pooled Postgres store, schema at startup, 503 and readiness on outages
tasks:
  - id: t1
    title: Add psycopg, psycopg-pool and testcontainers dependencies
    files: [pyproject.toml, uv.lock]
    covers: []
    parallel_safe: true
    depends_on: []
    done: true
  - id: t2
    title: Add db module (pool, schema, ping, StorageUnavailable) and the Postgres test fixtures
    files: [src/taskboard42_api/db.py, tests/test_db.py, tests/conftest.py, docs/project-notes.md]
    covers: [AC-002.2, AC-002.4, AC-002.5]
    parallel_safe: false
    depends_on: [t1]
    done: true
  - id: t3
    title: Back TaskStore with Postgres, add the app factory, 503 handler and DB readiness
    files: [src/taskboard42_api/tasks.py, src/taskboard42_api/main.py, tests/conftest.py, tests/test_task_store.py, docs/env-vars.md]
    covers: [AC-002.1, AC-002.2, AC-002.3, AC-002.4, AC-002.5, AC-002.6]
    parallel_safe: false
    depends_on: [t2]
    done: true
  - id: t4
    title: Add read-only smoke check for GET /ready
    files: [tests/test_smoke_ready.py]
    covers: []
    parallel_safe: true
    depends_on: []
    done: true
---

# Plan — 002 Persist tasks in Postgres

See [design.md](design.md) for the decisions, the contract, the table and the test fixtures.

The tester also updates the spec 001 acceptance file `tests/test_tasks_acceptance.py` (drop `test_restart_clears_tasks` for the superseded AC-001.7 and the local autouse fixture that builds `TaskStore()`); no task here lists it, because coders do not edit acceptance files.

## t1 — Add psycopg, psycopg-pool and testcontainers dependencies

**Files:** pyproject.toml, uv.lock
**Covers:** none (the packages the later tasks and the acceptance tests import)
**Goal:** Make the driver, the pool and the test database container available, with a lock file that matches.

**Implementation notes:**
- `[project] dependencies`: add `"psycopg[binary]>=3.2"` and `"psycopg-pool>=3.2"` (3.2 brings `ConnectionPool.check_connection`).
- `[project.optional-dependencies] dev`: add `"testcontainers>=4.8"`.
- Regenerate `uv.lock` through devbox only (`devbox run test-fast`: its init hook runs `uv sync --all-extras`, which relocks); never `uv add` or `pip`.
- `devbox run audit` must stay clean.

**Done when:** `uv.lock` holds the three packages, `devbox run quality` and `devbox run audit` pass, and the existing tests still pass.

## t2 — Add db module (pool, schema, ping, StorageUnavailable) and the Postgres test fixtures

**Files:** src/taskboard42_api/db.py, tests/test_db.py, tests/conftest.py, docs/project-notes.md
**Covers:** AC-002.2, AC-002.4, AC-002.5
**Goal:** The database layer of design.md, tested against a real Postgres, plus the session database and the cuttable proxy the acceptance tests need. The app does not use it yet.

**Implementation notes:**
- `db.py`: `SCHEMA_LOCK_ID`, `StorageUnavailable`, `conninfo_from_env`, `create_pool`, `storage_errors`, `ensure_schema`, `ping` with the exact signatures and pool parameters in design.md; strict mypy.
- `conninfo_from_env`: `DATABASE_URL` with a `+<driver>` scheme suffix stripped; `""` when unset or empty (libpq then reads `PG*`). Never log it.
- `ensure_schema`: one transaction, `SELECT pg_advisory_xact_lock(SCHEMA_LOCK_ID)` then the `CREATE TABLE IF NOT EXISTS tasks` of design.md (Data).
- `ping`: `pool.connection(timeout=1.0)`, `SET LOCAL statement_timeout = 1000`, `SELECT 1`; returns `False` on any `psycopg.Error`, never raises.
- `storage_errors`: maps `psycopg.OperationalError` and `psycopg.InterfaceError` to `StorageUnavailable`, logs `storage_unavailable` (warning) with `error=<class name>`.
- `tests/conftest.py`: add `database_url` (session; `TEST_DATABASE_URL` or `testcontainers` `PostgresContainer("postgres:16-alpine")` with a driverless URL; sets `os.environ["DATABASE_URL"]`), `_clean_database` (autouse, `DROP TABLE IF EXISTS tasks`), and `db_proxy` (`DbProxy` with `.url`, `.cut()`, `.restore()`: a threaded TCP forwarder on a free localhost port that closes all live sockets and refuses on `cut`). Keep `client` and the in-memory autouse fixture as they are; t3 replaces them.
- `tests/test_db.py`: `conninfo_from_env` (URL, `+psycopg` stripped, unset gives `""`); `ensure_schema` twice and from two threads at once without error; `ping` true on the database, false through a cut `db_proxy` within 2 s; `storage_errors` turns a refused connection into `StorageUnavailable`.
- `docs/project-notes.md` (create): tests need Docker for the session Postgres, or `TEST_DATABASE_URL` pointing at a disposable database (its `tasks` table is dropped before every test).

**Done when:** `tests/test_db.py` passes against the container, all existing tests still pass, and `devbox run quality` is clean.

## t3 — Back TaskStore with Postgres, add the app factory, 503 handler and DB readiness

**Files:** src/taskboard42_api/tasks.py, src/taskboard42_api/main.py, tests/conftest.py, tests/test_task_store.py, docs/env-vars.md
**Covers:** AC-002.1, AC-002.2, AC-002.3, AC-002.4, AC-002.5, AC-002.6
**Goal:** Swap the in-memory store for the Postgres one behind the unchanged routes and models, with the lifespan, the 503 mapping and the database readiness check of design.md.

**Implementation notes:**
- `tasks.py`: delete the in-memory list; `TaskStore(pool)` with `ensure_schema`, `add`, `list`, `clear` as in design.md (lazy schema under a `threading.Lock`, `UndefinedTable` resets the flag and retries once, every call inside `storage_errors()`). `TaskCreate`, `Task`, `_calendar_date`, `get_task_store` and the router stay as they are; still log `task_created` with `task_id` only.
- `main.py`: `create_app(conninfo=None)` with the lifespan (`pool.open(wait=False)`, try `ensure_schema`, `pool.close(timeout=5)`), `app.state.pool` and `app.state.task_store`, the `StorageUnavailable` handler (`503 {"detail": "storage unavailable"}`), `/ready` via `db.ping` (`200 {"status": "ready"}` / `503 {"status": "not ready"}`); `/health`, `/ping`, `/metrics`, middleware and tracing unchanged; `app = create_app()` at module level; logging and tracing setup stay outside the factory.
- `tests/conftest.py`: remove the in-memory autouse fixture; add `make_client` (context manager entering `TestClient(create_app(conninfo or database_url))`) and make `client` use it; override `contract_send` to send through `client`.
- `tests/test_task_store.py`: keep the `_calendar_date` tests; replace the in-memory store tests with ones on `TaskStore(pool)` against `database_url`: creation order, unique ids for duplicate titles, `due_date` round trip and `None`, `clear`, `StorageUnavailable` through a cut `db_proxy`, recreation of a dropped table.
- `docs/env-vars.md`: a "Database" section with `DATABASE_URL` (no default; `postgresql://user:pass@host:5432/postgres`, injected by `uses: postgres`) and `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD` (used when `DATABASE_URL` is unset), plus the fixed timeouts (connect 3 s, statement 3 s, ready 2 s).

**Done when:** every acceptance test for AC-002.1 to AC-002.6 and the remaining spec 001 acceptance tests pass, the contract check passes, `tests/test_health.py`, `tests/test_metrics.py` and `tests/test_task_store.py` pass, and `devbox run quality` is clean.

## t4 — Add read-only smoke check for GET /ready

**Files:** tests/test_smoke_ready.py
**Covers:** none (keeps staging and prod checking that each instance reaches its database; the AC-002 criteria are proven in-process)
**Goal:** A smoke test that reaches the deployed service through `smoke_base_url` and checks that `GET /ready` answers 200 with `{"status": "ready"}`.

**Implementation notes:**
- Follow `tests/test_smoke_tasks_list.py`: `@pytest.mark.smoke`, `urllib.request`, timeout 10 s; no `writes` marker.

**Done when:** the test is collected and skipped without `SMOKE_BASE_URL`, and `devbox run quality` is clean.
