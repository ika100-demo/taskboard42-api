"""Tasks: models, Postgres-backed store and router."""

import re
import threading
import uuid
from collections.abc import Callable
from datetime import date
from typing import Annotated, TypeVar

import psycopg
import structlog
from fastapi import APIRouter, Depends, Request
from psycopg_pool import ConnectionPool
from pydantic import AfterValidator, BaseModel, StringConstraints

from . import db

log = structlog.get_logger()

T = TypeVar("T")

_DATE_RE = r"\d{4}-\d{2}-\d{2}"


def _calendar_date(v: str | None) -> str | None:
    """Accept None or a YYYY-MM-DD calendar date; return the input string."""
    if v is None:
        return None
    try:
        if re.fullmatch(_DATE_RE, v) is None:
            raise ValueError
        date.fromisoformat(v)
    except ValueError:
        raise ValueError("due_date must be a calendar date YYYY-MM-DD") from None
    return v


class TaskCreate(BaseModel):
    """Request body of POST /tasks (unknown fields, such as id, are ignored)."""

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    due_date: Annotated[str | None, AfterValidator(_calendar_date)] = None


class Task(BaseModel):
    """A stored task."""

    id: str
    title: str
    due_date: str | None


class TaskStore:
    """Task list in creation order, stored in Postgres through a pool."""

    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool
        self._schema_ready = False
        self._lock = threading.Lock()

    def ensure_schema(self) -> None:
        """Create the schema once; a failure leaves it to the next call."""
        with self._lock:
            if self._schema_ready:
                return
            db.ensure_schema(self._pool)
            self._schema_ready = True

    def _reset_schema(self) -> None:
        with self._lock:
            self._schema_ready = False

    def _run(self, work: Callable[[], T]) -> T:
        with db.storage_errors():
            self.ensure_schema()
            try:
                return work()
            except psycopg.errors.UndefinedTable:
                self._reset_schema()
                self.ensure_schema()
                return work()

    def add(self, title: str, due_date: str | None) -> Task:
        task = Task(id=str(uuid.uuid4()), title=title, due_date=due_date)
        parsed = date.fromisoformat(due_date) if due_date is not None else None

        def work() -> Task:
            with self._pool.connection() as conn:
                conn.execute(
                    "INSERT INTO tasks (id, title, due_date) VALUES (%s, %s, %s)",
                    (task.id, task.title, parsed),
                )
            return task

        return self._run(work)

    def list(self) -> list[Task]:
        def work() -> list[Task]:
            with self._pool.connection() as conn:
                rows = conn.execute(
                    "SELECT id::text, title, due_date FROM tasks ORDER BY seq"
                ).fetchall()
            return [
                Task(id=r[0], title=r[1], due_date=r[2].isoformat() if r[2] is not None else None)
                for r in rows
            ]

        return self._run(work)

    def clear(self) -> None:
        def work() -> None:
            with self._pool.connection() as conn:
                conn.execute("TRUNCATE tasks")

        self._run(work)


def get_task_store(request: Request) -> TaskStore:
    """Return the task store held on the app state."""
    store: TaskStore = request.app.state.task_store
    return store


router = APIRouter()


@router.post("/tasks", status_code=201, response_model=Task)
def create_task(body: TaskCreate, store: Annotated[TaskStore, Depends(get_task_store)]) -> Task:
    """Create a task."""
    task = store.add(body.title, body.due_date)
    log.info("task_created", task_id=task.id)
    return task


@router.get("/tasks", response_model=list[Task])
def list_tasks(store: Annotated[TaskStore, Depends(get_task_store)]) -> list[Task]:
    """List tasks in creation order."""
    return store.list()
