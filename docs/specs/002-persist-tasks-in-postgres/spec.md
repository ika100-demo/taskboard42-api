---
spec_id: 002-persist-tasks-in-postgres
title: Persist tasks in Postgres
status: done
priority: P1
shape: service-python
parent: ika100-demo/taskboard42-gitops:001-persistent-tasks-in-postgres-with-web
---

# 002 — Persist tasks in Postgres

## Problem

The Task API keeps tasks in the memory of one process: every restart, redeploy or crash of the API empties the list, and a second replica would hold a different list. The web site of the system has no features yet, so the only way to create or read a task is to call the API by hand. People who want to use the task board therefore cannot rely on it to remember anything, and cannot use it from a browser. Now that the API's create-and-list contract exists, tasks need durable storage and a page people can use.

## System context

Slice of the system plan `001-persistent-tasks-in-postgres-with-web` in `ika100-demo/taskboard42-gitops` for `taskboard42-api` (service-python). The system criteria and the contract below are binding: every criterion of this spec implements one of them and names it: `(system AC-<NNN>.<n>)`.

### System criteria

- **AC-001.1** Given tasks "A" and "B" were created through `POST /tasks`, when the API is restarted or redeployed (all of its instances replaced), then `GET /tasks` still returns both tasks with the same `id`, `title` and `due_date` they were created with, in creation order.
- **AC-001.2** Given the API runs with two instances, when a task is created through one instance, then a `GET /tasks` answered by either instance contains that task.
- **AC-001.6** Given the database is unreachable, when a client sends `POST /tasks` or `GET /tasks`, then the API answers 503 with a JSON body holding `"detail": "storage unavailable"` and its readiness endpoint reports not ready; when the database is reachable again, both endpoints work again without restarting the API, and no task stored before the outage is lost.
- **AC-001.8** Given the API's existing task contract, when clients call `POST /tasks` and `GET /tasks`, then requests, response fields (`id`, `title`, `due_date`), status codes (201, 200, 422 naming the field) and the absence of any authentication stay as they are today. (guard)

### Contract

Provider: `taskboard42-api`. Consumer: `taskboard42-web`, which calls the API only from its server at the base URL `API_URL` (`http://taskboard42-api` in the cluster). No authentication on either endpoint; no credentials or `Authorization` header are sent or required.

`POST /tasks`, body `application/json`:

| Field | Type | Rule |
|---|---|---|
| `title` | string, required | trimmed, then 1 to 200 characters; stored trimmed |
| `due_date` | string or null, optional | calendar date `YYYY-MM-DD` (no time, no zone); past dates accepted; absent = `null` |
| any other field (including `id`) | | ignored |

- `201` → `{"id": "<uuid4 string>", "title": "<trimmed title>", "due_date": "YYYY-MM-DD" | null}`; the task is stored durably before the answer.
- `422` → FastAPI's native validation body, nothing stored (see `### Errors`).
- `503` → `{"detail": "storage unavailable"}` when the database cannot be reached; nothing stored.

`GET /tasks`:

- `200` → JSON array of `{"id", "title", "due_date"}` objects, every stored task, in creation order (oldest first), unpaginated; `[]` when none.
- `503` → `{"detail": "storage unavailable"}` when the database cannot be reached.

Probes: `GET /health` answers 200 while the process runs, independent of the database; `GET /ready` answers 200 when the database answers a check query and 503 when it does not.

Data: one table of tasks in the database `postgres` (`id` text/uuid primary key, `title` text, `due_date` date nullable, a creation sequence or timestamp that defines the list order). The schema is created by the API at startup and is the API's private detail; no other component reads it.

### Rules

```yaml
rules:
  - id: title-required
    endpoint: POST /tasks
    field: title
    kind: required
    value: true
    code: missing
    provider: taskboard42-api
    consumers: [taskboard42-web]
  - id: title-min
    endpoint: POST /tasks
    field: title
    kind: min_length
    value: 1
    code: string_too_short
    provider: taskboard42-api
    consumers: [taskboard42-web]
  - id: title-max
    endpoint: POST /tasks
    field: title
    kind: max_length
    value: 200
    code: string_too_long
    provider: taskboard42-api
    consumers: [taskboard42-web]
```

The title lengths count after trimming surrounding whitespace, so a whitespace-only title fails `title-min`. `due_date` must be a real calendar date in exactly `YYYY-MM-DD` form (`"2027-02-30"`, `"tomorrow"`, `"2027-01-15T10:00:00"` and numbers answer 422 naming `due_date`); the web form produces it with a date picker, so it never sends another form, and sends `null` when the field is empty.

### Errors

`service-python` provider:

```yaml
errors:
  status: 422
  body: {list: detail, field: loc, rule: type, message: msg}
  unlisted: {message: "Tasks are unavailable right now. Please try again later."}
  shown: {taskboard42-web: fixed}
```

A 422 names the field in `loc` (`["body", "title"]` or `["body", "due_date"]`); the web site maps it by the last part of `loc` and shows its own English message next to that field (`shown: fixed`), keeping the entered values. A 503 `{"detail": "storage unavailable"}`, any status the contract does not list, a body that is not the listed JSON, a refused connection and a timeout are all treated alike by the web site: it shows "Tasks are unavailable right now. Please try again later." in place of the list (on `GET`) or next to the form (on `POST`), keeps the entered values, logs the status, and never renders a blank page or the raw response.

### Timeouts

- `taskboard42-web` → `GET /tasks` and `POST /tasks`: 5 seconds per request (connect plus answer), no retry; on timeout or refused connection the web site shows the unavailable message as in `### Errors`. A `POST` that timed out is not repeated automatically, so a slow API cannot create the task twice; the person may submit again.
- `taskboard42-api` → database: connect timeout 3 seconds, statement timeout 3 seconds; connections are taken from a pool that drops broken connections and reconnects on the next request, so the API recovers without a restart once the database is back. When the database is down or slow, `POST /tasks` and `GET /tasks` answer 503 `storage unavailable` within 5 seconds, so the web site's timeout is never the first to fire for a database outage.
- `GET /ready` checks the database with a 2 second timeout and answers 503 while it fails; Kubernetes then stops routing to that instance, and the web site's call finds no ready endpoint and gets a refused connection or timeout, which it treats the same way.

### Contract rules

Copy: `contract/001-persistent-tasks-in-postgres-with-web.json`, from plan `001-persistent-tasks-in-postgres-with-web` at `ika100-demo/taskboard42-gitops@b96ba40`. The repo's contract check reads it.

| Rule | Endpoint | Field | Kind | Value | Status | Code | Role |
|---|---|---|---|---|---|---|---|
| title-max | POST /tasks | title | max_length | 200 | 422 | string_too_long | provider |
| title-min | POST /tasks | title | min_length | 1 | 422 | string_too_short | provider |
| title-required | POST /tasks | title | required | True | 422 | missing | provider |

Errors: status 422; body `detail[]` of objects with `loc`, `type`, `msg`; the message shown: the provider's message at the field; responses the contract does not list: show "Tasks are unavailable right now. Please try again later.".

### Provided by the system

The gitops part of this plan wires these for this repo; rely on them, do not ask for them again:

- resource `postgres`: env `DATABASE_URL`, `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`
- replicas `2` in `dev`

### Notes for this repo

Database settings come from DATABASE_URL and PG* (injected by `uses: postgres`); no other configuration.
The in-memory TaskStore is replaced, not kept as a fallback. Tasks in memory at the switch are dropped (spec A2).

## Stories

<!-- As a <persona>, I want <goal>, so that <benefit>. -->

## Acceptance criteria

- **AC-002.1** Given tasks "A" and "B" were created through `POST /tasks` against the database named by `DATABASE_URL`, when the service process is stopped and a new one is started against the same database, then `GET /tasks` answers 200 with both tasks with the same `id`, `title` and `due_date` they were created with, in creation order (system AC-001.1) (replaces AC-001.7)
- **AC-002.2** Given an empty database without the service's tables, when the service starts, then it creates its schema by itself and `GET /tasks` answers 200 with `[]` and `POST /tasks` with a valid body answers 201, without any manual setup step (system AC-001.1)
- **AC-002.3** Given two service instances use the same database, when a task is created through `POST /tasks` on one instance, then `GET /tasks` on the other instance contains it, and tasks created alternately through both instances are listed in the order they were created (system AC-001.2)
- **AC-002.4** Given the database is unreachable, when a client sends `POST /tasks` with a valid body or `GET /tasks`, then the response is 503 with the JSON body `{"detail": "storage unavailable"}` within 5 seconds, no task is created, `GET /ready` answers 503 and `GET /health` still answers 200 (system AC-001.6)
- **AC-002.5** Given the database became unreachable after tasks were stored, when it is reachable again, then without restarting the service `GET /ready` answers 200, `POST /tasks` answers 201 and `GET /tasks` returns every task stored before the outage (system AC-001.6)
- **AC-002.6** Given the persistent store, when clients call `POST /tasks` and `GET /tasks` without credentials, then request bodies, the response fields `id`, `title`, `due_date`, the statuses 201, 200 and 422 naming `title` or `due_date`, the title rule (1 to 200 characters after trimming, stored trimmed) and the strict `YYYY-MM-DD` due date rule are the same as before, never 401 or 403 (system AC-001.8)

## Non-goals

## Assumptions

<!-- Spec 149: decisions taken by default, approved with the spec. One bullet each: - **A1** <the decision> (other option: <…>; affects AC-…). A revised one is struck through (~~…~~), never deleted. -->

## Open questions

<!-- Only what may not be decided by default (spec 149): security or access, money, destroying or migrating data, or a request too ambiguous to build. Approval is refused while any is open. Strike answered ones (~~…~~) and fold the answer into the criteria. -->

<!-- Priority levels (spec 196) for the product-manager's PRIORITY line: P0 an outage, data loss, a security problem, or something that blocks all other work; P1 a normal bug or feature; the fallback when nothing signals urgency; P2 cosmetic, a convenience, or something with an easy workaround. A reason is "P<n>: <phrase>", one of: P0: outage, data loss, security problem, blocks all other work; P1: normal bug or feature; P2: cosmetic, convenience, easy workaround. -->

## Changelog

- 2026-12-13 created from the system plan, with its criteria (spec 147)
- 2026-12-13 approved
- 2026-12-13 building
- 2026-12-13 done
