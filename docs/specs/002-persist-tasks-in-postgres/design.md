# Design — 002 Persist tasks in Postgres

## Decisions

- **Driver and pool: psycopg 3 (`psycopg[binary]`) with `psycopg_pool.ConnectionPool`, raw SQL, no ORM.** One table and two statements do not justify SQLAlchemy; the binary wheel brings libpq, so the Dockerfile stays as it is. The handlers stay sync `def` (FastAPI runs them in its thread pool), so the sync pool fits the existing code. This outlives the feature (every later table follows it), so it gets an ADR: `postgres-access-psycopg` (to be created with `cplat adr add`, see the report).
- **Schema at startup, idempotent DDL, no migration tool.** The schema is the API's private detail (system contract, Data). `ensure_schema()` runs `CREATE TABLE IF NOT EXISTS` inside one transaction that first takes `pg_advisory_xact_lock(4242002)`, so two replicas starting at once do not race on the catalog (AC-002.2, AC-002.3). A migration tool (Alembic) comes with the first change to an existing column, not before. Part of the same ADR.
- **Startup never fails because of the database.** The lifespan opens the pool without waiting and tries `ensure_schema()` once; when the database is down it logs `storage_unavailable` and the process starts anyway, so `/health` answers 200 and `/ready` 503 (AC-002.4). The store runs `ensure_schema()` lazily before its first statement until it has succeeded once, and again after an `UndefinedTable` error, so an instance started during an outage works once the database is back (AC-002.5).
- **Timeouts map onto the system contract's 5-second budget:** libpq `connect_timeout=3`, server `statement_timeout=3000` ms on every pooled connection, pool checkout wait `1.5` s. The worst case of a request is checkout 1.5 s + statement 3 s = 4.5 s, so `POST`/`GET /tasks` answer 503 within 5 s (AC-002.4). `/ready` uses checkout 1 s + `SET LOCAL statement_timeout = 1000` = at most 2 s.
- **Recovery without restart** comes from the pool: `check=ConnectionPool.check_connection` drops a broken connection at checkout, and `reconnect_timeout=5` makes a failed background reconnect give up quickly, so the next request grows the pool again instead of waiting for a minutes-long backoff (AC-002.5).
- **Every database failure is one error.** `psycopg.OperationalError` (which covers `PoolTimeout`, `PoolClosed`, `QueryCanceled` and refused connections) and `psycopg.InterfaceError` become `StorageUnavailable`, which one app exception handler turns into `503 {"detail": "storage unavailable"}`. Integrity and programming errors stay 500, because they are bugs and not outages.
- **The class keeps its name `TaskStore` and its methods `add`, `list`, `clear`** (design 001 planned this swap). It now takes a pool, and the in-memory implementation is deleted with no fallback (spec note).
- **`main.py` gets an app factory `create_app(conninfo: str | None = None) -> FastAPI`**, so tests can start a second instance and "restart" one in-process (AC-002.1, AC-002.3). `app = create_app()` stays at module level for uvicorn (`taskboard42_api.main:app`, Dockerfile unchanged) and for the existing metrics tests.
- **Configuration** is `DATABASE_URL`, falling back to the libpq variables `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER` and `PGPASSWORD` when `DATABASE_URL` is unset or empty (an empty conninfo makes libpq read them itself). A `+<driver>` suffix in the scheme (`postgresql+psycopg://`) is stripped. The URL is never logged. This follows the spec note "Database settings come from DATABASE_URL and PG*"; the tests' `TEST_DATABASE_URL` is test-only and not service configuration.
- **Tests run against a real Postgres:** `testcontainers` starts `postgres:16-alpine` once per test session (Docker is on GitHub's `ubuntu-latest`); `TEST_DATABASE_URL` overrides it for runners without Docker. The test job in `ci.yml` (a skeleton file) needs no change.
- **Outages are simulated with a TCP proxy** in `tests/conftest.py` that can cut every connection and refuse new ones, then accept again. It is deterministic and needs no Docker API (AC-002.4, AC-002.5).
- **No gitops change from this repo:** the system plan's gitops part provides `uses: postgres` (`DATABASE_URL`, `PG*`) and `replicas: 2` in dev; port and probe paths are unchanged.

## Modules

| Module | Responsibility | New / changed |
|---|---|---|
| `src/taskboard42_api/db.py` | conninfo from env, `create_pool`, `ensure_schema`, `ping`, `StorageUnavailable`, `storage_errors()` context manager | new |
| `src/taskboard42_api/tasks.py` | models unchanged; `TaskStore` backed by the pool; router unchanged | changed |
| `src/taskboard42_api/main.py` | `create_app` factory with lifespan (open pool, try schema, close pool); `StorageUnavailable` → 503 handler; `/ready` pings the database | changed |
| `tests/conftest.py` | `database_url`, `_clean_database`, `make_client`, `client`, `db_proxy`, `contract_send` fixtures | changed |
| `docs/env-vars.md` | `DATABASE_URL`, `PG*` | changed |

Public interface of `db.py`:

```python
SCHEMA_LOCK_ID = 4242002

class StorageUnavailable(Exception): ...          # the only error the routes see for an outage

def conninfo_from_env() -> str: ...                # DATABASE_URL with any "+driver" stripped, or "" (libpq then reads PG*)

def create_pool(conninfo: str | None = None) -> ConnectionPool:
    # ConnectionPool(conninfo if conninfo is not None else conninfo_from_env(),
    #   min_size=1, max_size=10, timeout=1.5, reconnect_timeout=5.0,
    #   check=ConnectionPool.check_connection, open=False, name="taskboard42-api",
    #   kwargs={"connect_timeout": 3, "options": "-c statement_timeout=3000",
    #           "application_name": "taskboard42-api"})

@contextmanager
def storage_errors() -> Iterator[None]: ...         # psycopg.OperationalError | psycopg.InterfaceError -> StorageUnavailable;
                                                     # logs "storage_unavailable" (warning) with error=<class name>, never the URL

def ensure_schema(pool: ConnectionPool) -> None: ...   # advisory lock + CREATE TABLE IF NOT EXISTS; raises StorageUnavailable

def ping(pool: ConnectionPool) -> bool: ...            # checkout timeout 1.0, SET LOCAL statement_timeout = 1000, SELECT 1;
                                                     # False on any psycopg error, never raises
```

`tasks.py` (models `TaskCreate`, `Task` and `_calendar_date` unchanged):

```python
class TaskStore:
    def __init__(self, pool: ConnectionPool) -> None: ...
    def ensure_schema(self) -> None: ...              # once; sets a flag under a threading.Lock
    def add(self, title: str, due_date: str | None) -> Task: ...   # id = uuid4, committed before it returns
    def list(self) -> list[Task]: ...                 # ORDER BY seq
    def clear(self) -> None: ...                      # TRUNCATE tasks (tests only)
# every method: ensure_schema() first; wrapped in storage_errors();
# on psycopg.errors.UndefinedTable: reset the flag, ensure_schema(), retry once

def get_task_store(request: Request) -> TaskStore: ...   # request.app.state.task_store, unchanged
```

`main.py`:

```python
def create_app(conninfo: str | None = None) -> FastAPI: ...
# lifespan: pool.open(wait=False); try store.ensure_schema() except StorageUnavailable: log, continue;
#           yield; pool.close(timeout=5)
# app.state.pool, app.state.task_store = TaskStore(pool)
# @exception_handler(StorageUnavailable) -> JSONResponse(503, {"detail": "storage unavailable"})
# /ready: db.ping(pool) -> 200 {"status": "ready"} | 503 {"status": "not ready"}
# /health, /ping, /metrics unchanged; MetricsMiddleware and tracing per app as today
app = create_app()
```

`configure_logging` and `configure_tracing` stay at module level, outside the factory, so several apps in one test process configure them once.

## Contract

Unchanged from spec 001 for `POST /tasks` and `GET /tasks` (AC-002.6): no authentication; request body `title` (trimmed, 1 to 200 characters, stored trimmed), `due_date` (`YYYY-MM-DD` or `null`, absent = `null`), other fields ignored; `201` → `{"id": "<uuid4>", "title": str, "due_date": "YYYY-MM-DD" | null}`; `200` → array of those objects in creation order (oldest first), `[]` when none; `422` → FastAPI's native body `{"detail": [{"type", "loc", "msg", "input"}]}` with `loc == ["body", "title"]` or `["body", "due_date"]`, nothing stored. Validation runs before the database is touched, so a 422 is answered even while the database is down.

New in this spec:

| Endpoint | Database reachable | Database unreachable or slow |
|---|---|---|
| `POST /tasks` (valid body) | `201`, task committed before the answer (AC-002.1) | `503 {"detail": "storage unavailable"}` within 5 s, nothing stored (AC-002.4) |
| `GET /tasks` | `200`, every stored task in creation order (AC-002.1, AC-002.3) | `503 {"detail": "storage unavailable"}` within 5 s (AC-002.4) |
| `GET /ready` | `200 {"status": "ready"}` | `503 {"status": "not ready"}` within 2 s (AC-002.4, AC-002.5) |
| `GET /health` | `200 {"status": "ok"}` | `200 {"status": "ok"}`, never touches the database (AC-002.4) |

The 503 body is exactly `{"detail": "storage unavailable"}`, `Content-Type: application/json`. Recovery needs no restart: once the database answers again, the next requests succeed (AC-002.5).

## Data

Table `tasks` in the database the conninfo names (`postgres`), created by `ensure_schema()`:

```sql
SELECT pg_advisory_xact_lock(4242002);
CREATE TABLE IF NOT EXISTS tasks (
    id         uuid        PRIMARY KEY,
    seq        bigint      GENERATED ALWAYS AS IDENTITY UNIQUE,   -- defines the list order (AC-002.1, AC-002.3)
    title      text        NOT NULL,
    due_date   date        NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
```

- Insert: `INSERT INTO tasks (id, title, due_date) VALUES (%s, %s, %s)` with `due_date` as `datetime.date` or `None`; the returned `Task` carries the id string, the trimmed title and the input date string.
- List: `SELECT id::text, title, due_date FROM tasks ORDER BY seq`; `due_date` is returned as `date.isoformat()` or `null`.
- The identity sequence is shared by all instances, so tasks created one after another through different instances list in that order (AC-002.3).
- Tasks held in memory by the old version are dropped at the switch (spec note, A2). No data migration.

## Testing notes

Fixtures in `tests/conftest.py`, the names the acceptance tests use:

| Fixture | Scope | What it gives |
|---|---|---|
| `database_url` | session | conninfo of a real Postgres: `TEST_DATABASE_URL` when set, else a `testcontainers` `postgres:16-alpine` started once; also sets `os.environ["DATABASE_URL"]` for the session |
| `_clean_database` | function, autouse | `DROP TABLE IF EXISTS tasks` before each test, so every test starts with an empty database without the service's table (AC-002.2) |
| `make_client` | function | `make_client(conninfo: str \| None = None) -> ContextManager[TestClient]`: a new `create_app(conninfo or database_url)` with its lifespan entered; leaving the block shuts the instance down (closes its pool). Two open at once are two instances (AC-002.3); close one and open another on the same URL for a restart (AC-002.1) |
| `client` | function | `make_client()` entered for the test, the default DB-backed client (used by `test_health.py` and the spec 001 acceptance tests) |
| `db_proxy` | function | a `DbProxy` on `127.0.0.1:<free port>` forwarding to `database_url`: `.url` (conninfo through the proxy), `.cut()` (closes every open connection and refuses new ones), `.restore()` (accepts again) |
| `contract_send` | function | override of the contract check's default, sending through `client`, so accepted boundary values answer 201 against the database |

- AC-002.4: `with make_client(db_proxy.url) as c:` store a task, `db_proxy.cut()`, then assert `POST` and `GET /tasks` answer 503 with the exact body in under 5 s (measure with `time.monotonic()`), `/ready` 503, `/health` 200, and after `db_proxy.restore()` no extra task exists. A conninfo to a closed port (`postgresql://u:p@127.0.0.1:1/x`) is the simpler "never reachable" case.
- AC-002.5: same proxy, then `db_proxy.restore()` and poll `/ready` until 200 (deadline 15 s), then `POST` 201 and `GET` lists every earlier task.
- AC-002.6: the spec 001 cases re-run against the database, plus no `401`/`403` without credentials.
- The spec 001 acceptance file `tests/test_tasks_acceptance.py` must lose `test_restart_clears_tasks` (AC-001.7, superseded by AC-002.1) and its local autouse fixture that assigns `app.state.task_store = TaskStore()`, because `TaskStore` now needs a pool and `client` already gives each test a clean database. The tester makes this change with the 002 acceptance tests; coders do not edit acceptance files.
- A read-only smoke check `GET /ready` answers 200 proves in every environment that the instance reaches its database (plan t4).
