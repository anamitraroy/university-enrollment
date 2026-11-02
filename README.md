# Enrollment Insights

An end-to-end application over a synthetic university dataset. A university user can:

1. **search** courses and programs (tolerates typos), with the catalog's size and match counts
2. **view** current and historical enrollment, and the courses each program's students take
3. **drill into** individual sections
4. **spot trends** by term, department and course, each compared with the same term a year earlier and with its two-year average
5. **forecast** next-term course demand, with a backtest that shows how accurate it is
6. **publish** the forecast to an external student information system (SIS), with reliable retries
7. **see new student activity** as it happens, pulled from an external learning management system (LMS)
8. **upload new data** (admins): a full workbook, or one kind of data (enrollments, students, sections, …) as CSV or XLSX. It lands in Azure Blob Storage and is validated, loaded and forecast in the background, in the order received, each load a new version
9. **review data quality**: 37 rules flag records that contradict each other (and a few worth a look), shown per load and per section, every rule's records downloadable as Excel
10. **ask questions in plain English** and read plain-English briefings of each forecast and data load (an LLM, a large language model: by default an open-weights model running locally with Ollama)

The whole flow is covered: source data → validated, idempotent loading → PostgreSQL → FastAPI → React. Around it: authentication and roles, observability, tests and CI.

| Read next | |
|---|---|
| [docs/OVERVIEW.md](docs/OVERVIEW.md) | One-document overview: features, the twelve design areas the assignment asks for, and every kind of test |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Architecture, data model (ER), request and integration flows (diagrams) |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Design decisions and trade-offs; scalability, security, monitoring, testing |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Operating and troubleshooting: health checks, tracing a request, recovery |
| [docs/TESTING.md](docs/TESTING.md) | Every test suite: what each file covers, how to run it, what it needs, CI, test doubles, and what is checked by hand |
| [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md) | Changing the code: step-by-step recipes (endpoints, pages, tables, columns, rules, forecast models, LLM tools), querying Postgres directly, and reading or changing the alerts |
| [AI_USAGE.md](AI_USAGE.md) | How AI assistance was used, prompts, and what changed after review |

---

## Quick start

**Requires:** Docker with Compose v2.20+ and `make`. On Windows, use WSL2.

```bash
cp .env.example .env      # then edit: set passwords, the SIS and LMS tokens, and your admin email
make up                   # builds and starts everything; prints the URLs when ready
```

| | URL |
|---|---|
| App | http://localhost:8080 (sign in with `ADMIN_EMAIL` / `ADMIN_PASSWORD` from `.env`; you'll be asked to choose a new password) |
| API docs (OpenAPI) | http://localhost:8000/api/docs |
| Prometheus metrics | http://localhost:8000/metrics |
| Mock SIS | http://localhost:9000/health |
| Mock LMS | http://localhost:9100/health |
| LLM (Ollama) *(after `make ai`)* | http://localhost:11434 (used by the API; the app's **Ask** page is where to try it) |
| Landing zone (Azurite, the Azure Storage emulator) | `127.0.0.1:10000` (blob) and `10001` (queue). Browse it with Azure Storage Explorer: *Attach to a local emulator*. |
| Grafana dashboard *(after `make monitoring`)* | http://localhost:3000 (user `admin`, password `GRAFANA_ADMIN_PASSWORD`) |
| Prometheus and alerts *(after `make monitoring`)* | http://localhost:9090/alerts |

`make up` runs, in order:
1. Postgres
2. migrations, plus the first admin account
3. ETL (validate, load, refresh the analytics views)
4. a first forecast
5. the API, the worker, the mock SIS, the mock LMS and its sync, Azurite and the ingest service, and the web app

Every step waits for the one before it to succeed.

### Optional services

These are off by default, so the core stack stays light. Start them next to a running stack (`make up` first); each one can be started and stopped on its own.

| Service | Start | Stop | What you get |
|---|---|---|---|
| **LLM** (Ollama with `qwen2.5:7b`) | `make ai` (`make ai GPU=1` for an NVIDIA GPU) | `make ai-down` | The **Ask** page and the *plain English* summaries on the Forecast and Operations pages. The first run downloads the model (about 5 GB; it needs about 8 GB of free RAM) and loads it into memory; later runs take seconds. A different model: set `LLM_MODEL` in `.env`, then `make ai` and `docker compose up -d api ingest`. |
| **Monitoring** (Prometheus and Grafana) | `make monitoring` (set `GRAFANA_ADMIN_PASSWORD` in `.env` first) | `make monitoring-down` | The Grafana dashboard at http://localhost:3000 and the alerts at http://localhost:9090/alerts. After editing `ops/prometheus/*.yml`: `make monitoring-reload`. |
| **Browser smoke test** (Playwright) | `make e2e` | stops by itself | The end-to-end test against the running stack; report in `e2e/results/report` |
| **Load test** (k6) | `make load` (e.g. `VUS=50 DURATION=3m`) | stops by itself | A per-endpoint latency summary in `load/results` |

The landing zone (Azurite) and its ingest service are part of `make up`; nothing to start. `make down` stops everything, including the LLM and monitoring, and keeps all data, including the downloaded model; `make up` (and `make ai`, `make monitoring`) bring them back as they were.

### Commands

| Command | What it does |
|---|---|
| `make up` / `make down` / `make reset` | Start / stop / wipe all data and start fresh |
| `make monitoring` / `make monitoring-down` | Start / stop Prometheus and Grafana next to the running stack (opt-in) |
| `make monitoring-reload` | Reload Prometheus after editing `ops/prometheus/*.yml` |
| `make dashboard` | Regenerate the Grafana dashboard JSON after editing `ops/grafana/make_dashboard.py` (Grafana reloads it within seconds) |
| `make etl` | Load the workbook again. Idempotent: an unchanged file inserts and updates nothing (each run is still recorded as a new batch, with its own raw copy and findings). `make etl FILE=data/new.csv TYPE=enrollments` loads one data type from a file in `data/`. |
| `make etl-dry` | Validate the workbook and report findings without touching the database; with `FILE=… TYPE=…`, a file of one data type, checked against the stored data |
| `make forecast` | Run a new forecast for the next open term |
| `make test` / `make test-db` | Unit tests (no database) / database tests against the running stack. What every suite covers: [docs/TESTING.md](docs/TESTING.md) |
| `make e2e` | Browser smoke test (Playwright, in Docker) of the demo path against the running stack; HTML report in `e2e/results/report` |
| `make lint` | ruff, mypy (strict settings), a check that the frontend's API types match the backend models, and the monitoring checks (the dashboard matches its generator; alerts and panels use only exported metrics) |
| `make api-types` | Regenerate `web/src/api/schema.gen.ts` after changing `backend/app/api/schemas.py` (commit the result) |
| `make logs` / `make psql` | Follow all logs / SQL shell |
| `make sis-failures RATE=0.8` · `make sis-timeouts` · `make sis-healthy` | Change the mock SIS's behavior at runtime (for demos) |
| `make lms-sync` · `make lms-burst COUNT=2000` · `make lms-failures RATE=0.8` · `make lms-healthy` | Pull from the LMS now; add a backlog to it; make it fail (for demos). The sync also runs by itself every 30 s. |
| `make web-test` | Frontend unit and component tests (Vitest and Testing Library, in Docker) |
| `make load` (`VUS=50 DURATION=3m`) | Load test of the read path with k6 against the running stack; per-endpoint latency summary in `load/results` |
| `make ai` (`GPU=1`) · `make ai-down` | Start the local LLM (Ollama) and download `LLM_MODEL` the first time (about 5 GB) / stop it, keeping the model. The Ask page and the summaries work while it runs. |
| `make ingest-once` · `make ingestions` | Landing zone: handle queued events and scan `incoming/` now (the service also does this by itself); list the latest workbooks and what happened to them |
| `make reset-password EMAIL=…` | Recovery: set a temporary password when no admin can sign in |
| `make web-dev` | Frontend with hot reload on http://localhost:5173 (API must be running) |

---

## A five-minute demo

1. **Sign in** as the admin and choose a new password (temporary passwords must be changed).
2. **Search** for `data scince` (sic) or `comp sci`: matching tolerates typos and requires every word to match. The catalog's size is shown under the search box, and each tab (All, Courses, Programs) shows how many match.
   Open a **program** (e.g. *BS Computer Science*): students by status, enrollments per term, and its **Courses**: its department's courses first, then (*Show the other courses*) the others its students take. Click a course to drill into it; the breadcrumb keeps the program.
3. **Course page:** enrollment by term against capacity, figures for this term and next, and the sections table. **Click a section** for the drill-down: seats, grades, where students come from, the roster (masked for analysts), and that section's data-quality findings, each rule's records downloadable as .xlsx (or all of them at once).
4. **Trends:** (links that drill down end in ›; the breadcrumb at the top of each drill-down shows the way back) institution totals and departments, each compared with the same season a year earlier and with that season's average over the two previous years (Spring runs busier than Fall). **Click a department** for its courses: each course's demand per term, the same two comparisons (years a course didn't run are left out), fill rate and sections.
5. **Forecast:** the backtest table shows how the model was chosen.
   - Pooled demand per section: **16.6% error (WAPE)**, against 37.6% for the naive same-season baseline.
   - Each course has an 80% range, a flag for over or under capacity, and recommended sections.
6. **Publish to SIS**, then open **Integrations**. To see retries, run `make sis-failures RATE=0.8` before publishing. Each attempt shows RETRYING, with growing waits, until DELIVERED. Run `make sis-timeouts` to see a late reply resolved by idempotent replay.
7. **LMS sync:** on **Integrations**, the *LMS activity sync* panel shows the cursor, events stored and rejected, and why. Run `make lms-burst COUNT=2000` and press **Sync now**: it fetches up to 5 pages of 200, and the background sync pages through the rest within seconds. Run `make lms-failures RATE=1`: the sync backs off (Retry-After honored) and the attempt log shows LMS rows with RETRYING and a rising attempt number (each retry is for the same page); `make lms-healthy` and it catches up without losing or duplicating events. New events also appear on the section pages' *Student activity*.
8. **Operations:** last load; *Recent loads*, where ▸ opens a load: rows read, accepted, rejected and written per table, its findings per rule, and every rejected row with its row number, the reason and its values in the file (download them as .xlsx); data-quality rules (what flagged, for review, corrected and rejected mean; 37 rules, the *for review* ones listed last, such as students taking a course in another college or at another level, room or instructor double-booked, a registration date months before the term; expand a rule with ▸ for examples, or **Download .xlsx** for every record it found, with student details masked for analysts), delivery backlog, forecast accuracy, sign-in activity.
   With `make monitoring` running, open **Grafana**. Run `make sis-failures RATE=1` and publish a forecast. The *Delivery attempts* bars turn orange (retrying) and then red once all 6 attempts are used, within about a minute with backoff. `SisDeliveriesFailed` appears in the dashboard's *Firing alerts* table within about 30 s of that (one scrape and one evaluation). `SisRetriesElevated` needs more than 5 retries in 15 minutes, so publish a second forecast to see it too. Run `make sis-healthy` and press Retry on the Integrations page: `SisDeliveriesFailed` clears once the delivery succeeds, and `SisRetriesElevated` once the retries are older than 15 minutes.
9. **Users** (admin): create an analyst, sign in as them, and check that student details are masked and publishing is admin-only. The **security log** shows every step.
10. **API keys:** on **Account**, create a read key and call the API from a terminal (next section). Revoke it and the next call gets 401.
11. **Landing zone:** on **Operations → Data uploads**, upload `data/University_Student_Synthetic_Dataset.xlsx`. It shows *Waiting*, *Loading*, then *Already loaded* (same content as the start-up load). Change a value in a copy of the workbook and upload that: it is loaded, a new forecast runs, and the status becomes *Loaded*, with the new load batch and forecast run numbers. A file that isn't a workbook ends up *Not a valid workbook*, with the reason, in the `failed/` folder.
    - **One data type:** choose *Enrollments* in the picker (the expected columns appear), and upload a CSV with a few rows copied from the workbook's *Enrollments* sheet with one value changed. Only those rows change; *Recent loads* shows "Only enrollments". A row whose student doesn't exist is rejected with the reason; the rest load.
    - **Versions:** upload the unchanged workbook again now: it is loaded (not *Already loaded*), and restores the rows the CSV changed.
12. **Plain English** *(run `make ai` once first: it starts a local model with Ollama and downloads it, about 5 GB; until then the pages say how to start it)*: open **Ask** and try an example question; each answer lists the data it used, with links. The **Forecast** page and **Operations** page have a *Generate summary* button for the forecast and the last load.

---

## Using the API from scripts

Everything the app shows comes from the REST API, documented at http://localhost:8000/api/docs. Scripts, notebooks and BI tools use it with an **API key** instead of signing in.

1. In the app, open **Account → API keys**, name the key, choose a scope and an expiry, and press **Create key**. Copy the key: it is shown only once.
2. Send it as a Bearer token:

```bash
KEY=eik_…                                   # the key you copied
curl -s -H "Authorization: Bearer $KEY" http://localhost:8080/api/v1/auth/whoami
curl -s -H "Authorization: Bearer $KEY" "http://localhost:8080/api/v1/search?q=data&type=course"
curl -s -H "Authorization: Bearer $KEY" http://localhost:8080/api/v1/trends/terms
```

```python
import os, requests, pandas as pd

api = requests.Session()
api.headers["Authorization"] = f"Bearer {os.environ['ENROLLMENT_API_KEY']}"
base = "http://localhost:8080/api/v1"

terms = pd.DataFrame(api.get(f"{base}/trends/terms").json())
forecast = api.get(f"{base}/forecasts/latest").json()
courses = pd.DataFrame(forecast["courses"])          # predicted demand, range, risk flag per course
```

| | |
|---|---|
| **What a key can do** | It acts as you, with your role. **Read** keys can only make GET requests. **Write** keys can also run forecasts and, for admins, publish and retry. Student details are masked for analysts' keys, as in the app; admins' roster reads are audited. |
| **What a key can't do** | Manage API keys, users or the security log, or sign out: those need a signed-in browser session, so a leaked key can't create more keys or change accounts. |
| **Lifetime** | Every key expires (1 to 365 days through the API; the app offers 7 to 365). Revoking it, deactivating its owner, or an admin resetting the owner's password ends it at once. |
| **Limits** | 20 requests a second per key through nginx (port 8080), bursts of 40; beyond that, HTTP 429. At most 20 active keys per user. Use port 8080: the API's own port (8000) is published for local development and isn't rate-limited. |
| **Uploads** | `curl -H "Authorization: Bearer $KEY" -F data_type=enrollment -F file=@spring.csv http://localhost:8080/api/v1/ingestions` (an admin's **write** key); `GET /api/v1/ingestions/types` lists the data types and their columns, `GET /api/v1/ingestions/{id}` the progress. |
| **Assistant** | `POST /api/v1/assistant/ask` needs a **write** key (it is a POST); it counts against the same hourly question budget as the app. |
| **Errors** | The same JSON error shape as the app: `401 invalid_api_key`, `403 insufficient_scope`, `403 forbidden` (your role), `403 session_required`, each with a `request_id`. |
| **Storage** | Only a hash of each key is stored; the list shows a key's prefix (`eik_AbCd2345_…`), when it was last used and from where. |

## What's inside

| Layer | Implementation |
|---|---|
| Data processing | `backend/app/etl/`: one declarative table spec drives type and constraint validation (bad rows rejected, rejections cascade to child rows) and 37 business data-quality rules (flagged, "for review", or corrected only when unambiguous). Idempotent, transactional load with an advisory lock and an audit row per batch. |
| Storage | PostgreSQL 16 in five schemas: `raw` (lineage), `etl` (batches, findings), `core` (constrained entities), `analytics` (materialized views, forecasts), `integration` (outbox, delivery log), plus `auth`. Alembic migrations. |
| Application | FastAPI (`backend/app/api/`): plain SQL against the views, one error format, request IDs, role checks |
| Analytics and forecasting | `backend/app/forecast/`: five candidate models; a rolling-origin backtest picks the most accurate; empirical 80% intervals; capacity recommendations |
| Landing zone | `backend/app/ingest/`: Azure Blob Storage container `landing` (`incoming/` → `processed/` or `failed/`) and a Storage Queue of Event Grid *BlobCreated* events. Uploads are a full workbook or one data type (CSV or XLSX, typed by the upload or by its folder, `incoming/enrollments/…`); one data type is validated against the stored data in the load's transaction. The ingest service loads each file once (keyed by blob name and ETag), in the order received; a file identical to the latest load is skipped, an earlier version is loaded again to restore it. It retries, gives up after 5 attempts, and scans every 5 minutes for anything an event missed. Locally the emulator Azurite stands in for Azure. |
| Plain-language assistant | `backend/app/assistant/`: a local open-weights model (`qwen2.5:7b`) served by Ollama, or any OpenAI-compatible API or Azure OpenAI, with tool calling over 9 read-only, aggregated functions (no student or instructor data reaches the model). Summaries are written from facts computed in SQL. Every question and answer is recorded with the tools it used; 30 requests per user per hour. |
| Integration | **Outbound to the SIS:** transactional outbox, plus a worker (`FOR UPDATE SKIP LOCKED`, leases, exponential backoff with jitter, Retry-After, idempotency keys). **Inbound from the LMS:** a cursor-based sync that maps LMS identifiers to ours, stores pages idempotently with the cursor in the same transaction, and quarantines bad events with the reason. Both external systems (`mock-sis/`, `mock-lms/`) are separate services that inject failures. |
| User experience | React, TypeScript, Vite, TanStack Query, Recharts (`web/`); nginx serves the app and proxies the API on the same origin |
| Security | Users in Postgres, scrypt passwords, server-side sessions (HttpOnly cookie), CSRF tokens, lockout and rate limits, admin/analyst roles, masked student data, security audit log, CSP; hashed, scoped, expiring API keys for scripts |
| Operations | Structured JSON logs with request IDs; Prometheus `/metrics`; `/health` and `/ready`; Operations page; opt-in Prometheus with 21 alert rules and a provisioned Grafana dashboard (`ops/`); GitHub Actions CI |

### Repository layout

```
backend/          FastAPI app, ETL, forecast, worker, migrations, tests (one image, several commands)
  app/etl/        spec, extract, validate, transform, quality rules, load, CLI
  app/forecast/   candidate models, backtest engine, persistence, CLI
  app/integration outbox, retry policy, SIS client and worker; LMS client and sync
  app/ingest/     landing zone: blob and queue store (Azure SDK, or in memory for tests), ingest service
  app/assistant/  LLM client (Ollama, OpenAI-compatible, Azure), read-only tools, questions, summaries
  app/auth/       passwords, users and sessions, API keys, bootstrap, recovery CLI
  app/api/        routes, auth endpoints and guards, schemas, middleware, errors
  migrations/     0001 schema · 0002 analytics views · 0003 outbox · 0004 auth · 0005 LMS sync · 0006 API keys · 0007 landing zone and assistant · 0008 typed uploads · 0009 for-review findings
  tests/unit      no database needed
  tests/integration  against the running database
mock-sis/         external system 1: receives capacity plans (standard-library Python, own image and storage)
mock-lms/         external system 2: activity feed the app pulls from (standard-library Python, own image and storage)
load/             k6 load test of the read path
web/              React app and nginx config (src/api/schema.gen.ts is generated from the API models)
e2e/              Playwright smoke test (runs in the official Playwright image)
ops/              Prometheus config and alert rules; Grafana provisioning, the dashboard and its generator; check_metrics.py
data/             the supplied synthetic workbook
docs/             architecture, decisions, runbook, testing, AI-usage records
```

## Configuration

All settings come from `.env` (git-ignored; documented in `.env.example`). Nothing secret is committed.

| Setting | Purpose |
|---|---|
| `POSTGRES_*` | Database credentials. The connection URL is built with URL-encoding, so any password works. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_FULL_NAME` | First admin, created only when no users exist |
| `SESSION_COOKIE_SECURE` | `true` when served over HTTPS |
| `SIS_API_TOKEN` | Shared secret between the worker and the SIS |
| `SIS_FAILURE_RATE`, `SIS_TIMEOUT_RATE` | Mock SIS behavior at start-up |
| `LMS_API_TOKEN` | Shared secret between the LMS sync and the LMS |
| `LMS_FAILURE_RATE`, `LMS_RATE_LIMIT_RATE`, `LMS_EVENT_INTERVAL_S` | Mock LMS behavior at start-up: injected 5xx, 429s, and how often new activity appears |
| `AZURE_STORAGE_CONNECTION_STRING` | The landing zone. Unset, it points at the bundled Azurite emulator. For a real account, set its connection string, or set `AZURE_STORAGE_BLOB_URL` and `AZURE_STORAGE_QUEUE_URL` to use a managed identity. With Event Grid sending the events, set `INGEST_SEND_EVENTS=false`. |
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY` | The plain-language features. Default: `ollama` with `qwen2.5:7b` at `http://ollama:11434` (start it with `make ai`). `openai` for any OpenAI-compatible API (base URL, key, model); `azure` with `AZURE_OPENAI_ENDPOINT`, `_API_KEY`, `_DEPLOYMENT`; empty turns the features off. |
| `GRAFANA_ADMIN_PASSWORD` | Grafana `admin` password, applied when Grafana first starts |
| `API_PORT`, `WEB_PORT`, `SIS_PORT`, `LMS_PORT`, `POSTGRES_PORT`, `PROMETHEUS_PORT`, `GRAFANA_PORT`, `AZURITE_BLOB_PORT`, `AZURITE_QUEUE_PORT`, `OLLAMA_PORT` | Host ports (Prometheus, Grafana, Azurite and Ollama bind to 127.0.0.1 only) |

Additional settings (session lifetimes, lockout thresholds, retry policy, LMS page size and interval, pool sizes, upload size limit, scan interval, assistant limits) have defaults in `backend/app/core/config.py` and can be overridden with environment variables of the same name.
