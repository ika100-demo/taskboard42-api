"""In-memory tasks: models, store and router."""

import re
import threading
import uuid
from datetime import date
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Request
from pydantic import AfterValidator, BaseModel, StringConstraints

log = structlog.get_logger()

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
    """Thread-safe in-memory task list in creation order."""

    def __init__(self) -> None:
        self._tasks: list[Task] = []
        self._lock = threading.Lock()

    def add(self, title: str, due_date: str | None) -> Task:
        task = Task(id=str(uuid.uuid4()), title=title, due_date=due_date)
        with self._lock:
            self._tasks.append(task)
        return task

    def list(self) -> list[Task]:
        with self._lock:
            return self._tasks.copy()

    def clear(self) -> None:
        with self._lock:
            self._tasks.clear()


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
