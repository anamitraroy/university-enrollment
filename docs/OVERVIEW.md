# Enrollment Insights: solution overview

A single document covering what the application does, how it is built, and how it is tested and operated. It summarizes the detailed documents and links to them:

| Document | Detail on |
|---|---|
| [README.md](../README.md) | Quick start, commands, a five-minute demo, configuration |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Diagrams: system, start-up order, data flow, ER model, SIS publishing, LMS sync, landing-zone ingestion, a question to the assistant, a signed-in request |
| [DECISIONS.md](DECISIONS.md) | Every design decision with its reason and trade-off |
| [RUNBOOK.md](RUNBOOK.md) | Health checks, tracing a request, what to do when each alert fires, common problems |
| [TESTING.md](TESTING.md) | Every test suite file by file, how to run each, what it needs, CI, and what is checked by hand |
| [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md) | How to add or change endpoints, pages, tables, columns, views, rules, forecast models, LLM tools and settings; querying Postgres; alerts, metrics and the dashboard |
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
13. [Scalability strategy](#13-scalability-strategy), including [production-scale data sync](#production-scale-data-sync)
14. [Known limitations](#14-known-limitations)

---

## 1. What the application does

The assignment's flow, end to end: **search → current and historical enrollment → drill-down → trends → forecast → results in a usable application**, plus publishing the results to one external system and receiving data from another. Two optional services extend it: **Azure Blob Storage as a landing zone** for new data, and a **LLM** (by default a local open-weights model served by **Ollama**) for plain-language questions and summaries.

### Features by page

| Page | What a user can do |
|---|---|
| **Sign in** | Database-backed accounts with passwords. Temporary passwords (set by an admin) must be changed at first sign-in. Wrong passwords show one generic message; repeated failures lock the account. |
| **Search** | Find courses and programs by code or name. Typo-tolerant (`data scince` finds *BS Data Science*), every word must match, filter by courses or programs; an empty search browses the catalog. The catalog's size is always shown under the search box ("The catalog has 80 courses and 16 programs"); each tab carries a count of what matches (the whole catalog for an empty search), and the line above the results gives the totals and says when only the closest or first ones are listed. |
| **Course** | Enrollment for every term against capacity (a chart with a continuous term axis, including terms the course didn't run), this term and next term at a glance, the sections table filterable by term, and this course's line from the latest forecast. |
| **Section drill-down** | Seats, fill and drop rates; grade distribution; which programs the students come from; student activity (logins, content views, submissions, quizzes, attendance), including new activity synced from the LMS; this section's data-quality findings (on the section, its enrollments and its activity), each rule with **Download .xlsx** for its records and **Download all (.xlsx)** for every one, *for review* findings marked as such; and the roster. |
| **Roster** | Admins see names, emails and student numbers (each view is recorded in the security log). Analysts see them masked (`T. K.`, `t•••@student.example.edu`, `STU-1•••01`). |
| **Program** | Students by status, and the enrollments its students took per term. **Courses:** the data has no curriculum, so a program's courses are its department's courses, listed first, and (behind *Show the other courses*) every other course its students take; for each, the program's students who took it, their seats, and how many are in it this term. Each course links to its course page, with the program in the breadcrumb. |
| **Trends** | Institution-wide enrollment per term and per department, each compared with the same season a year earlier and with that season's average over the two previous years. **Department drill-down** (`/trends/departments/:id`): the department's totals and chart, then every course's demand per term with both comparisons, fill rate and sections, sortable, linked to the course page; years a course didn't run are left out of its comparisons. |
| **Forecast** | Next-term demand per course and department with an 80% range, a capacity flag (over capacity, under-utilized, on track) and recommended sections. *How the model was chosen* shows the backtest of all five candidate models. **Run new forecast** recomputes it; admins can **Publish to SIS**. *In plain English*: a generated briefing of the run, built from figures computed in SQL. |
| **Integrations** | SIS: every delivery, its status, the SIS reference and a full attempt log; admins can retry a failed delivery. LMS: the sync's health (last fetch, cursor, events stored and rejected, failures in a row), the latest rejected events with reasons, and **Sync now** for admins. Long lists (deliveries, attempts, rejected events) show 20 at first, with **Load more**, **Load all** and **Show fewer**; they keep updating live however far they are expanded. |
| **Ask** | Type a question in plain English ("Which courses are likely to be over capacity next term?"). The answer is written by an LLM from the enrollment database behind the pages: the latest loaded data (the workbook and any uploads since) and the latest forecast run, read through nine read-only lookups (catalog search; course, section and program overviews; a course's sections; institution and department trends per term; the latest forecast; data-quality findings) that use the same queries as the pages. The page lists them under *What it can look up*. The model never sees student names, emails or rosters, and by default it is an open-weights model running on the server with Ollama, so no data leaves it. Each answer lists the data it looked up, each linked to the page that shows it. Recent questions are kept. Until the model is running (`make ai`), the page says so and how to start it. |
| **Operations** | Last data load, with a plain-English summary of it; *Recent loads* with each load's status (Completed, Failed, Running), and a drill-down (▸) into any load: rows read, accepted, rejected, inserted and updated per table, its findings per rule, and every rejected row with its row number in the file, the rule and reason, and its values in the file (with a download of the rejected rows, or of all findings, as .xlsx); data-quality rules with a short explanation of rejected, corrected, flagged and for review, an expander (▸) on each rule for example rows, and **Download .xlsx** with every record the rule found (what the rule saw at load, then the record as stored now; student details masked for analysts, admins' exports audited); SIS backlog and attempt outcomes, LMS sync status, forecast accuracy, sign-in activity. **Data uploads**: admins upload a full workbook, or one data type (enrollments, students, sections, …) as CSV or XLSX, with the expected columns shown for the chosen type; everyone sees each upload's progress (waiting, loading, loaded, already loaded, not a valid workbook, failed), the load batch and forecast it produced, and why it failed. *Recent loads* shows what each version loaded (the full workbook, or only one data type). |
| **Users** (admin) | Create users with temporary passwords, change roles, deactivate, reset passwords (which also unlocks the account), and the security log. |
| **Account** | Change your own password (ends your other sessions). Create, list and revoke **API keys** for scripts, notebooks and BI tools; admins can also see and revoke everyone's. |
| **Navigation** | Links in pages are colored and underlined on hover; links that go one level deeper (a course, section, program or department) end in a chevron (›), and a department badge leads to that department's trends. Drill-down pages show a breadcrumb of the way the user came, each step a link back: *Trends › Computer Science › CS 110 Algorithms › Section CS 110-01*, or *Search › … ›* when coming from a search (with the search kept). Opened directly, a page shows its usual way (*Search › course › section*). |
| **REST API** | Everything above is available to scripts at `/api/v1` with an API key (`Authorization: Bearer …`), documented at `/api/docs`. See [README › Using the API from scripts](../README.md#using-the-api-from-scripts). |

### Roles

| | Analyst | Admin |
|---|---|---|
| Search, course, section, program, trends, forecast, integrations, ops | ✓ | ✓ |
| Run a new forecast | ✓ | ✓ |
| Ask questions; generate forecast and load summaries | ✓ | ✓ |
| Upload a workbook or one data type to the landing zone | | ✓ |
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
        I[Ingest]
    end
    X[/Excel workbook/] --> E
    API -- upload + BlobCreated event --> AZ[(Azure Blob Storage<br/>+ Storage Queue<br/>Azurite locally)]
    AZ -- events · scan --> I
    I <--> PG
    API -- chat completions + tools --> AO[LLM<br/>Ollama locally, or a hosted API]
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
- **One codebase, one image** for every backend process (migrate, ETL, forecast, API, worker, LMS sync, ingest), so they always run the same code version.
- **Cloud services are optional and swappable.** The landing zone runs on Azurite (the official Azure Storage emulator) unless a real storage account is configured; the assistant uses a local model served by Ollama (started with `make ai`), and can point at a hosted API instead (OpenAI-compatible, or Azure OpenAI). Everything else works without either.

Full diagrams (start-up order, data layers, ER model, sequence diagrams for publishing, the LMS sync and a signed-in request): [ARCHITECTURE.md](ARCHITECTURE.md).

---

## 3. Technology stack

| Area | Choice | Why |
|---|---|---|
| Database | **PostgreSQL 16** with `pg_trgm` | One engine for storage, typo-tolerant search, materialized views, JSONB, and `SKIP LOCKED` queues. Transactions span data and the outbox. |
| Migrations | **Alembic**, hand-written SQL (9 migrations, each tested up, down and up) | Versioned, reviewable schema owned by migrations |
| Data processing | **Python 3.12, pandas, openpyxl**; `COPY` via **psycopg 3** | One language for data and services; fast bulk loads |
| API | **FastAPI** with **SQLAlchemy Core** (plain SQL), **Pydantic** models | Typed request and response models and OpenAPI for free; SQL keeps reporting queries readable |
| Forecasting | **pandas / NumPy**, own backtest engine | The data didn't justify heavier libraries; five transparent models and a backtest |
| Frontend | **React 18, TypeScript, Vite, TanStack Query, Recharts, React Router** | Typed client, caching and polling built in |
| Web server | **nginx** (unprivileged image) | Serves the app and proxies the API on the same origin: no CORS, SameSite=Strict cookies, request IDs, CSP, sign-in rate limit |
| External systems | Two **standard-library Python** mock services, SQLite storage each | A real network boundary with injectable failures, no extra dependencies |
| Object storage and events | **Azure Blob Storage** and **Azure Storage Queues** (`azure-storage-blob`, `azure-storage-queue`, `azure-identity`); **Azurite** locally | A durable landing zone with Event Grid-style notifications; the same code on the emulator and in Azure |
| LLM (large language model) | **Ollama** serving an open-weights model (default `qwen2.5:7b`), through the OpenAI-compatible chat-completions API with tool calling, over REST (standard library); the same client talks to any OpenAI-compatible API or to Azure OpenAI | Plain-language answers grounded in the app's data, with no data leaving the server and nothing to pay for; one request format covers local and hosted models, so changing provider is a setting |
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
| `etl` | `load_batch` (one row per load, with its scope, stats, errors and its summary), `dq_issue` (every finding), `ingestions` (every workbook in the landing zone and what happened to it) | Audit trail of loads, data quality and uploads |
| `core` | departments, programs, terms, students, instructors, courses, sections, enrollments, student activity | The trusted entities, with primary keys, foreign keys, unique and check constraints, so the database itself refuses bad data |
| `analytics` | Materialized views (section, course × term, department × term, program × term), forecast runs and results | Metric definitions in one place, pre-computed |
| `integration` | `outbox`, `events` (every attempt, dataset and app), `sync_state` (LMS cursor and health), `inbound_rejects` | Both integrations' state and history |
| `auth` | `users`, `sessions`, `api_keys`, `audit_log` | Accounts, server-side sessions, API keys (hashed), security log |
| `ai` | `interactions`: every question, answer and summary, with the tools used, tokens, latency and status | Traceability and the per-user budget for the assistant |

### Notable design points

- **Metrics defined once, in SQL views.** *Seats taken* = Enrolled + Completed. *Demand* = seats taken + Waitlisted (otherwise demand could never exceed capacity). *Fill rate* = seats taken ÷ capacity. Every screen and the forecast use these.
- **Views refresh inside the load transaction**, so readers never see new rows next to stale aggregates. Each view has a unique index, so it can also be refreshed concurrently.
- **Search:** trigram indexes on course and program names and codes.
- **Two sources in one table, kept apart.** `student_activity` and `integration.events` hold both workbook rows and rows created by the running system, tagged by `source`. LMS activity has its own id range (from 1,000,000,000, enforced by check constraints) and a unique `(source, external_id)`, so reloading the workbook can never overwrite synced rows.
- **Outbox** rows carry a unique idempotency key, a lease (`locked_until`) and attempt counts; every attempt is a row in `integration.events` in the dataset's `Integration_Events` shape.
- **Ingestions** record the data type and are unique on `(blob_name, etag)`, so an event delivered twice, or an event and the scan finding the same file, load it once. A file identical (SHA-256 and data type) to the latest successful load is marked *duplicate*; one identical to an older load is loaded again, which restores that version.
- **Summaries are stored with what they describe** (`forecast_run.summary`, `load_batch.summary`), so a page shows them without calling the model again.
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
  app/ingest/            landing-zone store (Azure SDK, or in memory for tests), events, ingest service
  app/assistant/         LLM client (Ollama, OpenAI-compatible, Azure), read-only tools, question answering, summaries
  app/auth/              password hashing and policy, users and sessions, API keys, bootstrap, recovery CLI
  app/api/               routes, auth endpoints and guards, Pydantic schemas, repository (SQL),
                         middleware (request IDs, access log), error handlers, masking,
                         TypeScript generator
  app/ops.py · metrics.py  operational snapshot shared by the Operations page and /metrics
  migrations/            0001 schema · 0002 views · 0003 outbox · 0004 auth · 0005 LMS sync · 0006 API keys
                         · 0007 landing zone and assistant · 0008 typed uploads · 0009 for-review findings
  tests/unit, tests/integration
web/                     React app: api/ (client, generated types), auth/, components/, pages/, lib/; nginx.conf
mock-sis/  mock-lms/     the two external systems
e2e/                     Playwright smoke test
load/                    k6 load test
ops/                     Prometheus config and alert rules; Grafana provisioning and dashboard
docs/                    architecture, decisions, runbook, testing, this overview, AI-usage records
.github/workflows/ci.yml
```

**Request path in the API:** nginx assigns a request ID (and rate-limits API keys) → middleware binds it to every log line → the guard authenticates the browser session (cookie, plus the CSRF token on writes) or the API key (Bearer token, plus its scope on writes), then checks for a current password and the role → the route calls the repository (plain SQL) → the response model validates the output → errors leave in one shape (`{"error": {"code", "message", "details", "request_id"}}`).

**Frontend:** pages fetch through one typed client (`web/src/api/client.ts`). The types come from the backend's Pydantic models (`make api-types` writes `schema.gen.ts`), and CI fails if they drift. TanStack Query handles caching and live polling (the Integrations page refreshes every few seconds). Status badges always pair color with an icon and text.

---

## 6. Data-processing approach

**Source:** the supplied workbook, 10 sheets, about 16,000 rows.

```
workbook ─► extract (sheet and column checks) ─► validate per table spec ─► derive (season, term order)
         ─► 37 business quality rules ─► one transaction: raw rows · upserts into core · findings · view refresh
```

| Step | What happens |
|---|---|
| **Declarative spec** (`app/etl/spec.py`) | One description per sheet: columns, types, required, allowed values, ranges, primary, unique and foreign keys. It drives extraction, validation and loading, so rules and loader can't drift apart. |
| **Hard validation** | Rows that can't be stored safely are **rejected**: wrong type, missing required value, value not allowed, out of range, duplicate key (every copy rejected, since there is no safe winner), unknown parent. Rejected parents **cascade** to their children. |
| **Business rules (37)** | Rows that are real but odd are **kept and flagged**, or **corrected** only when the right value is unambiguous (2 rules). They check each record against its context: an enrollment against its term (enrolled after the term ended, still *Enrolled* in a Closed term, registered more than 180 days ahead), its student (before the entry year, a Graduated or Withdrawn student enrolled in an open term), the student's other enrollments (two seats in one course, *Repeat* with no earlier attempt, *Regular* after completing the course, two seats at the same time) and grades (grade against score, a W on a completed course); a section against its term, its room and its instructor (over capacity, duplicate code, room or instructor double-booked, an in-person section with an asynchronous pattern); a student against their program and their courses (graduated below the required credits, fewer credits recorded than completed in the data); activity against its term and enrollment (outside the term, before registering, ABSENT with a duration); integration events (result against HTTP status, timestamps). Every finding is stored with the row's id and details, and shown on the Operations page with example rows and an Excel export. Rules flag only what is actually inconsistent: two *seats* in one course in one term are a duplicate, but a waitlisted or dropped attempt next to a seat is not; cancelled sections are left out of capacity, section-code, scheduling and inactive-course checks; activity within 14 days of its term is not "outside" it; double-booking means an identical meeting pattern, so overlaps such as MWF 9:00 against MW 9:00 are not counted; *Repeat* is checked only for students who entered after the data's first year, whose earlier attempts can't be missing from the data. Rejected rows keep their file row number, so the load's drill-down can show them as they were in the file. Six rules are **for review** (severity `info`), not errors: `CROSS_COLLEGE_ENROLLMENT` (the student's program is in a different college from the course's department), `UNDERGRADUATE_IN_GRADUATE_COURSE` and `GRADUATE_IN_UNDERGRADUATE_COURSE` (degree level against course level), `WAITLISTED_WITH_FREE_SEATS` (in an open term), `ACTIVITY_WHILE_WAITLISTED`, and `PART_TIME_OVERLOAD` (a part-time student with more than 12 credits in a term). The Operations page counts them apart from the other flags, lists them last, and exports them like any rule. |
| **Load** | `COPY` into temporary tables, then upsert only rows that changed, in **one transaction under an advisory lock**, with the analytics views refreshed inside it. |
| **Idempotent** | Loading the same file again inserts and updates no rows in `core` (checked in CI); it is recorded as a new batch with its own raw copy and findings, for the audit trail. A failed load leaves the data unchanged and its batch marked failed (tested). Two loads never run at once: the second waits for the first. |
| **Reported, not deleted** | Rows missing from a newer file are counted in the load report, not deleted, since children may reference them. |
| **Dry run** | `make etl-dry` validates a workbook and reports findings without touching the database. |
| **Landing zone** | A workbook or a file of one data type uploaded on the Operations page (or dropped into the container's `incoming/` folder by any other tool) goes through the same pipeline: see [§8](#landing-zone-new-data-through-azure-blob-storage) and below. |

### Loading one data type, and versioning

A full workbook is a snapshot: every table is validated against the file itself. A file of **one data type** is a set of changes to one table, so it is checked against what is already stored:

| Step | What happens |
|---|---|
| **One transaction, under the ETL lock** | The stored tables are read *inside* the load's transaction, after taking the advisory lock, so nothing can change between the check and the write |
| **Parents from the database** | An enrollment's student and section must exist (stored, or earlier in the same file); otherwise the row is rejected (`FK_ORPHAN`) |
| **Unique values against stored rows** | A new student whose email or student number another stored student already has is rejected, rather than failing the whole load on the database constraint; an id that belongs to a row the running system created (an app integration event) is refused |
| **Upsert by id** | Rows are inserted or updated by their id; nothing else is touched or deleted, and the load report doesn't count "missing" rows (the file is not the whole table) |
| **Rules over the data as it will be** | The quality rules run on the stored data combined with the new rows, so the batch's findings describe the whole dataset after the load, as a full load's do (the Operations page and section pages read the latest batch). Rejections of tables this load didn't touch are carried over from the previous batch, marked with the batch they came from. |
| **Corrections propagate** | If a rule corrects stored rows because of the upload (a section moved to another term: its enrollments take that term), those rows are written too, not only reported |
| **Terms renumber safely** | A new term is placed in chronological order and every term's sequence number is recomputed, in a way that can't collide with the unique constraint |
| **Lineage** | The batch records its scope (`workbook` or the data type); its raw rows are kept in `raw.source_row` like any load. *Recent loads* shows what each version loaded. |

**Versioning.** Every load is a numbered batch: the file's hash, its scope, its raw rows, the counts it inserted and updated, and its findings. Loads run one at a time (advisory lock) and, from the landing zone, in the order received. The latest successful batch is the current version; uploading an earlier file again re-applies it (rows it contains return to its values). What isn't kept is row-level history: an updated row holds its new values, and its old ones are only in the earlier batch's raw rows. [§13](#production-scale-data-sync) describes what production would add.

**What the findings changed in the analytics:**
- Letter grades disagree with scores about 78% of the time, so scores are excluded from analytics.
- About 88% of workbook activity is more than 14 days outside its term (course sites open a little early and close after grading, so activity within 14 days isn't flagged); engagement is shown as indicative only and kept out of the forecast.
- Completed enrollments in open terms still count as seats, so open terms compare like-for-like with closed ones.
- Enrollments still *Enrolled* in Closed terms (about 250 a term) count as seats: the student held the seat, only the final status is missing.
- Registration dates are unreliable (from two years before a term to two years after its start), so nothing uses them: the forecast works from term totals, not from when students registered.

---

## 7. Analytical and forecasting approach

**Trends** come from the views: per term, per course × term, per department × term, per program × term. Each term is compared with the **same season** (Spring runs busier than Fall), two ways: with the same term a year earlier, and with that season's **average over the two previous years**, which evens out one unusual year. The two-year comparison needs two earlier years of the season; for a course, a year it didn't run has no demand to compare with and is left out of the average (and out of the year-on-year change). The department drill-down shows the same for every course in the department, and its course figures add up to the department's.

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

**Plain-language layer (a local LLM by default).** The model never computes a figure:
- **Questions** are answered by tool calling. The model can call 9 read-only functions (catalog search, course, course sections, section, program, term trends, department trends, latest forecast, data quality), each a wrapper around the same repository queries the pages use. It sees only what those return: aggregated figures, no student or instructor data. The system prompt tells it to use only tool figures, say when the data doesn't cover a question, and treat tool output as data rather than instructions. At most 6 rounds of tool calls per question; answers are about 150 words.
- **The workflow of one question:**
  1. The Ask page checks `/features`: the LLM is configured and, for Ollama, running with the model downloaded. If not, it says why and how to start it.
  2. The question is posted to `/api/v1/assistant/ask` (signed-in user, or a write-scope API key). The API checks the user's hourly budget (30).
  3. The API sends the LLM the system prompt (rules and metric definitions), the question and the 9 tool definitions.
  4. The LLM either answers, or asks for tools, e.g. `search_catalog("computer science")` to find the department, then `department_trends("Computer Science")`.
  5. The API runs each requested tool, a read-only query returning aggregates, and sends the results back. A bad call (unknown id, missing argument) goes back as an error the model can recover from.
  6. Steps 4 and 5 repeat for at most 6 rounds and 300 s. Then the model writes its answer from the tool results, in about 150 words.
  7. The API stores the question, answer, tools used, tokens, latency and request ID in `ai.interactions`, and returns the answer with the list of tools used.
  8. The page shows the answer and *Data used*, each tool linked to the page with the same figures, so every number can be checked.
- **Summaries** of a forecast run or a data load are written from a fixed set of facts computed in SQL (totals, courses over capacity with their ranges, backtest error against the baseline, rows rejected, findings per rule). The model only puts them into sentences, so every number in a summary can be traced, and the facts are what the tests check.

---

## 8. Integration design

Two external systems, in opposite directions, both separate services with their own storage, tokens and injectable failures; and two Azure services, for incoming files and for language.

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

### Landing zone: new data through Azure Blob Storage

```
upload (Operations page, admin; or any tool that writes a blob)
   ─► incoming/<time>-<id>-<name>.xlsx            a full workbook
      incoming/<type>/<time>-<id>-<name>.csv|.xlsx one data type, e.g. incoming/enrollment/…
   ─► BlobCreated event on a Storage Queue
   ─► ingest service: wait for older files · claim · download · hash · validate and load · forecast · summaries
   ─► blob moved to processed/ or failed/ · ingestion row finished · event deleted
```

| Mechanism | Purpose |
|---|---|
| **Two kinds of upload** | A **full workbook** (.xlsx, all ten sheets): a complete snapshot, as at start-up. Or **one data type** (.csv, or an .xlsx with that sheet): departments, programs, terms, students, instructors, courses, course sections, enrollments, student activity or integration events. The upload page has a picker and shows the sheets or columns each needs; files written by other tools say their type with their folder (`incoming/enrollments/…`). |
| **Forgiving names, precise errors** | Sheet and column names ignore case, spaces, underscores and hyphens (`course sections` = `Course_Sections`); extra sheets and columns are ignored. What's still missing is named with the closest match found (`missing sheets: Enrollments (closest found: 'Enrolments')`). CSVs may be UTF-8 or Windows-1252, comma- or semicolon-separated; dates are parsed value by value. |
| **Blob container `landing`** with `incoming/`, `processed/`, `failed/` | A durable copy of every file received, separate from the database; what happened to it is visible from the folder it ends up in |
| **Event Grid *BlobCreated* events on a Storage Queue** | In Azure, an Event Grid subscription on the storage account delivers them, so files written by any tool (AzCopy, Data Factory, a partner's SFTP) are picked up. Locally there is no Event Grid, so the upload API sends the same message itself (`INGEST_SEND_EVENTS`). The message has Event Grid's schema and Base64 encoding; CloudEvents is accepted too. |
| **Exactly one load per file version** | `etl.ingestions` is unique on `(blob_name, etag)`; a row is claimed (`queued` → `loading`) before work starts, and a claim older than 30 minutes is taken over |
| **Loaded in the order received** | A file waits while an older one is still waiting or loading (the claim checks), so when two uploads change the same rows, the later one always wins, whichever replica or event gets there first. A waiting event is offered again after 15 s. A waiting file whose blob was deleted is failed by the scan, so it can't hold the others back. |
| **Duplicates, without breaking versions** | A file identical to the **latest** load (same hash, same data type) is marked *duplicate*: loading it would change nothing. A file identical to an **older** load is loaded again, because that is how an earlier version is restored. |
| **At-least-once events, handled** | An event is deleted only after its file is finished. If a load fails (database or storage unavailable), the file goes back to waiting and is retried on the next delivery or scan; after 5 attempts it is marked failed with the reason. |
| **Reconciliation scan** every 5 minutes | Finds files in `incoming/` with no ingestion row, still waiting, or left loading by a worker that died, oldest first |
| **The same pipeline as `make etl`** | Validation, quality rules, the transactional load and the advisory lock are shared; see [§6](#loading-one-data-type-and-versioning) for one data type. An unusable file is *invalid* and moved to `failed/`; the database is unchanged. |
| **Afterwards** | A new forecast runs when any row changed (`INGEST_RUN_FORECAST`), and plain-English summaries of the load and the forecast are generated if the assistant is configured |
| **Upload checks** | Admin only; the data type's formats (.xlsx: zip signature; .csv: text); not empty; 25 MB limit (nginx allows uploads up to 30 MB, so the API's own error is what the user sees); a server-generated blob name (time, random id, sanitized original name), never overwriting; audited with the data type |
| **Credentials** | A connection string, or account URLs with `DefaultAzureCredential` (managed identity in Azure, no secret in `.env`) |

### Plain-language assistant: a local LLM (Ollama)

| Mechanism | Purpose |
|---|---|
| **Chat completions with tool calling**, REST, OpenAI-compatible format | The model decides which of the 9 read-only tools to call; the app runs them and sends the results back. `LLM_PROVIDER` picks the server: `ollama` (default: `http://ollama:11434`, model `LLM_MODEL`, temperature 0.2), `openai` (any OpenAI-compatible API, `Authorization: Bearer`), or `azure` (Azure OpenAI, `api-key` header, no sampling parameters). |
| **Ollama in Compose** (opt-in `ai` profile) | `make ai` starts `ollama/ollama` and downloads the model once into a volume (about 5 GB for `qwen2.5:7b`; `qwen2.5:3b` for low-memory machines; `make ai GPU=1` uses an NVIDIA GPU). The context is raised to 16,384 tokens so tool definitions and results fit, and the model stays loaded for 30 minutes. Bound to localhost. |
| **No personal data leaves the app** | Tools return aggregates only (no roster, names, emails, student numbers or instructors), whoever asks; the question itself is the only free text sent |
| **Errors are data** | An unknown tool, a missing argument or an id that doesn't exist goes back to the model as an error message, so it can recover or say so |
| **Bounded** | 6 tool rounds and 300 s per question (`ASSISTANT_TIME_BUDGET_S`; no call waits past it, and nginx allows these routes 330 s instead of its usual 30 s), results trimmed to 12,000 characters, at most 180 s per call (60 s for Azure) with one retry on 429 or 5xx, 30 requests per user per hour. `make ai` loads the model into memory so the first question doesn't wait for it. |
| **Recorded** | `ai.interactions` keeps every question, answer, tool call, token count, latency, status and request ID |
| **Says when it isn't ready** | `/features` checks that Ollama answers and has the model (cached 30 s); until then the pages say why ("Ollama is not running: start it with `make ai`") and the ingest service skips summaries. With `LLM_PROVIDER` empty the API returns `503 assistant_not_configured`. |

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
- **Opt-in profiles:** `monitoring` (Prometheus, Grafana), `ai` (Ollama and its model download, `make ai`), `e2e` (Playwright), `load` (k6), so the core stack stays light.
- **Data lives in named volumes** (database, SIS, LMS, Azurite, the Ollama models, Prometheus, Grafana); `make reset` wipes them and starts fresh.
- **Recovery and routine tasks** have commands: `make etl`, `make forecast`, `make reset-password EMAIL=…`, `make psql`, backups with `pg_dump` (see [RUNBOOK.md](RUNBOOK.md#routine-operations)).

**Production path:** the same images on a container platform (Kubernetes or a managed equivalent), with:
- a managed Postgres with backups and point-in-time recovery
- TLS at the load balancer (`SESSION_COOKIE_SECURE=true`)
- secrets from a secrets manager
- the ETL, forecast and migrations as scheduled or one-off jobs
- several stateless API replicas (sessions are in the database)
- workers, the LMS sync and the ingest service scaled independently
- Azure: an Azure Storage account with an Event Grid subscription (`Microsoft.Storage.BlobCreated`, subject filter `/blobServices/default/containers/landing/blobs/incoming/`) delivering to the `landing-events` queue, `INGEST_SEND_EVENTS=false`, and a managed identity with *Storage Blob Data Contributor* and *Storage Queue Data Message Processor*; for the assistant, Ollama on a GPU host (or a hosted API through `LLM_PROVIDER`)

---

## 10. Monitoring and logging strategy

| Signal | Implementation |
|---|---|
| **Logs** | Structured JSON on stdout from every service. nginx assigns an `X-Request-ID` (or keeps a well-formed one); the API logs it on every line, returns it in error bodies and headers, stores it with publications, and the worker sends it on to the SIS. One ID found in the UI ("Reference: …") or the attempt log can be traced across all services with one `grep`. |
| **Metrics** (`/metrics`) | Request count and latency per route and status; ETL freshness and failures; data-quality findings per rule; SIS outbox backlog, oldest waiting delivery and attempt outcomes; LMS sync freshness, failures in a row, events stored and rejected; landing-zone uploads by outcome and the oldest one waiting; assistant requests and tokens; forecast backtest WAPE; sessions, failed sign-ins, locked accounts. Database-derived numbers come from the same snapshot the Operations page shows. |
| **Health** | `/health` (liveness) and `/ready` (database reachable and data loaded); Compose health checks gate start-up |
| **Alerts** (Prometheus, 21 rules) | Availability (API down, database unreachable, 5xx ratio > 5%, p95 > 1 s); data pipeline (last load failed, stale > 24 h, never succeeded, rows rejected); integration (SIS backlog > 15 min, failed deliveries, elevated retries, LMS sync stale > 10 min, LMS failing 5 times in a row, LMS rejects > 10%); landing zone and assistant (an upload failed, an upload waiting > 15 min, more than 5 failed assistant requests in 24 h); forecast (stale > 7 days, WAPE > 30%); security (failed sign-in spike, accounts locked) |
| **Dashboard** (Grafana, provisioned, 25 panels in five rows) | Headline status, API rate, latency and error ratio by route, firing alerts, SIS outbox and attempt outcomes, data-quality findings, sign-in activity and API keys, LMS sync, landing zone and assistant |
| **For people** | The Operations page and the Integrations page show the same state without Prometheus |

**Choices:** alerts are on outcomes people care about (stale data, stuck deliveries, errors users see), not on causes like CPU. The dashboard (generated by `ops/grafana/make_dashboard.py`) and the rules are code in the repository. CI and `make lint` check them: `promtool` validates the rules, the dashboard JSON must match its generator, and every metric an alert or panel uses must be one the API exports (`ops/check_metrics.py`). Each alert has a first action in [RUNBOOK.md](RUNBOOK.md#when-an-alert-fires). `for:` durations are short so alerts can be shown live; production would lengthen them and add Alertmanager routing.

### How Prometheus and Grafana fit in

The API produces the numbers (`/metrics`), **Prometheus** scrapes them every 15 s, stores them as time series and evaluates the alert rules, and **Grafana** queries Prometheus to draw the dashboard. The Operations page shows the current state; these add history and alerting. They run in the opt-in `monitoring` profile (`make monitoring`), bound to localhost.

| File | Role |
|---|---|
| `backend/app/metrics.py` | The exporter: request counters and latency histograms recorded by the middleware, and a collector that turns the database snapshot (`app/ops.py`, the same one the Operations page uses) into gauges and counters at each scrape |
| `ops/prometheus/prometheus.yml` | What to scrape (`api:8000/metrics`) and where the rules are |
| `ops/prometheus/alerts.yml` | The 21 alert rules |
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

The summary is below; [TESTING.md](TESTING.md) lists every test file and what it covers.

### Levels

| Level | Tool | Count | What it covers | Run with |
|---|---|---:|---|---|
| **Lint and types** | ruff; mypy (strict settings, Pydantic plugin, real library types, blocking); TypeScript strict | — | Style and bug patterns; every function annotated and checked; the frontend compiles; the generated API types match the backend models; the dashboard JSON matches its generator and alerts and panels use only exported metrics | `make lint` |
| **Backend unit** | pytest, no database | 131 | Every validation check and quality rule; the pipeline on the real workbook (known issue counts); forecast models, backtest selection and the no-leakage guarantee; retry classification and backoff; LMS event mapping and every reject reason; password policy; masking; API error shape, request IDs and sign-in requirement; metrics output; the TypeScript generator; the API-key guards (scope, malformed keys, session-only routes); landing-zone events (Event Grid and CloudEvents parsing, filtering, redelivery) and safe blob names; the LLM client against a local stand-in server (Ollama, OpenAI-compatible and Azure request shapes, the model check, retries, errors); the assistant's tool loop and its limits; features and "not configured" responses; reading uploads (CSV and XLSX of one type, forgiving names with suggestions, delimiters and encodings) and one data type validated against stored data (parents, unique values, system-owned ids, rules over the combined data, corrections written, terms renumbered) | `make test` |
| **Backend database** | pytest against the running Postgres | 83 | Idempotent reload and full rollback; every API area (search and its totals, history, drill-down, a program's courses adding up to its enrollments, trends, forecast, ops); outbox and worker with a scripted SIS (retry then success, exhaustion, no retry on 409); LMS sync with a scripted LMS (paging, repeats, rejects, backoff and recovery, nothing kept from a failed page); auth (generic errors, cookie flags, CSRF, lockout, forced password change, logout, roles, masking and audit, user lifecycle); API keys (shown once, read vs write scope, owner's role and masking, no key or user management, a bad key never falls back to the cookie, revocation by owner and admin, deactivation and reset revoke, audit); landing zone with an in-memory store and the real workbook (a duplicate recognized, an event delivered twice loads once, an invalid file moved to `failed/`, the scan, retry then give up (from events and from the scan alone), loading in the order received, re-uploading an earlier version, a vanished file not blocking others, a CSV typed by its folder, a real enrollments CSV through the real loader (only that table changes, then restored), the upload API's checks and data types); the data-quality Excel export (every finding with its record, a section's findings matching its page, masking for analysts, audit for admins, formulas kept as text); a load's drill-down (counts per table, rejected rows with their file row and values, the rejected-rows export); the department drill-down adding up to the department's totals; integration logs paging without gaps or overlaps; the assistant with a scripted model (answers from tools, no student data sent, tool errors returned to the model, the round limit, summaries built from computed facts, not-configured and rate-limit responses) | `make test-db` |
| **Frontend unit and component** | Vitest, Testing Library, jsdom | 75 | Formatting helpers; the API client (URLs, CSRF on writes only, error shape and request ID, readable messages for a proxy's 502/503/504, session-expiry handling, 204); badges and stat tiles; the auth provider, including a regression test for the sign-out bug the e2e test found; the sign-in page; the API keys panel (key shown once, revoke, admin view); upload checks per data type and statuses; the search page (the catalog's size, a count on each tab, the totals line, and still listing results from an API that sends no totals); same-season comparisons (last year, two-year average, courses not offered); drill-down breadcrumbs (the way the user came, links back, the fallback when opened directly); paged lists (one row more than shown, "load all" in pages the API allows); the expected-columns help; how the assistant's tool calls are labeled and linked | `make web-test` |
| **End to end** | Playwright (Chromium) against the full stack | 7 | Sign-in required and wrong password refused; fuzzy search, course page, section drill-down with unmasked roster; the search page's catalog size and tab counts, a program's courses and the drill-down from one to its course page; trends and ops; run a forecast, publish it, wait for SIS delivery and its attempt log; analyst masking, no publish button, no user admin; sign-out ends the session | `make e2e` |
| **Load** | k6, through nginx | — | The read path a user takes, at 20 virtual users for 1 minute by default; thresholds on error rate (< 1%) and per-endpoint p95 (500 ms for reads, 800 ms for search); a per-endpoint latency table at the end | `make load` |

Counts are test cases, including the typed-upload tests added after the last full run. No test calls Azure: the storage tests use an in-memory store with the same interface, and the assistant tests a scripted model or a local stand-in server.

### How the levels fit together

- **Unit tests** cover logic exhaustively and fast, without Docker services.
- **Database tests** cover SQL, constraints and transactions against a real Postgres. They share the database with the running stack, so they create their own users and rows, clean up afterwards, and check shapes rather than which row happens to be newest. The LMS test pauses the real sync service and restores its state.
- **The browser test** proves the pieces work together through nginx, with real sessions and the real worker and SIS. It uses dedicated accounts whose password is regenerated every run.
- **Azure code paths** are exercised against Azurite whenever the stack runs (uploads, events, the scan), and against a real account and deployment once configured.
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
| **Personal data** | Masked for analysts; full roster views and data-quality exports with student details by admins are audited; Excel exports write text that starts with `=` as text, never as a formula |
| **Audit log** | Sign-ins and failures, lockouts, password and user changes, roster views (including through API keys), API keys created and revoked, manual LMS syncs: who, when, IP, request ID |
| **Browser** | Content-Security-Policy (scripts only from the app's origin, no framing), nosniff, frame denial, referrer policy |
| **Secrets** | Only in `.env` (git-ignored); external-system tokens compared in constant time; the database password is URL-encoded into the connection string |
| **Data sent to the LLM** | Only the question and aggregated figures from read-only tools; never names, emails, student numbers, rosters or instructors. With the default local model (Ollama) nothing leaves the server at all; a hosted provider receives only those aggregates. |
| **Prompt injection** | The model can only call read-only functions with typed arguments; it has no SQL, no writes and no personal data, so a manipulated answer can at worst be wrong text. Tool output is marked as data in the system prompt. Every answer is stored with the tools behind it for review. |
| **Uploads** | Admin only, audited; extension, zip signature and size checked before storing; blob names generated by the server; the file is parsed by the same validating pipeline as any load |
| **Injection and input** | Parameterized SQL throughout; `%` and `_` escaped in search patterns; request IDs validated before logging; request bodies size-limited at the mock systems; LMS input validated and quarantined |
| **Infrastructure** | Non-root containers; monitoring and Azurite bound to localhost; `/metrics` not exposed publicly; in Azure, managed identity instead of storage keys |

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
| **Incoming files** | Several ingest replicas can share the queue (each event is invisible to others while one works on it; the claim guarantees one load per file and the order received); Event Grid scales delivery; large files go straight to blob storage from the client with a SAS URL instead of through the API. Beyond that, see the next section. |
| **Assistant** | Stateless calls. A local model is bound by the server's CPU or GPU: run Ollama on a GPU machine (`make ai GPU=1`, or a separate host via `LLM_BASE_URL`), several Ollama replicas behind a load balancer, or vLLM for higher throughput; or switch `LLM_PROVIDER` to a hosted API. Summaries are already stored per run and load. |
| **Forecasting** | Scheduled jobs with a model registry; with richer history, hierarchical or time-series candidates added to the same backtest-selection framework; forecast runs as queued jobs instead of synchronous requests |

---

### Production-scale data sync

The landing zone and the per-type uploads suit this dataset and periodic files from a planning office. A university-wide feed (millions of enrollments, years of activity, changes every minute) needs a different shape. What would be needed, first for the initial load and then for ongoing changes:

**First-time (historical) load**

| Need | How |
|---|---|
| **Bulk extract, not the API** | Export each table from the source system (SIS database, vendor bulk export, Canvas Data 2-style snapshots) as **Parquet** files partitioned by term or month, with a **manifest** (files, row counts, checksums). Land them in ADLS Gen2 / Blob Storage with AzCopy or Azure Data Factory. A load starts only when the manifest is complete, so half-written drops are never read. |
| **Set-based validation in the database** | `COPY` (or a bulk loader) into **staging tables**, then validate in SQL: types by the staging schema, foreign keys as anti-joins, duplicates with `GROUP BY … HAVING`, rules as queries. Rejected rows go to a quarantine table with the rule. The pandas pipeline here reads whole tables into memory, which is right for 16,000 rows and wrong for 50 million. |
| **Parents first, in parallel within a level** | Departments → programs, terms, courses, instructors → students, sections → enrollments → activity; partitions of one table in parallel. Build secondary indexes and refresh analytics after the bulk insert, not row by row. |
| **Resumable and idempotent** | One batch row per manifest and per partition, so a failed partition is re-run alone; upsert on keys, as now. |
| **Reconcile, then hand over to incremental** | Compare row counts and checksums with the manifest. Record the source's **change position at export time** (a CDC log sequence number, or a `changed_since` timestamp) so the incremental sync starts exactly there, with no gap and no overlap. |

**Ongoing incoming data** (in order of preference)

| Option | When | How it fits |
|---|---|---|
| **Change data capture from the source database** | The institution can grant read access to the SIS database or its replica | Debezium (or Azure Data Factory / Fabric mirroring, AWS DMS) streams each row change, with its log position, to Event Hubs or Kafka. A consumer applies them in batches. Ordered per key, includes deletes, minutes of latency, no load on the source's API. |
| **Vendor change feeds** | SaaS SIS or LMS (Ellucian Ethos, Workday, Canvas) | Cursor or `changed_since` APIs, polled like the LMS sync here (cursor stored with the page, idempotent on external id, backoff); webhooks for low latency, with the pull kept as reconciliation |
| **Scheduled incremental files** | Partners that can only send files | This landing zone, with per-type files as now, but Parquet or CSV per partition plus a manifest, `changed_since` extracts instead of full snapshots, and a schema contract agreed with the sender |
| **A bulk ingestion API** | Other internal systems pushing data | `POST /imports` returns a job id and a short-lived **SAS URL**; the client uploads straight to storage (no file through the API), then posts the manifest; the job is processed like a landing-zone file and polled for status. Row-level `POST` endpoints only for small volumes, accepting batches, with idempotency keys. |

**What changes in the loader for any of these**

| Need | How |
|---|---|
| **Versioning by the source, not by arrival** | Every change carries the source's version (log position, `updated_at` or a sequence). The upsert applies a change only if it is newer than the stored one (`WHERE excluded.source_version > target.source_version`), so out-of-order or replayed messages can't regress a row. Arrival order (what this app uses) is then no longer needed, and partitions can load in parallel. |
| **History where it matters** | System-versioned history tables (valid-from / valid-to, SCD type 2) for enrollments and sections, so "what was the waitlist on census day?" is answerable; every row keeps the batch or change id that last wrote it. |
| **Deletes** | Tombstones from CDC, or a periodic full-snapshot reconciliation (anti-join) that soft-deletes rows the source no longer has. This app never deletes: rows missing from a newer file are only reported. |
| **Throughput** | Partition the large tables by term; batch changes (10,000–100,000 rows) into staging, then one `INSERT … ON CONFLICT` or `MERGE` per batch; one consumer per key range so per-key order holds; incremental refresh of summaries instead of whole materialized views; heavy analytics in a warehouse or lakehouse (Fabric, Synapse, Databricks) with dbt, keeping Postgres for the application. |
| **Data contracts** | Versioned schemas (JSON Schema or Avro in a schema registry); additive changes only without a new version; validation at the edge, so a renamed column fails the sender's check, not tonight's load. |
| **Operations** | Freshness and lag per table (CDC position vs now), daily row-count reconciliation against the source, data-quality trends, replay from the immutable landing zone (lifecycle rules move old files to the cool or archive tier), private endpoints and managed identities. |

---

## 14. Known limitations

- **Synthetic data:** the forecast conclusions apply to this dataset; with six terms of history the forecast is a planning aid.
- **LMS sync is pull-only and one-way:** rosters aren't pushed to the LMS, and events the LMS later corrects aren't updated here.
- **No Alertmanager:** alerts are visible in Prometheus and Grafana but not sent anywhere; Prometheus keeps 15 days.
- **Generated types cover shapes, not values;** endpoint paths in the frontend client are still written by hand.
- **Load-test thresholds are regression guards, not capacity figures;** results depend on the machine.
- **One data type at a time is validated in memory** against the whole stored dataset: fine at this size, not at millions of rows (see [Production-scale data sync](#production-scale-data-sync)). Uploads change and add rows; they never delete.
- **Landing zone, locally:** there is no Event Grid emulator, so the upload API sends the event itself; a file copied into `incoming/` by another tool is picked up by the scan, within 5 minutes.
- **Generated text:** answers and summaries come from an LLM. They are grounded in tool results and computed facts, and the data they used is listed, but wording can still be imperfect; the pages label them as generated.
- **A local model is slower and less capable than a large hosted one:** on a CPU an answer takes from tens of seconds to a few minutes (seconds on a GPU), and a 7B model occasionally picks the wrong tool or misses one (the answer lists the tools it used, so this is visible). A GPU, a larger model (`LLM_MODEL`) or a hosted provider improves both. Requests are bounded per user (30 an hour); token use is exported in `/metrics` and shown on the Grafana dashboard.
- **The test suite never calls a real model:** the client is tested against a local stand-in that speaks the same API, and the assistant against a scripted model; real answers were checked by hand with `make ai`.
- **A program's courses are derived:** the data has no curriculum table, so a program page lists its department's courses and the others its students take, not a required course list.
- **Data-quality rules are deliberately conservative:** double-booking needs an identical meeting pattern (overlapping slots aren't compared), and registration more than 180 days ahead is the line for an implausible date; findings depend on these thresholds.
- **Test accounts** (`e2e-admin`, `e2e-analyst`, `load-analyst`) stay in the database with rotated, unstored passwords; deactivate them on shared deployments.

More detail: [DECISIONS.md §9](DECISIONS.md#9-known-limitations).
