---
spec_id: 001-create-and-list-in-memory-tasks
title: Create and list in-memory tasks
status: done
priority: P1
shape: service-python
---

# 001 — Create and list in-memory tasks

## Problem

The Task API exposes only health, readiness, ping and metrics today: a client cannot record a single task. Users of the task board need a place to write down what they have to do and, where it matters, by when. Keeping tasks in memory gives clients a working create-and-list contract now, before any persistence is chosen.

## Stories

As a task board user, I want to create a task with a title and, optionally, a due date, so that I can record what I have to do.

As a task board user, I want to list all tasks I created, so that I can see what is outstanding.

## Acceptance criteria

- **AC-001.1** Given the service is running, when a client sends `POST /tasks` with `{"title": "Buy milk", "due_date": "2027-01-15"}`, then the response is 201 with a JSON body holding a server-generated string `id`, `"title": "Buy milk"` and `"due_date": "2027-01-15"`. (smoke)
- **AC-001.2** Given the service is running, when a client sends `POST /tasks` with only `{"title": "Call Bob"}`, then the response is 201 and the body holds `"due_date": null`.
- **AC-001.3** Given the service is running, when a client sends `POST /tasks` with the title missing, not a string, empty or only whitespace, or longer than 200 characters, then the response is 422 naming the `title` field, and a following `GET /tasks` does not contain a new task.
- **AC-001.4** Given the service is running, when a client sends `POST /tasks` with a `due_date` that is not a calendar date in `YYYY-MM-DD` form (for example `"2027-02-30"`, `"tomorrow"` or `"2027-01-15T10:00:00"`), then the response is 422 naming the `due_date` field, and no task is created.
- **AC-001.5** Given tasks "A", "B" and "C" were created in that order, when a client sends `GET /tasks`, then the response is 200 with a JSON array of exactly those three tasks, in creation order, each with the `id`, `title` and `due_date` returned when it was created.
- **AC-001.6** Given no task was created since the service started, when a client sends `GET /tasks`, then the response is 200 with an empty JSON array `[]`.
- ~~**AC-001.7**~~ superseded by AC-002.1 on 2026-12-13: Given tasks were created, when the service restarts, then `GET /tasks` returns `[]`.
- **AC-001.8** Given a client that sends no credentials or authorization header, when it sends `POST /tasks` with a valid body or `GET /tasks`, then the response is 201 or 200 respectively, never 401 or 403.

## Non-goals

- Persistence across restarts, or sharing tasks between several running instances.
- Reading a single task, updating, completing or deleting tasks.
- Authentication and authorization: the task endpoints are open, like `/health` and `/ping`.
- Users, ownership, or per-user task lists.
- Filtering, sorting options, or pagination of the list.
- Fields beyond title and due date (description, priority, status, tags).

## Assumptions

- **A1** The endpoints are `POST /tasks` and `GET /tasks`, with JSON fields `id`, `title`, `due_date` (other option: a versioned prefix such as `/v1/tasks`; affects AC-001.1–AC-001.7).
- **A2** A title is 1 to 200 characters after trimming surrounding whitespace, and is stored trimmed (other option: no upper limit; affects AC-001.1, AC-001.3).
- **A3** A due date is a calendar date `YYYY-MM-DD` without time or time zone; dates in the past are accepted (other option: a full timestamp, or reject past dates; affects AC-001.1, AC-001.4).
- **A4** Ids are server-generated opaque strings (UUIDs); a client-supplied `id` is ignored (other option: sequential integers; affects AC-001.1, AC-001.5).
- **A5** Invalid input answers 422 in the framework's standard validation error shape naming the field (other option: 400 with a custom error body; affects AC-001.3, AC-001.4).
- **A6** The list returns all tasks in creation order, unpaginated, and there is no cap on the number of tasks held (other option: a cap such as 1000 tasks with 507/409 beyond it; affects AC-001.5).
- **A7** Duplicate titles are allowed; each `POST` creates a new task (other option: reject duplicates with 409; affects AC-001.1).
- **A8** Unknown extra fields in the request body are ignored (other option: reject with 422; affects AC-001.1, AC-001.2).

## Notes for the architect

- Tasks live in the memory of one process: with more than one replica, each replica holds its own list, so a list may miss tasks created on another one. Run a single replica while storage is in memory.
- The smoke check for AC-001.1 creates data and therefore runs only in dev (writes marker). A deployed instance is rarely freshly started, so AC-001.6 is not a smoke criterion; a read-only smoke check that `GET /tasks` answers 200 with a JSON array keeps staging and prod covered.

## Open questions

- ~~Should `POST /tasks` and `GET /tasks` be reachable without authentication, like the existing health and ping endpoints? (suggested: yes, no authentication for this in-memory version; affects AC-001.1–AC-001.6)~~ Answered 2026-12-13: no authentication; folded into AC-001.8 and the non-goals.

<!-- Priority levels (spec 196) for the product-manager's PRIORITY line: P0 an outage, data loss, a security problem, or something that blocks all other work; P1 a normal bug or feature; the fallback when nothing signals urgency; P2 cosmetic, a convenience, or something with an easy workaround. A reason is "P<n>: <phrase>", one of: P0: outage, data loss, security problem, blocks all other work; P1: normal bug or feature; P2: cosmetic, convenience, easy workaround. -->

## Changelog

- 2026-12-13 created
- 2026-12-13 priority P1 proposed: P1: normal bug or feature
- 2026-12-13 open question on authentication answered (no auth): added AC-001.8 and the authentication non-goal
- 2026-12-13 approved
- 2026-12-13 building
- 2026-12-13 done
- 2026-12-13 AC-001.7 superseded by AC-002.1
