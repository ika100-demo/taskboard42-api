"""FastAPI entry point for taskboard42-api."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from . import __version__, db
from .logging_config import configure_logging
from .metrics import MetricsMiddleware
from .tasks import TaskStore, router
from .tracing import configure_tracing, tracing_enabled

configure_logging(level=os.environ.get("LOG_LEVEL", "INFO"))
if tracing_enabled():
    configure_tracing()

log = structlog.get_logger()


class HealthResponse(BaseModel):
    status: str


def create_app(conninfo: str | None = None) -> FastAPI:
    """Build an app instance with its own pool; the lifespan opens and closes it."""
    pool = db.create_pool(conninfo)
    store = TaskStore(pool)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        pool.open(wait=False)
        try:
            await run_in_threadpool(store.ensure_schema)
        except db.StorageUnavailable:
            log.warning("schema_deferred")
        try:
            yield
        finally:
            await run_in_threadpool(pool.close, 5)

    application = FastAPI(title="taskboard42-api", version=__version__, lifespan=lifespan)
    application.add_middleware(MetricsMiddleware)
    if tracing_enabled():
        FastAPIInstrumentor.instrument_app(application)
    application.state.pool = pool
    application.state.task_store = store
    application.include_router(router)

    @application.exception_handler(db.StorageUnavailable)
    async def _storage_unavailable(_request: Request, _exc: db.StorageUnavailable) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "storage unavailable"})

    @application.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        """Liveness probe: 200 as long as the process responds."""
        return HealthResponse(status="ok")

    @application.get("/ready", response_model=HealthResponse)
    def ready() -> JSONResponse:
        """Readiness probe: 200 when the database answers, else 503."""
        if db.ping(pool):
            return JSONResponse(status_code=200, content={"status": "ready"})
        return JSONResponse(status_code=503, content={"status": "not ready"})

    @application.get("/ping")
    def ping() -> dict[str, str]:
        """Simple ping endpoint."""
        return {"pong": "taskboard42-api"}

    @application.get("/metrics")
    def metrics() -> Response:
        """Prometheus scrape endpoint."""
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return application


app = create_app()
