# Verification — 001 Create and list in-memory tasks

**Result:** pass
**Commit:** 277b711 · **Base:** a9abd51 · **Trace:** 8/8 criteria named by tests

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-001.1 | met | `tests/test_tasks_acceptance.py::test_create_task_with_due_date`; smoke `tests/test_smoke_001_1_create_task.py::test_create_task_at_the_base_url` | `src/taskboard42_api/tasks.py:77-82`, `tasks.py:54` (uuid4 id) | asserts 201, non-empty string `id`, `title`, `due_date`; smoke test is `smoke` + `writes`, `smoke-<uuid>` title |
| AC-001.2 | met | `tests/test_tasks_acceptance.py::test_create_task_without_due_date` | `src/taskboard42_api/tasks.py:35`, `tasks.py:43` | asserts 201 and `due_date is None` |
| AC-001.3 | met | `tests/test_tasks_acceptance.py::test_invalid_title_rejected` (missing, 123, "", "   ", 201 chars) | `src/taskboard42_api/tasks.py:34` | asserts 422, a `detail` entry with `loc == ["body","title"]`, then `GET /tasks == []` |
| AC-001.4 | met | `tests/test_tasks_acceptance.py::test_invalid_due_date_rejected` (`2027-02-30`, `tomorrow`, `2027-01-15T10:00:00`) | `src/taskboard42_api/tasks.py:18-28`, `tasks.py:35` | asserts 422, `loc == ["body","due_date"]`, list stays `[]` |
| AC-001.5 | met | `tests/test_tasks_acceptance.py::test_list_in_creation_order` | `src/taskboard42_api/tasks.py:46-61`, `tasks.py:85-88` | asserts 200 and the list equals exactly the three created bodies, in order |
| AC-001.6 | met | `tests/test_tasks_acceptance.py::test_list_empty` | `src/taskboard42_api/main.py:27`, `tasks.py:85-88` | asserts 200 and `[]` |
| AC-001.7 | met | `tests/test_tasks_acceptance.py::test_restart_clears_tasks` | `src/taskboard42_api/main.py:27` (fresh `TaskStore` at process start), `tasks.py:50` (memory only) | restart simulated by replacing `app.state.task_store`, as the design's testing notes decide; no persistence exists in code |
| AC-001.8 | met | `tests/test_tasks_acceptance.py::test_no_auth_required` | `src/taskboard42_api/tasks.py:77-88` (no auth dependency) | TestClient sends no credentials; asserts exactly 201 and 200 |

## Non-goals

No persistence, single-task read, update, delete, auth, users, filtering/pagination or extra fields were added. No template-owned layout changes. ✔

## Deviations from the plan

- `tests/test_tasks_acceptance.py` and `tests/test_smoke_001_1_create_task.py` are in no task's `files`: acceptable, they are the acceptance and smoke tests the build writes from the criteria before the tasks.
- `docs/specs/001-.../spec.md` status `approved` -> `building`, plus `design.md`/`plan.md`: acceptable, lifecycle and planning artifacts.
- `tests/test_tasks_acceptance.py:11` repeats the fresh-store autouse fixture already in `tests/conftest.py`: harmless duplication, acceptable.
- Both tasks `t1`, `t2` are `done: true`; `t2` smoke test `tests/test_smoke_tasks_list.py` matches its notes. ✔

## Contract

Matches `design.md`: models, `TaskStore` (lock, uuid4, copy, clear), `get_task_store`, 201/200 status codes, native 422, `task_created` log with `task_id` only (`tasks.py:81`). ✔

## Mutation check (report only)

12 of 12 mutants of the changed code were caught by the acceptance tests (100 %; spec 152, report only).
