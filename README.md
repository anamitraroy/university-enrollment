# Enrollment Insights

An end-to-end application over a synthetic university dataset. A university user can:

1. **search** courses and programs (tolerates typos)
2. **view** current and historical enrollment
3. **drill into** individual sections
4. **spot trends** by term and department
5. **forecast** next-term course demand, with a backtest that shows how accurate it is
6. **publish** the forecast to an external student information system (SIS), with reliable retries
7. **see new student activity** as it happens, pulled from an external learning management system (LMS)

The whole flow is covered: source data → validated, idempotent loading → PostgreSQL → FastAPI → React. Around it: authentication and roles, observability, tests and CI.

| Read next | |
|---|---|
| [docs/OVERVIEW.md](docs/OVERVIEW.md) | One-document overview: features, the twelve design areas the assignment asks for, and every kind of test |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Architecture, data model (ER), request and integration flows (diagrams) |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Design decisions and trade-offs; scalability, security, monitoring, testing |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Operating and troubleshooting: health checks, tracing a request, recovery |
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
| Grafana dashboard *(after `make monitoring`)* | http://localhost:3000 (user `admin`, password `GRAFANA_ADMIN_PASSWORD`) |
| Prometheus and alerts *(after `make monitoring`)* | http://localhost:9090/alerts |

`make up` runs, in order:
1. Postgres
2. migrations, plus the first admin account
3. ETL (validate, load, refresh the analytics views)
4. a first forecast
5. the API, the worker, the mock SIS, the mock LMS and its sync, and the web app

Every step waits for the one before it to succeed.

### Commands

| Command | What it does |
|---|---|
| `make up` / `make down` / `make reset` | Start / stop / wipe all data and start fresh |
| `make monitoring` / `make monitoring-down` | Start / stop Prometheus and Grafana next to the running stack (opt-in) |
| `make monitoring-reload` | Reload Prometheus after editing `ops/prometheus/*.yml` |
| `make dashboard` | Regenerate the Grafana dashboard JSON after editing `ops/grafana/make_dashboard.py` (Grafana reloads it within seconds) |
| `make etl` | Load the workbook again. Idempotent: an unchanged file inserts and updates nothing (each run is still recorded as a new batch, with its own raw copy and findings). |
| `make etl-dry` | Validate the workbook and report findings without touching the database |
| `make forecast` | Run a new forecast for the next open term |
| `make test` / `make test-db` | Unit tests (no database) / database tests against the running stack |
| `make e2e` | Browser smoke test (Playwright, in Docker) of the demo path against the running stack; HTML report in `e2e/results/report` |
| `make lint` | ruff, mypy (strict settings), a check that the frontend's API types match the backend models, and the monitoring checks (the dashboard matches its generator; alerts and panels use only exported metrics) |
| `make api-types` | Regenerate `web/src/api/schema.gen.ts` after changing `backend/app/api/schemas.py` (commit the result) |
| `make logs` / `make psql` | Follow all logs / SQL shell |
| `make sis-failures RATE=0.8` · `make sis-timeouts` · `make sis-healthy` | Change the mock SIS's behavior at runtime (for demos) |
| `make lms-sync` · `make lms-burst COUNT=2000` · `make lms-failures RATE=0.8` · `make lms-healthy` | Pull from the LMS now; add a backlog to it; make it fail (for demos). The sync also runs by itself every 30 s. |
| `make web-test` | Frontend unit and component tests (Vitest and Testing Library, in Docker) |
| `make load` (`VUS=50 DURATION=3m`) | Load test of the read path with k6 against the running stack; per-endpoint latency summary in `load/results` |
| `make reset-password EMAIL=…` | Recovery: set a temporary password when no admin can sign in |
| `make web-dev` | Frontend with hot reload on http://localhost:5173 (API must be running) |

---

## A five-minute demo

1. **Sign in** as the admin and choose a new password (temporary passwords must be changed).
2. **Search** for `data scince` (sic) or `comp sci`: matching tolerates typos and requires every word to match.
3. **Course page:** enrollment by term against capacity, figures for this term and next, and the sections table. **Click a section** for the drill-down: seats, grades, where students come from, the roster (masked for analysts), and that section's data-quality findings.
4. **Trends:** institution totals and departments, each compared with the same season a year earlier (Spring runs busier than Fall).
5. **Forecast:** the backtest table shows how the model was chosen.
   - Pooled demand per section: **16.6% error (WAPE)**, against 37.6% for the naive same-season baseline.
   - Each course has an 80% range, a flag for over or under capacity, and recommended sections.
6. **Publish to SIS**, then open **Integrations**. To see retries, run `make sis-failures RATE=0.8` before publishing. Each attempt shows RETRYING, with growing waits, until DELIVERED. Run `make sis-timeouts` to see a late reply resolved by idempotent replay.
7. **LMS sync:** on **Integrations**, the *LMS activity sync* panel shows the cursor, events stored and rejected, and why. Run `make lms-burst COUNT=2000` and press **Sync now**: it fetches up to 5 pages of 200, and the background sync pages through the rest within seconds. Run `make lms-failures RATE=1`: the sync backs off (Retry-After honored) and the attempt log shows LMS rows with RETRYING and a rising attempt number (each retry is for the same page); `make lms-healthy` and it catches up without losing or duplicating events. New events also appear on the section pages' *Student activity*.
8. **Ops:** last load, data-quality rules with example rows, delivery backlog, forecast accuracy, sign-in activity.
   With `make monitoring` running, open **Grafana**. Run `make sis-failures RATE=1` and publish a forecast. The *Delivery attempts* bars turn orange (retrying) and then red once all 6 attempts are used, within about a minute with backoff. `SisDeliveriesFailed` appears in the dashboard's *Firing alerts* table within about 30 s of that (one scrape and one evaluation). `SisRetriesElevated` needs more than 5 retries in 15 minutes, so publish a second forecast to see it too. Run `make sis-healthy` and press Retry on the Integrations page: `SisDeliveriesFailed` clears once the delivery succeeds, and `SisRetriesElevated` once the retries are older than 15 minutes.
9. **Users** (admin): create an analyst, sign in as them, and check that student details are masked and publishing is admin-only. The **security log** shows every step.
10. **API keys:** on **Account**, create a read key and call the API from a terminal (next section). Revoke it and the next call gets 401.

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
| **Errors** | The same JSON error shape as the app: `401 invalid_api_key`, `403 insufficient_scope`, `403 forbidden` (your role), `403 session_required`, each with a `request_id`. |
| **Storage** | Only a hash of each key is stored; the list shows a key's prefix (`eik_AbCd2345_…`), when it was last used and from where. |

## What's inside

| Layer | Implementation |
|---|---|
| Data processing | `backend/app/etl/`: one declarative table spec drives type and constraint validation (bad rows rejected, rejections cascade to child rows) and 17 business data-quality rules (flagged, or corrected only when unambiguous). Idempotent, transactional load with an advisory lock and an audit row per batch. |
| Storage | PostgreSQL 16 in five schemas: `raw` (lineage), `etl` (batches, findings), `core` (constrained entities), `analytics` (materialized views, forecasts), `integration` (outbox, delivery log), plus `auth`. Alembic migrations. |
| Application | FastAPI (`backend/app/api/`): plain SQL against the views, one error format, request IDs, role checks |
| Analytics and forecasting | `backend/app/forecast/`: five candidate models; a rolling-origin backtest picks the most accurate; empirical 80% intervals; capacity recommendations |
| Integration | **Outbound to the SIS:** transactional outbox, plus a worker (`FOR UPDATE SKIP LOCKED`, leases, exponential backoff with jitter, Retry-After, idempotency keys). **Inbound from the LMS:** a cursor-based sync that maps LMS identifiers to ours, stores pages idempotently with the cursor in the same transaction, and quarantines bad events with the reason. Both external systems (`mock-sis/`, `mock-lms/`) are separate services that inject failures. |
| User experience | React, TypeScript, Vite, TanStack Query, Recharts (`web/`); nginx serves the app and proxies the API on the same origin |
| Security | Users in Postgres, scrypt passwords, server-side sessions (HttpOnly cookie), CSRF tokens, lockout and rate limits, admin/analyst roles, masked student data, security audit log, CSP; hashed, scoped, expiring API keys for scripts |
| Operations | Structured JSON logs with request IDs; Prometheus `/metrics`; `/health` and `/ready`; Ops page; opt-in Prometheus with 18 alert rules and a provisioned Grafana dashboard (`ops/`); GitHub Actions CI |

### Repository layout

```
backend/          FastAPI app, ETL, forecast, worker, migrations, tests (one image, several commands)
  app/etl/        spec, extract, validate, transform, quality rules, load, CLI
  app/forecast/   candidate models, backtest engine, persistence, CLI
  app/integration outbox, retry policy, SIS client and worker; LMS client and sync
  app/auth/       passwords, users and sessions, API keys, bootstrap, recovery CLI
  app/api/        routes, auth endpoints and guards, schemas, middleware, errors
  migrations/     0001 schema · 0002 analytics views · 0003 outbox · 0004 auth · 0005 LMS sync · 0006 API keys
  tests/unit      no database needed
  tests/integration  against the running database
mock-sis/         external system 1: receives capacity plans (standard-library Python, own image and storage)
mock-lms/         external system 2: activity feed the app pulls from (standard-library Python, own image and storage)
load/             k6 load test of the read path
web/              React app and nginx config (src/api/schema.gen.ts is generated from the API models)
e2e/              Playwright smoke test (runs in the official Playwright image)
ops/              Prometheus config and alert rules; Grafana provisioning, the dashboard and its generator; check_metrics.py
data/             the supplied synthetic workbook
docs/             architecture, decisions, runbook, AI-usage records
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
| `GRAFANA_ADMIN_PASSWORD` | Grafana `admin` password, applied when Grafana first starts |
| `API_PORT`, `WEB_PORT`, `SIS_PORT`, `LMS_PORT`, `POSTGRES_PORT`, `PROMETHEUS_PORT`, `GRAFANA_PORT` | Host ports (Prometheus and Grafana bind to 127.0.0.1 only) |

Additional settings (session lifetimes, lockout thresholds, retry policy, LMS page size and interval, pool sizes) have defaults in `backend/app/core/config.py` and can be overridden with environment variables of the same name.
