# Design — 001 Create and list in-memory tasks

## Decisions

- One new module `tasks.py` holds the request/response models, a `TaskStore` and an `APIRouter`; `main.py` only includes the router and creates the store. It extends the existing single-package layout instead of adding a layered `api/`/`domain/` tree for two endpoints.
- The store is a `TaskStore` instance on `app.state.task_store`, reached by the handlers through the FastAPI dependency `get_task_store(request)`. Process memory is the only state (AC-001.7); a restart, or replacing `app.state.task_store`, starts from `[]`. A later persistence spec swaps the class behind the same three methods.
- The store guards its list with a `threading.Lock`: the handlers are sync `def`, so FastAPI runs them in a thread pool, and concurrent appends must neither be lost nor reorder the list (AC-001.5).
- `due_date` is validated by a strict check (regex `^\d{4}-\d{2}-\d{2}$` then `datetime.date.fromisoformat`), not by pydantic's lax `date` type, because lax mode accepts `"2027-01-15T00:00:00"` and integer timestamps, which AC-001.4 rejects.
- `title` is `str` in pydantic v2 lax mode, which already rejects numbers, booleans and objects; `StringConstraints(strip_whitespace=True, min_length=1, max_length=200)` trims first, then checks the length (A2, AC-001.3).
- Invalid input uses FastAPI's native 422 (A5); no custom exception handler.
- No ADR: in-memory storage is a stop-gap this feature owns, and the next persistence spec replaces it.
- Single replica (spec note): the service cannot enforce it; the gitops entry must keep `replicas: 1` while storage is in memory. No code change.

## Modules

| Module | Responsibility | New / changed |
|---|---|---|
| `src/taskboard42_api/tasks.py` | `TaskCreate`, `Task` models; `TaskStore`; `get_task_store`; `router` with `POST /tasks`, `GET /tasks` | new |
| `src/taskboard42_api/main.py` | `app.state.task_store = TaskStore()`; `app.include_router(tasks.router)` | changed |
| `tests/conftest.py` | autouse fixture giving every test a fresh store | changed |

Public interface of `tasks.py`:

```python
class TaskCreate(BaseModel):            # extra fields ignored (pydantic default), A8; a client "id" is dropped, A4
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    due_date: Annotated[str | None, AfterValidator(_calendar_date)] = None

class Task(BaseModel):
    id: str
    title: str
    due_date: str | None                # always serialized, null when absent (AC-001.2)

class TaskStore:
    def add(self, title: str, due_date: str | None) -> Task: ...   # id = str(uuid.uuid4())
    def list(self) -> list[Task]: ...                              # copy, creation order
    def clear(self) -> None: ...

def get_task_store(request: Request) -> TaskStore: ...             # returns request.app.state.task_store
router: APIRouter
```

`_calendar_date(v)`: `None` passes; otherwise `re.fullmatch(r"\d{4}-\d{2}-\d{2}", v)` and `date.fromisoformat(v)` must both succeed, else `ValueError("due_date must be a calendar date YYYY-MM-DD")`. The stored and returned value is the input string, which is already canonical.

`POST /tasks` logs one structlog event `task_created` with `task_id` (never the title).

## Contract

No authentication on either endpoint; requests without credentials or an `Authorization` header succeed (AC-001.8).

`POST /tasks`, body `application/json`:

| Field | Type | Rule |
|---|---|---|
| `title` | string, required | trimmed, then 1–200 characters; stored trimmed |
| `due_date` | string or null, optional | calendar date `YYYY-MM-DD`; past dates accepted; absent = `null` |
| any other field (including `id`) | — | ignored |

- `201` → `{"id": "<uuid4 string>", "title": "<trimmed title>", "due_date": "YYYY-MM-DD" | null}` (AC-001.1, AC-001.2). Duplicate titles create new tasks (A7).
- `422` → FastAPI's standard body, nothing stored (AC-001.3, AC-001.4):

  ```json
  {"detail": [{"type": "<pydantic error type>", "loc": ["body", "title"], "msg": "<text>", "input": "<value>"}]}
  ```

  At least one `detail` entry has `loc == ["body", "title"]` for a title error (missing, non-string, empty or whitespace-only, over 200 characters) and `loc == ["body", "due_date"]` for a due-date error (`"2027-02-30"`, `"tomorrow"`, `"2027-01-15T10:00:00"`, a number). Tests assert on `loc`, not on `type` or `msg`. A body that is not a JSON object also answers 422 (`loc: ["body"]`).

`GET /tasks`:

- `200` → JSON array of `Task` objects in creation order, every task held, no pagination (AC-001.5, A6); `[]` when none (AC-001.6).

## Data

In-memory `list[Task]` inside `TaskStore`, one per process, lost on restart (AC-001.7). No migration, no configuration.

## Testing notes

- `tests/conftest.py` gets an autouse fixture that sets `app.state.task_store = TaskStore()` before each test, so every test (acceptance and unit) starts with an empty list. The existing `client` fixture stays as it is.
- AC-001.7 (restart) is simulated in-process: create tasks, then `app.state.task_store = TaskStore()` (what process start does), then `GET /tasks` returns `[]`.
- AC-001.1 is a smoke criterion: its smoke test is `@pytest.mark.smoke` + `@pytest.mark.writes`, uses a `smoke-<uuid>` title and only `POST`s (dev only).
- A read-only smoke check (`GET /tasks` answers 200 with a JSON array) keeps staging and prod covered (spec note); plan task t2 writes it.
