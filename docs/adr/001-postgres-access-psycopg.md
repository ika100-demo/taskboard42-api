# ADR-001: Postgres access psycopg

**Status:** Proposed (2026-12-13)

## Context

Spec 002 moves tasks from memory to Postgres. The service has one table and two statements, uses sync FastAPI handlers, and runs several replicas that may start at the same time. Every later table will follow whatever access pattern is chosen now.

## Decision

Access Postgres through psycopg 3 and psycopg_pool with plain SQL; the service creates its schema at startup with idempotent SQL under an advisory lock, without a migration tool until a column changes

## Consequences

- No ORM and no migration tool: simple, and the binary wheel keeps the Dockerfile unchanged.
- Replicas starting together do not race on the schema, because DDL runs under `pg_advisory_xact_lock`.
- The first change to an existing column needs a migration tool (Alembic); introduce it then, not before.
- Database failures map to one `StorageUnavailable` error and a 503; later code must keep that mapping.
