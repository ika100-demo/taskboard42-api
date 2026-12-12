# Architecture decision records

| ADR | Decision |
|---|---|
| [001](001-postgres-access-psycopg.md) | Access Postgres through psycopg 3 and psycopg_pool with plain SQL; the service creates its schema at startup with idempotent SQL under an advisory lock, without a migration tool until a column changes |
