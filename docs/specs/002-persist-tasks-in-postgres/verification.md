# Verification — 002 Persist tasks in Postgres

**Result:** pass
**Commit:** 491ffbb · **Base:** 0820566 · **Trace:** 6/6 criteria named by tests (`tests/test_persist_acceptance.py`)

Test run (phase 3): `devbox run ci` green, 68 passed / 5 skipped (smoke tests without `SMOKE_BASE_URL`); `cplat spec test-diff`: no acceptance test changed after the freeze.

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-002.1 | met | `tests/test_persist_acceptance.py::test_tasks_survive_restart` | `src/taskboard42_api/tasks.py:83-108`, `src/taskboard42_api/main.py:34-49` | The first instance is shut down (its pool closed) and a second `create_app` on the same database lists `[a, b]` exactly as created: same `id`, `title`, `due_date` (incl. `null`), in order. The insert commits when the pool connection is returned (`tasks.py:88-93`); the list uses `ORDER BY seq` (`tasks.py:101`). |
| AC-002.2 | met | `tests/test_persist_acceptance.py::test_schema_created_at_startup` | `src/taskboard42_api/db.py:69-74`, `src/taskboard42_api/main.py:41-45`, `src/taskboard42_api/tasks.py:61-81` | The test asserts `to_regclass('public.tasks')` is NULL before startup, then `GET /tasks` 200 `[]` and `POST` 201. Schema: advisory lock + `CREATE TABLE IF NOT EXISTS`, run in the lifespan and lazily on first use. |
| AC-002.3 | met | `test_two_instances_share_tasks`, `test_alternating_instances_keep_creation_order` | `src/taskboard42_api/db.py:22` (shared identity `seq`), `src/taskboard42_api/tasks.py:101` | Two `create_app` instances open at once, each with its own pool; a task created on one shows up on the other; 6 tasks created alternately are listed in creation order by both instances. |
| AC-002.4 | met | `test_unreachable_database_answers_503`, `test_hanging_database_answers_503`, `test_outage_after_storing_answers_503` | `src/taskboard42_api/db.py:40-66` (timeouts 1.5 s checkout / 3 s connect / 3 s statement, error mapping), `src/taskboard42_api/main.py:59-73` (503 handler, `/ready` ping, `/health` without the database) | Exact body `{"detail": "storage unavailable"}`, JSON content type, `< 5 s` measured with `time.monotonic()` for POST and GET, `/ready` 503, `/health` 200. "No task is created" is checked: after the proxy is restored the list is `["Before"]` only (`During` is absent). |
| AC-002.5 | met | `test_recovers_without_restart`, `test_instance_started_during_outage_recovers` | `src/taskboard42_api/db.py:48` (`check_connection`), `:47` (`reconnect_timeout=5`), `src/taskboard42_api/tasks.py:61-81` (lazy schema retry) | Same instance throughout: `/ready` returns to 200 within 15 s, `POST` 201, and `GET` equals `[*before, after]`, so every task stored before the outage is listed. An instance started during the outage also recovers. |
| AC-002.6 | met | `test_contract_unchanged_on_persistent_store`, `test_title_limits_on_persistent_store`, `test_due_date_strict_on_persistent_store` (4 cases), `test_past_date_and_null_accepted`, `test_never_401_or_403_without_credentials`; also spec 001 `tests/test_tasks_acceptance.py` against the database and `tests/test_contract.py` | `src/taskboard42_api/tasks.py:25-50, 127-138` (models and routes unchanged) | Fields exactly `{id, title, due_date}`, title trimmed, `id`/extra input ignored, 200 and 201 chars after trimming, 422 with `loc == ["body","title"]` / `["body","due_date"]` and nothing stored, past date and `null` accepted, statuses `[201, 200, 422]` and never 401/403 without credentials. |

## Non-goals

The spec lists no non-goals. Spec notes respected: the in-memory store is deleted with no fallback (`tasks.py:53-115`); configuration comes only from `DATABASE_URL`/`PG*` (`db.py:34-37`). No template-owned files changed (Dockerfile, `ci.yml`, `devbox.json`, `CLAUDE.md` untouched). ✔

## Deviations from the plan

- `tests/test_persist_acceptance.py` and `tests/test_tasks_acceptance.py` are in no task's `files`: acceptance files written by the tester; the plan says so for the spec 001 file (`test_restart_clears_tasks` and the in-memory autouse fixture removed, AC-001.7 struck through as superseded by AC-002.1 in `docs/specs/001-create-and-list-in-memory-tasks/spec.md`). Acceptable.
- `contract/001-persistent-tasks-in-postgres-with-web.json`, `docs/adr/001-postgres-access-psycopg.md`, `docs/adr/README.md`, `docs/backlog.md`, `.secrets.baseline.json` are in no task's `files`: the contract copy from `/component:spec --from-plan`, the ADR design.md asks for, the backlog status, and a baseline line-number refresh. Acceptable.
- `DbProxy.hang()` in `tests/conftest.py` is not in design.md's fixture table: an extra outage mode (accept, forward nothing) used by `test_hanging_database_answers_503` to cover the "slow database" case of the contract's timeouts. Acceptable; it adds coverage, loosens nothing.
- All tasks t1 to t4 are `done: true`.

## Contract

Matches `design.md`: `create_pool` parameters (`db.py:40-56`), `ensure_schema`/`ping`/`storage_errors` signatures, `create_app(conninfo=None)` factory with lifespan, 503 handler and `/ready` `{"status": "ready"|"not ready"}` (`main.py:34-88`), table definition (`db.py:19-27`). Provider rules `title-required`, `title-min`, `title-max` checked by `tests/test_contract.py` through the `contract_send` override (`tests/conftest.py`). ✔

## Smoke

`tests/test_smoke_ready.py::test_ready_reports_ready` (read-only, outside TRACE) asserts 200 and the exact body `{"status": "ready"}`; it cannot pass without the database-backed readiness. No smoke finding.

## Mutation check (report only)

2 of 20 mutants tested in 89 s (time budget of 90 s, `--budget`); the score covers the tested ones.

0 of 2 mutants of the changed code were caught by the acceptance tests (0 %; spec 152, report only).

Survived (a test that names the criterion would fail if it checked this):
- `src/taskboard42_api/db.py:15 4242002 → 4242003`
- `src/taskboard42_api/db.py:37 return value → None`
