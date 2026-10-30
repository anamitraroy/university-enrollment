# Enrollment Insights: solution overview

A single document covering what the application does, how it is built, and how it is tested and operated. It summarizes the detailed documents and links to them:

| Document | Detail on |
|---|---|
| [README.md](../README.md) | Quick start, commands, a five-minute demo, configuration |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Diagrams: system, start-up order, data flow, ER model, SIS publishing, LMS sync, a signed-in request |
| [DECISIONS.md](DECISIONS.md) | Every design decision with its reason and trade-off |
| [RUNBOOK.md](RUNBOOK.md) | Health checks, tracing a request, what to do when each alert fires, common problems |
| [AI_USAGE.md](../AI_USAGE.md) and [ai/](ai/) | How AI assistance was used, the prompts, and what changed after review |

Contents:
1. [What the application does](#1-what-the-application-does)
2. [Architecture](#2-architecture)
3. [Technology stack](#3-technology-stack)
4. [Database design](#4-database-design)
5. [Application structure](#5-application-structure)
6. [Data-processing approach](#6-data-processing-approach)
7. [Analytical and forecasting approach](#7-analytical-and-forecasting-approach)
8. [Integration design](#8-integration-design)
9. [Deployment approach](#9-deployment-approach)
10. [Monitoring and logging strategy](#10-monitoring-and-logging-strategy)
11. [Testing approach](#11-testing-approach)
12. [Security considerations](#12-security-considerations)
13. [Scalability strategy](#13-scalability-strategy)
14. [Known limitations](#14-known-limitations)

---

## 1. What the application does

The assignment's flow, end to end: **search → current and historical enrollment → drill-down → trends → forecast → results in a usable application**, plus publishing the results to one external system and receiving data from another.

### Features by page

| Page | What a user can do |
|---|---|
| **Sign in** | Database-backed accounts with passwords. Temporary passwords (set by an admin) must be changed at first sign-in. Wrong passwords show one generic message; repeated failures lock the account. |
| **Search** | Find courses and programs by code or name. Typo-tolerant (`data scince` finds *BS Data Science*), every word must match, filter by courses or programs; an empty search browses the catalog. |
| **Course** | Enrollment for every term against capacity (a chart with a continuous term axis, including terms the course didn't run), this term and next term at a glance, the sections table filterable by term, and this course's line from the latest forecast. |
| **Section drill-down** | Seats, fill and drop rates; grade distribution; which programs the students come from; student activity (logins, content views, submissions, quizzes, attendance), including new activity synced from the LMS; this section's data-quality findings; and the roster. |
| **Roster** | Admins see names, emails and student numbers (each view is recorded in the security log). Analysts see them masked (`T. K.`, `t•••@student.example.edu`, `STU-1•••01`). |
| **Program** | Students by status, and the enrollments its students took per term. |
| **Trends** | Institution-wide enrollment per term and per department, each compared with the same season a year earlier. |
| **Forecast** | Next-term demand per course and department with an 80% range, a capacity flag (over capacity, under-utilized, on track) and recommended sections. *How the model was chosen* shows the backtest of all five candidate models. **Run new forecast** recomputes it; admins can **Publish to SIS**. |
| **Integrations** | SIS: every delivery, its status, the SIS reference and a full attempt log; admins can retry a failed delivery. LMS: the sync's health (last fetch, cursor, events stored and rejected, failures in a row), the latest rejected events with reasons, and **Sync now** for admins. |
| **Ops** | Last data load, data-quality rules with example rows for each, SIS backlog and attempt outcomes, LMS sync status, forecast accuracy, sign-in activity. |
| **Users** (admin) | Create users with temporary passwords, change roles, deactivate, reset passwords (which also unlocks the account), and the security log. |
| **Account** | Change your own password (ends your other sessions). Create, list and revoke **API keys** for scripts, notebooks and BI tools; admins can also see and revoke everyone's. |
| **REST API** | Everything above is available to scripts at `/api/v1` with an API key (`Authorization: Bearer …`), documented at `/api/docs`. See [README › Using the API from scripts](../README.md#using-the-api-from-scripts). |

### Roles

| | Analyst | Admin |
|---|---|---|
| Search, course, section, program, trends, forecast, integrations, ops | ✓ | ✓ |
| Run a new forecast | ✓ | ✓ |
| Student details on the roster | masked | full (audited) |
| Publish to the SIS, retry deliveries, Sync now (LMS) | | ✓ |
| Manage users, read the security log | | ✓ |
| Create own API keys (with that role's permissions) | ✓ | ✓ |
| See and revoke other users' API keys | | ✓ |

The API checks roles on every request; the UI only hides what a role can't use.

---

## 2. Architecture

```mermaid
flowchart LR
    B[Browser<br/>React app] -- session cookie --> N[nginx<br/>static files · /api proxy<br/>request ID · CSP · login rate limit]
    N -- /api --> API[API<br/>FastAPI]
    subgraph Backend["One backend image, several commands"]
        API
        M[migrate]
        E[ETL]
        F[Forecast]
        W[Worker<br/>SIS delivery]
        LS[LMS sync]
    end
    X[/Excel workbook/] --> E
    API <--> PG[(PostgreSQL 16)]
    M --> PG
    E --> PG
    F <--> PG
    W <--> PG
    LS <--> PG
    W -- POST + Idempotency-Key --> S[Mock SIS]
    LS -- GET ?after=cursor --> L[Mock LMS]
    P[Prometheus] -. scrape /metrics .-> API
    G[Grafana] -.-> P
```

**Principles:**
- **PostgreSQL is the contract between components.** The ETL writes, the API reads, the worker and the LMS sync coordinate through tables (outbox, sync state). Nothing calls another component directly except the API serving the browser and the background services calling the external systems.
- **User requests never wait on an external system.** Publishing writes an outbox row and returns; a worker delivers it. LMS data arrives in the background.
- **Reproducible from one command.** `make up` builds and starts everything in a health-gated order: database → migrations and first admin → ETL → first forecast → API → worker, mock SIS, mock LMS and its sync → web.
- **One codebase, one image** for every backend process (migrate, ETL, forecast, API, worker, LMS sync), so they always run the same code version.

Full diagrams (start-up order, data layers, ER model, sequence diagrams for publishing, the LMS sync and a signed-in request): [ARCHITECTURE.md](ARCHITECTURE.md).

---

## 3. Technology stack

| Area | Choice | Why |
|---|---|---|
| Database | **PostgreSQL 16** with `pg_trgm` | One engine for storage, typo-tolerant search, materialized views, JSONB, and `SKIP LOCKED` queues. Transactions span data and the outbox. |
| Migrations | **Alembic**, hand-written SQL (6 migrations, each tested up, down and up) | Versioned, reviewable schema owned by migrations |
| Data processing | **Python 3.12, pandas, openpyxl**; `COPY` via **psycopg 3** | One language for data and services; fast bulk loads |
| API | **FastAPI** with **SQLAlchemy Core** (plain SQL), **Pydantic** models | Typed request and response models and OpenAPI for free; SQL keeps reporting queries readable |
| Forecasting | **pandas / NumPy**, own backtest engine | The data didn't justify heavier libraries; five transparent models and a backtest |
| Frontend | **React 18, TypeScript, Vite, TanStack Query, Recharts, React Router** | Typed client, caching and polling built in |
| Web server | **nginx** (unprivileged image) | Serves the app and proxies the API on the same origin: no CORS, SameSite=Strict cookies, request IDs, CSP, sign-in rate limit |
| External systems | Two **standard-library Python** mock services, SQLite storage each | A real network boundary with injectable failures, no extra dependencies |
| Logging | **structlog** (JSON) | Structured lines with the request ID on every one |
| Metrics and alerts | **prometheus-client**, **Prometheus**, **Grafana** | Standard; dashboard and rules kept as code |
| Containers | **Docker Compose** and a **Makefile** | The whole system from one command |
| Quality tools | **ruff, mypy** (strict, blocking), **pytest, Vitest + Testing Library, Playwright, k6** | One tool per level; all run in Docker locally and in CI |
| CI | **GitHub Actions** | Lint, types, all test levels, image builds, config checks |

---

## 4. Database design

### Schemas (layers)

| Schema | Holds | Role |
|---|---|---|
| `raw` | Every source row of every load, as JSONB, per batch | Lineage: the original of anything corrected is always kept |
| `etl` | `load_batch` (one row per load, with stats and errors), `dq_issue` (every finding) | Audit trail of loads and data quality |
| `core` | departments, programs, terms, students, instructors, courses, sections, enrollments, student activity | The trusted entities, with primary keys, foreign keys, unique and check constraints, so the database itself refuses bad data |
| `analytics` | Materialized views (section, course × term, department × term, program × term), forecast runs and results | Metric definitions in one place, pre-computed |
| `integration` | `outbox`, `events` (every attempt, dataset and app), `sync_state` (LMS cursor and health), `inbound_rejects` | Both integrations' state and history |
| `auth` | `users`, `sessions`, `api_keys`, `audit_log` | Accounts, server-side sessions, API keys (hashed), security log |

### Notable design points

- **Metrics defined once, in SQL views.** *Seats taken* = Enrolled + Completed. *Demand* = seats taken + Waitlisted (otherwise demand could never exceed capacity). *Fill rate* = seats taken ÷ capacity. Every screen and the forecast use these.
- **Views refresh inside the load transaction**, so readers never see new rows next to stale aggregates. Each view has a unique index, so it can also be refreshed concurrently.
- **Search:** trigram indexes on course and program names and codes.
- **Two sources in one table, kept apart.** `student_activity` and `integration.events` hold both workbook rows and rows created by the running system, tagged by `source`. LMS activity has its own id range (from 1,000,000,000, enforced by check constraints) and a unique `(source, external_id)`, so reloading the workbook can never overwrite synced rows.
- **Outbox** rows carry a unique idempotency key, a lease (`locked_until`) and attempt counts; every attempt is a row in `integration.events` in the dataset's `Integration_Events` shape.
- **Sessions and API keys** store only the SHA-256 of the token; API keys keep a public prefix for identification, a scope and a mandatory expiry. Audit rows record who, when, IP and request ID.

The full ER diagram is in [ARCHITECTURE.md](ARCHITECTURE.md#data-model).

---

## 5. Application structure

```
backend/                 one Python package, one image, several commands
  app/core/              settings (.env), JSON logging, error types
  app/etl/               spec → extract → validate → transform → quality rules → load; CLI
  app/forecast/          candidate models, backtest engine, persistence, CLI
  app/integration/       retry policy; SIS client, outbox and worker; LMS client and sync
  app/auth/              password hashing and policy, users and sessions, API keys, bootstrap, recovery CLI
  app/api/               routes, auth endpoints and guards, Pydantic schemas, repository (SQL),
                         middleware (request IDs, access log), error handlers, masking,
                         TypeScript generator
  app/ops.py · metrics.py  operational snapshot shared by the Ops page and /metrics
  migrations/            0001 schema · 0002 views · 0003 outbox · 0004 auth · 0005 LMS sync · 0006 API keys
  tests/unit, tests/integration
web/                     React app: api/ (client, generated types), auth/, components/, pages/, lib/; nginx.conf
mock-sis/  mock-lms/     the two external systems
e2e/                     Playwright smoke test
load/                    k6 load test
ops/                     Prometheus config and alert rules; Grafana provisioning and dashboard
docs/                    architecture, decisions, runbook, this overview, AI-usage records
.github/workflows/ci.yml
```

**Request path in the API:** nginx assigns a request ID (and rate-limits API keys) → middleware binds it to every log line → the guard authenticates the browser session (cookie, plus the CSRF token on writes) or the API key (Bearer token, plus its scope on writes), then checks for a current password and the role → the route calls the repository (plain SQL) → the response model validates the output → errors leave in one shape (`{"error": {"code", "message", "details", "request_id"}}`).

**Frontend:** pages fetch through one typed client (`web/src/api/client.ts`). The types come from the backend's Pydantic models (`make api-types` writes `schema.gen.ts`), and CI fails if they drift. TanStack Query handles caching and live polling (the Integrations page refreshes every few seconds). Status badges always pair color with an icon and text.

---

## 6. Data-processing approach

**Source:** the supplied workbook, 10 sheets, about 16,000 rows.

```
workbook ─► extract (sheet and column checks) ─► validate per table spec ─► derive (season, term order)
         ─► 17 business quality rules ─► one transaction: raw rows · upserts into core · findings · view refresh
```

| Step | What happens |
|---|---|
| **Declarative spec** (`app/etl/spec.py`) | One description per sheet: columns, types, required, allowed values, ranges, primary, unique and foreign keys. It drives extraction, validation and loading, so rules and loader can't drift apart. |
| **Hard validation** | Rows that can't be stored safely are **rejected**: wrong type, missing required value, value not allowed, out of range, duplicate key (every copy rejected, since there is no safe winner), unknown parent. Rejected parents **cascade** to their children. |
| **Business rules (17)** | Rows that are real but odd are **kept and flagged**, or **corrected** only when the right value is unambiguous (2 rules). Examples: section over capacity, enrolled after term end, grade doesn't match the score, completed enrollment in an open term, inactive course scheduled, activity outside its term. Every finding is stored with the row's id and details, and shown on the Ops page with example rows. |
| **Load** | `COPY` into temporary tables, then upsert only rows that changed, in **one transaction under an advisory lock**, with the analytics views refreshed inside it. |
| **Idempotent** | Loading the same file again inserts and updates no rows in `core` (checked in CI); it is recorded as a new batch with its own raw copy and findings, for the audit trail. A failed load leaves the data unchanged and its batch marked failed (tested). Two loads never run at once: the second waits for the first. |
| **Reported, not deleted** | Rows missing from a newer file are counted in the load report, not deleted, since children may reference them. |
| **Dry run** | `make etl-dry` validates a workbook and reports findings without touching the database. |

**What the findings changed in the analytics:**
- Letter grades disagree with scores about 78% of the time, so scores are excluded from analytics.
- About 90% of workbook activity falls outside its term, so engagement is shown as indicative only and kept out of the forecast.
- Completed enrollments in open terms still count as seats, so open terms compare like-for-like with closed ones.

---

## 7. Analytical and forecasting approach

**Trends** come from the views: per term, per course × term, per department × term, per program × term, each compared with the same season a year earlier.

**Forecast: measure the data first, then let a backtest choose the model.**

| What was measured | Result | Consequence |
|---|---|---|
| Demand vs sections offered | correlation 0.90 | Sections scheduled are the main driver |
| A section's demand vs its capacity | 0.04 | Capacity doesn't drive demand |
| A course's demand per section vs its previous offering | −0.11 | No course-level persistence |
| Demand per section | about 19 ± 4, no real season, level or department effect | A pooled rate is plausible |
| Course history | No course ran in all 6 terms; 16 ran only once | Course-specific models have little to learn from |

**Five candidates**, simplest first: pooled rate per section; pooled rate by season; course rate shrunk toward the pooled rate (empirical Bayes, shrinkage estimated from the data); course mean; naive last same-season offering (the baseline).

**Rolling-origin backtest:** for each closed term with earlier history, every candidate is fitted on the terms before it and scored on that term. Lowest WAPE (weighted absolute percentage error) wins; ties go to the simpler model.

| Model | Backtest WAPE |
|---|---:|
| **Pooled rate (selected)** | **16.6%** |
| Course mean | 36.4% |
| Naive baseline | 37.6% |

- **80% intervals** come from the selected model's own backtest errors, scaled by √sections. They covered 79.8% of backtest actuals.
- **Recommendations:** sections needed to seat the upper bound; *over capacity* when the upper bound exceeds scheduled seats; *under-utilized* below half.
- **No leakage:** target-term registrations are never a model input (enforced by a unit test); they are shown alongside as "registered so far". Forecasting the nearly complete Fall 2026 gives 626 against 628 registered.
- **Stated limits:** with six terms of history this is a planning aid. The selection framework is the durable part: with real data where courses differ, the course-specific candidates would win the backtest automatically.

Each run is stored with its parameters and full backtest, so any past forecast can be explained.

---

## 8. Integration design

Two external systems, in opposite directions, both separate services with their own storage, tokens and injectable failures.

### Outbound: publishing forecasts to the SIS

| Mechanism | Purpose |
|---|---|
| **Transactional outbox** | Publishing writes a row in the request's transaction and returns 202. Nothing is lost if the SIS or the worker is down, and the user never waits. |
| **Deterministic idempotency key** per forecast run, unique in the outbox, required by the SIS | Publishing twice is one delivery. A retry after a timeout gets the stored result back instead of a duplicate. The SIS returns 409 if a key is reused with a different payload. |
| **Claims with `FOR UPDATE SKIP LOCKED` and a lease** | Several workers never take the same row; a crashed worker's rows are reclaimed when the lease expires |
| **Retry policy** | Retry 408, 429, 5xx and timeouts with exponential backoff and jitter, honoring Retry-After; fail fast on other 4xx; 6 attempts, then *failed* with a manual Retry for admins |
| **Attempt log** | One `integration.events` row per attempt, in the dataset's `Integration_Events` shape, next to the dataset's own history |

The SIS end is played by the mock SIS: see [The mock external systems](#the-mock-external-systems) below.

### Inbound: pulling student activity from the LMS

| Mechanism | Purpose |
|---|---|
| **Cursor-based pull** (`GET /activity?after=…&limit=200`) | The consumer sets the pace; a backlog is paged through in bounded runs (up to 20 pages per run, then again at once) |
| **Page and cursor in one transaction** | A crash can't skip or double-count a page: effectively exactly-once over an at-least-once feed |
| **Idempotent insert on `(source, external_id)`** | Events the LMS repeats are recognized and counted as duplicates |
| **Identifier mapping and quarantine** | LMS student numbers and SIS section ids are mapped to ours; anything that doesn't map or validate goes to `inbound_rejects` with the reason, without blocking the rest of the page |
| **Same retry policy as the SIS worker** | 429/5xx/timeouts back off (Retry-After honored) on the same cursor; other 4xx wait the maximum backoff |
| **Advisory lock** | The background service and an admin's Sync now never overlap |
| **Own service** (`lms-sync`) | A slow LMS can't delay SIS deliveries |

The LMS end is played by the mock LMS, described next.

### The mock external systems

**What they stand for.**
- **SIS (student information system):** a university's system of record for students, courses, sections and registration; Banner, PeopleSoft Campus Solutions and Workday Student are common examples. Planning outputs such as section capacity flow back into it, which is what this app's forecasts are for.
- **LMS (learning management system):** where teaching happens online, for example Canvas, Moodle or Blackboard. It records student activity: logins, content views, submissions, quizzes, attendance. That is the same kind of data as the workbook's `Student_Activity` sheet.

**Why mocks.** The assignment asks for at least one external interaction, "implemented or simulated", and no real SIS or LMS is available to a take-home project. Each mock is built to be a realistic partner rather than a stub:
- **A real network boundary:** each is a separate service in its own container, with its own storage (SQLite in its own volume) and its own bearer token. The app reaches it only over HTTP, exactly as it would a vendor's API.
- **The awkward parts on demand:** failures, rate limits, slow answers, repeated and bad data, all switchable at runtime. Retries, idempotency and quarantine can be demonstrated live instead of only described.
- **No extra dependencies:** standard-library Python only (`http.server`, `sqlite3`, and for the LMS a minimal `.xlsx` reader), so each is one small, readable file: `mock-sis/sis.py`, `mock-lms/lms.py`.
- **Replaceable:** the app's side is a small HTTP client (`app/integration/sis_client.py`, `lms_client.py`) plus a mapping step. Moving to a real system means changing `SIS_BASE_URL` / `LMS_BASE_URL` and the tokens in `.env`, and adapting the payload mapping to the vendor's API. The outbox, the sync loop, the retry policy and the bookkeeping stay as they are.

**The mock SIS** (`mock-sis/`, port 9000): it *receives* capacity plans.

| | |
|---|---|
| API | `POST /api/v1/capacity-plans` with `Authorization: Bearer <SIS_API_TOKEN>` and an `Idempotency-Key` header (8 to 128 characters). The body is the plan: the forecast run, the target term and model, and per course the sections and seats scheduled, the forecast demand with its low and high bounds, the recommended sections and the risk flag. The reply is `201` with a `sis_reference` (e.g. `SIS-CP-3F9A0B12C4`), the number of courses accepted and a timestamp. `GET /api/v1/capacity-plans/{reference}` reads a stored plan back; `/health` answers without a token. |
| Idempotency | Same key with the same body: the stored answer is replayed (`200`, header `Idempotent-Replayed: true`), so nothing is stored twice. Same key with a different body: `409`, a client bug the worker does not retry. |
| Injected failures | At `SIS_FAILURE_RATE` (default 5%), a random 429, 500, 502, 503 or 504; 429 and 503 carry `Retry-After: 2`. |
| Slow successes | At `SIS_TIMEOUT_RATE` (default 0), the plan is stored but the answer arrives after 8 s, past the worker's 5 s timeout. The worker retries with the same key and gets the stored result back: the case only idempotency can make safe. |
| Runtime control | `POST /admin/failure-mode` changes the rates without a restart: `make sis-failures RATE=0.8`, `make sis-timeouts`, `make sis-healthy`. |
| Logs | One JSON line per response with the status, the `X-Request-ID` and the `Idempotency-Key`, so a delivery can be traced from the browser click to the SIS. |

**The mock LMS** (`mock-lms/`, port 9100): it *provides* new student activity.

| | |
|---|---|
| Roster | At start-up it reads its own copy of the roster from the workbook (mounted read-only): the 205 enrollments with status *Enrolled* in sections of the Active term. Real LMSs receive rosters from the SIS in a similar way. |
| New activity | Every `LMS_EVENT_INTERVAL_S` (default 10 s) it records 1 to 5 events for random students on that roster: type (login, content view, submission, quiz, attendance), outcome, duration, timestamp. Events persist in its volume, so the feed survives restarts. |
| API | `GET /api/v1/activity?after=<cursor>&limit=<1-500>` with `Authorization: Bearer <LMS_API_TOKEN>` returns `{"events": […], "next_cursor": "c468", "has_more": true}`. Events identify people and sections by SIS identifiers (`sis_user_id` = student number, `sis_section_id`), so the app has to map them to its own ids. |
| Injected problems | 5xx at `LMS_FAILURE_RATE` (default 5%); `429` with `Retry-After: 5` at `LMS_RATE_LIMIT_RATE` (3%); at-least-once delivery: 10% of pages repeat the last event of the previous page; 2% bad events (unknown student, unknown section, unknown activity type). |
| Runtime control | `POST /admin/failure-mode` (rates, pausing generation) and `POST /admin/burst {"count": n}` (a backlog of up to 50,000 events): `make lms-failures RATE=0.8`, `make lms-healthy`, `make lms-burst COUNT=2000`. `/health` reports the roster size. |

**How the app uses them.**

| | Mock SIS | Mock LMS |
|---|---|---|
| Direction | The app pushes forecasts out | The app pulls activity in |
| Who talks to it | The `worker` service, through the outbox | The `lms-sync` service, every 30 s, or an admin's **Sync now** |
| What the user sees | **Publish to SIS** on the Forecast page; deliveries, SIS references and the attempt log on Integrations | New events in each section's *Student activity*; the *LMS activity sync* panel on Integrations (health, rejects with reasons) |
| What's recorded | One `integration.events` row per attempt; outbox status and the SIS reference | Activity rows (source `lms`); rejected events with reasons; the cursor and sync health; one `integration.events` row per page that returned data or failed |
| Monitoring | Outbox backlog, failed deliveries and retry alerts | Sync freshness, failures in a row and reject-rate alerts; Grafana *LMS activity sync* row |
| In tests | Database tests use a scripted SIS (no network); the e2e test publishes to the real mock SIS (with failures switched off in CI) | Database tests use a scripted LMS and pause the real sync; the running stack syncs from the real mock LMS throughout |

---

## 9. Deployment approach

**Local and review deployment: Docker Compose.**
- `cp .env.example .env`, set passwords and tokens, then `make up`. Requires only Docker (Compose v2.20+) and `make`; on Windows, WSL2.
- Start-up is ordered and health-gated: each one-shot step (migrate, ETL, forecast) must succeed before the next starts, and long-running services wait for health checks.
- **Configuration** comes only from `.env` (git-ignored, documented in `.env.example`); nothing secret is committed.
- **Containers run as non-root**; Prometheus and Grafana bind to 127.0.0.1 only; `/metrics` is not exposed through nginx.
- **Opt-in profiles:** `monitoring` (Prometheus, Grafana), `e2e` (Playwright), `load` (k6), so the core stack stays light.
- **Data lives in named volumes** (database, SIS, LMS, Prometheus, Grafana); `make reset` wipes them and starts fresh.
- **Recovery and routine tasks** have commands: `make etl`, `make forecast`, `make reset-password EMAIL=…`, `make psql`, backups with `pg_dump` (see [RUNBOOK.md](RUNBOOK.md#routine-operations)).

**Production path:** the same images on a container platform (Kubernetes or a managed equivalent), with:
- a managed Postgres with backups and point-in-time recovery
- TLS at the load balancer (`SESSION_COOKIE_SECURE=true`)
- secrets from a secrets manager
- the ETL, forecast and migrations as scheduled or one-off jobs
- several stateless API replicas (sessions are in the database)
- workers and the LMS sync scaled independently

---

## 10. Monitoring and logging strategy

| Signal | Implementation |
|---|---|
| **Logs** | Structured JSON on stdout from every service. nginx assigns an `X-Request-ID` (or keeps a well-formed one); the API logs it on every line, returns it in error bodies and headers, stores it with publications, and the worker sends it on to the SIS. One ID found in the UI ("Reference: …") or the attempt log can be traced across all services with one `grep`. |
| **Metrics** (`/metrics`) | Request count and latency per route and status; ETL freshness and failures; data-quality findings per rule; SIS outbox backlog, oldest waiting delivery and attempt outcomes; LMS sync freshness, failures in a row, events stored and rejected; forecast backtest WAPE; sessions, failed sign-ins, locked accounts. Database-derived numbers come from the same snapshot the Ops page shows. |
| **Health** | `/health` (liveness) and `/ready` (database reachable and data loaded); Compose health checks gate start-up |
| **Alerts** (Prometheus, 18 rules) | Availability (API down, database unreachable, 5xx ratio > 5%, p95 > 1 s); data pipeline (last load failed, stale > 24 h, never succeeded, rows rejected); integration (SIS backlog > 15 min, failed deliveries, elevated retries, LMS sync stale > 10 min, LMS failing 5 times in a row, LMS rejects > 10%); forecast (stale > 7 days, WAPE > 30%); security (failed sign-in spike, accounts locked) |
| **Dashboard** (Grafana, provisioned, 24 panels) | Headline status, API rate, latency and error ratio by route, firing alerts, SIS outbox and attempt outcomes, data-quality findings, sign-in activity and API keys, LMS sync |
| **For people** | The Ops page and the Integrations page show the same state without Prometheus |

**Choices:** alerts are on outcomes people care about (stale data, stuck deliveries, errors users see), not on causes like CPU. The dashboard (generated by `ops/grafana/make_dashboard.py`) and the rules are code in the repository. CI and `make lint` check them: `promtool` validates the rules, the dashboard JSON must match its generator, and every metric an alert or panel uses must be one the API exports (`ops/check_metrics.py`). Each alert has a first action in [RUNBOOK.md](RUNBOOK.md#when-an-alert-fires). `for:` durations are short so alerts can be shown live; production would lengthen them and add Alertmanager routing.

### How Prometheus and Grafana fit in

The API produces the numbers (`/metrics`), **Prometheus** scrapes them every 15 s, stores them as time series and evaluates the alert rules, and **Grafana** queries Prometheus to draw the dashboard. The Ops page shows the current state; these add history and alerting. They run in the opt-in `monitoring` profile (`make monitoring`), bound to localhost.

| File | Role |
|---|---|
| `backend/app/metrics.py` | The exporter: request counters and latency histograms recorded by the middleware, and a collector that turns the database snapshot (`app/ops.py`, the same one the Ops page uses) into gauges and counters at each scrape |
| `ops/prometheus/prometheus.yml` | What to scrape (`api:8000/metrics`) and where the rules are |
| `ops/prometheus/alerts.yml` | The 18 alert rules |
| `ops/grafana/provisioning/` | Grafana's data source and dashboard folder, set up at start-up |
| `ops/grafana/make_dashboard.py` → `ops/grafana/dashboards/enrollment.json` | The dashboard: the script is the source, the JSON is what Grafana loads (read-only) |
| `ops/check_metrics.py` | Fails if an alert or panel uses a metric the API doesn't export |

**Adding to it:**
- **A metric:** in `backend/app/metrics.py`, either a `Counter`/`Histogram` updated where the event happens, or a query in `ops.snapshot()` emitted by the collector. Keep labels low-cardinality (routes and statuses, never ids). Extend `tests/unit/test_metrics.py`.
- **An alert:** a rule in `alerts.yml` (expression, `for:`, severity, summary) and a first action in the RUNBOOK; `make monitoring-reload` applies it.
- **A panel:** add it in `make_dashboard.py` with the `stat()` / `series()` helpers, then `make dashboard`. To prototype, *Save as* in Grafana gives an editable copy.
- **Another service:** a scrape job in `prometheus.yml` and its exporter in the `monitoring` profile (for example `postgres_exporter`, an nginx exporter, cAdvisor).
- **Notifications:** Alertmanager as another service, routing alerts to email, Slack or Teams.

`make lint` and CI catch the usual mistakes: a rule that doesn't parse, a dashboard JSON edited by hand, a renamed metric that would leave an alert silent or a panel empty.

---

## 11. Testing approach

### Levels

| Level | Tool | Count | What it covers | Run with |
|---|---|---:|---|---|
| **Lint and types** | ruff; mypy (strict settings, Pydantic plugin, real library types, blocking); TypeScript strict | — | Style and bug patterns; every function annotated and checked; the frontend compiles; the generated API types match the backend models; the dashboard JSON matches its generator and alerts and panels use only exported metrics | `make lint` |
| **Backend unit** | pytest, no database | 77 | Every validation check and quality rule; the pipeline on the real workbook (known issue counts); forecast models, backtest selection and the no-leakage guarantee; retry classification and backoff; LMS event mapping and every reject reason; password policy; masking; API error shape, request IDs and sign-in requirement; metrics output; the TypeScript generator; the API-key guards (scope, malformed keys, session-only routes) | `make test` |
| **Backend database** | pytest against the running Postgres | 45 | Idempotent reload and full rollback; every API area (search, history, drill-down, trends, forecast, ops); outbox and worker with a scripted SIS (retry then success, exhaustion, no retry on 409); LMS sync with a scripted LMS (paging, repeats, rejects, backoff and recovery, nothing kept from a failed page); auth (generic errors, cookie flags, CSRF, lockout, forced password change, logout, roles, masking and audit, user lifecycle); API keys (shown once, read vs write scope, owner's role and masking, no key or user management, a bad key never falls back to the cookie, revocation by owner and admin, deactivation and reset revoke, audit) | `make test-db` |
| **Frontend unit and component** | Vitest, Testing Library, jsdom | 47 | Formatting helpers; the API client (URLs, CSRF on writes only, error shape and request ID, session-expiry handling, 204); badges and stat tiles; the auth provider, including a regression test for the sign-out bug the e2e test found; the sign-in page; the API keys panel (key shown once, revoke, admin view) | `make web-test` |
| **End to end** | Playwright (Chromium) against the full stack | 6 | Sign-in required and wrong password refused; fuzzy search, course page, section drill-down with unmasked roster; trends and ops; run a forecast, publish it, wait for SIS delivery and its attempt log; analyst masking, no publish button, no user admin; sign-out ends the session | `make e2e` |
| **Load** | k6, through nginx | — | The read path a user takes, at 20 virtual users for 1 minute by default; thresholds on error rate (< 1%) and per-endpoint p95 (500 ms for reads, 800 ms for search); a per-endpoint latency table at the end | `make load` |

Counts are test cases, including the API-key tests added after the last full run.

### How the levels fit together

- **Unit tests** cover logic exhaustively and fast, without Docker services.
- **Database tests** cover SQL, constraints and transactions against a real Postgres. They share the database with the running stack, so they create their own users and rows, clean up afterwards, and check shapes rather than which row happens to be newest. The LMS test pauses the real sync service and restores its state.
- **The browser test** proves the pieces work together through nginx, with real sessions and the real worker and SIS. It uses dedicated accounts whose password is regenerated every run.
- **The load test** guards against performance regressions on the read path. It signs in once, because nginx limits sign-ins per client, and is read-only.

### Running everything

```bash
make up                 # start the stack
make lint               # ruff, mypy, API-types drift check
make test               # backend unit tests
make test-db            # backend database tests
make web-test           # frontend tests (Docker, no local Node)
make e2e                # browser smoke test; report in e2e/results/report
make load               # load test; summary in load/results
```

Every tool runs in Docker, so no local Python, Node or browsers are needed. `make test`, `make test-db` and `make lint` rebuild the backend image first, so they always test the code on disk.

### Continuous integration (GitHub Actions)

| Job | Steps |
|---|---|
| **backend** | ruff; mypy (blocking); API-types drift check; unit tests; migrations; load the workbook; forecast; load again (must be a no-op); database tests, against a Postgres service |
| **frontend** | `npm test`; type check and build |
| **images** | Build every image; `nginx -t` checks the web server config; `promtool` checks the Prometheus config and alert rules; the dashboard JSON matches its generator; every metric used by alerts and panels is exported |
| **e2e** | Start the full stack; Playwright smoke test; a 20-second load test with looser limits for shared runners; on failure, service logs plus the Playwright report, traces, videos and the k6 summary as an artifact |

### Not yet covered
- component tests for the chart and table pages (the browser test covers them on the main path)
- cross-browser runs (the smoke test uses Chromium only)
- load tests of the write paths (forecast runs, publishing) and soak tests

---

## 12. Security considerations

| Area | Implementation |
|---|---|
| **Authentication** | Users in Postgres; passwords hashed with scrypt (per-password salt, versioned so parameters can be raised and passwords rehash at next sign-in). The first admin comes from `.env` only when no users exist. |
| **Sessions** | Server-side: a 256-bit random token in an HttpOnly, SameSite=Strict cookie (Secure under HTTPS); only its SHA-256 is stored. Idle (30 min) and absolute (8 h) expiry. Logout, deactivation, password change and reset revoke sessions immediately (a JWT was rejected because it can't be revoked before it expires). |
| **CSRF** | A per-session token required in a header on every POST and PATCH, on top of SameSite=Strict |
| **API keys** | Random 256-bit secrets shown once, stored as SHA-256; scoped (read = GET only, write), always expiring (≤ 365 days), revocable; revoked automatically when the owner is deactivated or reset by an admin. A key carries its owner's role, so masking and admin rules apply unchanged. Keys can't manage keys, users or the audit log. Rate-limited per key at nginx; usage (time, IP) recorded. |
| **Brute force** | Lockout after 5 failures for 15 minutes; nginx limits sign-in to 10 a minute per IP; one generic error; a dummy hash is checked for unknown emails so timing doesn't reveal which accounts exist |
| **Password policy** | At least 12 characters, a short list of the most common passwords and the email name blocked, no composition rules (NIST SP 800-63B); admin-set passwords are temporary |
| **Authorization** | Enforced in the API on every request; admin-only actions listed in §1; an admin can't remove their own admin role, and the last admin can't be removed |
| **Personal data** | Masked for analysts; full roster views by admins are audited |
| **Audit log** | Sign-ins and failures, lockouts, password and user changes, roster views (including through API keys), API keys created and revoked, manual LMS syncs: who, when, IP, request ID |
| **Browser** | Content-Security-Policy (scripts only from the app's origin, no framing), nosniff, frame denial, referrer policy |
| **Secrets** | Only in `.env` (git-ignored); external-system tokens compared in constant time; the database password is URL-encoded into the connection string |
| **Injection and input** | Parameterized SQL throughout; `%` and `_` escaped in search patterns; request IDs validated before logging; request bodies size-limited at the mock systems; LMS input validated and quarantined |
| **Infrastructure** | Non-root containers; monitoring bound to localhost; `/metrics` not exposed publicly |

**Production next steps:** TLS everywhere, SSO through the institution's identity provider (OIDC) with local accounts for break-glass access, MFA for admins, a secrets manager, breached-password checks.

---

## 13. Scalability strategy

The current design comfortably handles the supplied data (about 16,000 rows) and a department's worth of users. The load test gives a repeatable way to measure it on any machine.

| If this grows | Change |
|---|---|
| **Data volume** (×100 to ×10,000: millions of enrollments, many years) | Partition enrollments, activity, integration events and raw rows by term or month; archive `raw` after N batches; incremental loads (changed-since extracts or CDC) instead of full workbooks, which the upsert-on-key loader already supports; refresh views concurrently or replace them with incrementally maintained summaries; move the ETL to Spark or dbt on a warehouse when one node's memory is the limit (the spec-driven validation maps onto either) |
| **Users** (×100) | Several stateless API replicas behind a load balancer (sessions are in the database); read replicas for reporting queries; PgBouncer; cache trend and forecast responses (they change only per load or run); static frontend on a CDN |
| **SIS volume** | More workers (`SKIP LOCKED` already lets them share the outbox); at very high volume, an outbox relay to Kafka or SQS; a per-target circuit breaker |
| **LMS volume** | Shard the feed (by course or term) with one cursor per shard; or switch to the LMS's webhooks with this pull kept as the reconciliation path; partition activity by month |
| **Forecasting** | Scheduled jobs with a model registry; with richer history, hierarchical or time-series candidates added to the same backtest-selection framework; forecast runs as queued jobs instead of synchronous requests |

---

## 14. Known limitations

- **Synthetic data:** the forecast conclusions apply to this dataset; with six terms of history the forecast is a planning aid.
- **LMS sync is pull-only and one-way:** rosters aren't pushed to the LMS, and events the LMS later corrects aren't updated here.
- **No Alertmanager:** alerts are visible in Prometheus and Grafana but not sent anywhere; Prometheus keeps 15 days.
- **Generated types cover shapes, not values;** endpoint paths in the frontend client are still written by hand.
- **Load-test thresholds are regression guards, not capacity figures;** results depend on the machine.
- **Test accounts** (`e2e-admin`, `e2e-analyst`, `load-analyst`) stay in the database with rotated, unstored passwords; deactivate them on shared deployments.

More detail: [DECISIONS.md §9](DECISIONS.md#9-known-limitations).
