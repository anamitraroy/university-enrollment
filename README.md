# Enrollment Insights

An end-to-end application over a synthetic university dataset. A university user can:

1. **search** courses and programs (tolerates typos)
2. **view** current and historical enrollment
3. **drill into** individual sections
4. **spot trends** by term and department
5. **forecast** next-term course demand, with a backtest that shows how accurate it is
6. **publish** the forecast to an external student information system (SIS), with reliable retries

The whole flow is covered: source data → validated, idempotent loading → PostgreSQL → FastAPI → React. Around it: authentication and roles, observability, tests and CI.

| Read next | |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Architecture, data model (ER), request and integration flows (diagrams) |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Design decisions and trade-offs; scalability, security, monitoring, testing |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Operating and troubleshooting: health checks, tracing a request, recovery |
| [AI_USAGE.md](AI_USAGE.md) | How AI assistance was used, prompts, and what changed after review |

---

## Quick start

**Requires:** Docker with Compose v2.20+ and `make`. On Windows, use WSL2.

```bash
cp .env.example .env      # then edit: set passwords, the SIS token, and your admin email
make up                   # builds and starts everything; prints the URLs when ready
```

| | URL |
|---|---|
| App | http://localhost:8080 (sign in with `ADMIN_EMAIL` / `ADMIN_PASSWORD` from `.env`; you'll be asked to choose a new password) |
| API docs (OpenAPI) | http://localhost:8000/api/docs |
| Prometheus metrics | http://localhost:8000/metrics |
| Mock SIS | http://localhost:9000/health |
| Grafana dashboard *(after `make monitoring`)* | http://localhost:3000 (user `admin`, password `GRAFANA_ADMIN_PASSWORD`) |
| Prometheus and alerts *(after `make monitoring`)* | http://localhost:9090/alerts |

`make up` runs, in order:
1. Postgres
2. migrations, plus the first admin account
3. ETL (validate, load, refresh the analytics views)
4. a first forecast
5. the API, the worker, the mock SIS and the web app

Every step waits for the one before it to succeed.

### Commands

| Command | What it does |
|---|---|
| `make up` / `make down` / `make reset` | Start / stop / wipe all data and start fresh |
| `make monitoring` / `make monitoring-down` | Start / stop Prometheus and Grafana next to the running stack (opt-in) |
| `make monitoring-reload` | Reload Prometheus after editing `ops/prometheus/*.yml` |
| `make etl` | Load the workbook again. Idempotent: an unchanged file makes 0 changes. |
| `make etl-dry` | Validate the workbook and report findings without touching the database |
| `make forecast` | Run a new forecast for the next open term |
| `make test` / `make test-db` | Unit tests (no database) / database tests against the running stack |
| `make lint` | ruff and mypy |
| `make logs` / `make psql` | Follow all logs / SQL shell |
| `make sis-failures RATE=0.8` · `make sis-timeouts` · `make sis-healthy` | Change the mock SIS's behavior at runtime (for demos) |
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
7. **Ops:** last load, data-quality rules with example rows, delivery backlog, forecast accuracy, sign-in activity.
   With `make monitoring` running, open **Grafana**. Run `make sis-failures RATE=1` and publish a forecast. The *Delivery attempts* bars turn orange (retrying) and then red once all 6 attempts are used, about two minutes with backoff. `SisRetriesElevated` and then `SisDeliveriesFailed` appear in the dashboard's *Firing alerts* table. Run `make sis-healthy` and press Retry on the Integrations page, and the alerts clear.
8. **Users** (admin): create an analyst, sign in as them, and check that student details are masked and publishing is admin-only. The **security log** shows every step.

---

## What's inside

| Layer | Implementation |
|---|---|
| Data processing | `backend/app/etl/`: one declarative table spec drives type and constraint validation (bad rows rejected, rejections cascade to child rows) and 17 business data-quality rules (flagged, or corrected only when unambiguous). Idempotent, transactional load with an advisory lock and an audit row per batch. |
| Storage | PostgreSQL 16 in five schemas: `raw` (lineage), `etl` (batches, findings), `core` (constrained entities), `analytics` (materialized views, forecasts), `integration` (outbox, delivery log), plus `auth`. Alembic migrations. |
| Application | FastAPI (`backend/app/api/`): plain SQL against the views, one error format, request IDs, role checks |
| Analytics and forecasting | `backend/app/forecast/`: five candidate models; a rolling-origin backtest picks the most accurate; empirical 80% intervals; capacity recommendations |
| Integration | Transactional outbox, plus a worker (`FOR UPDATE SKIP LOCKED`, leases, exponential backoff with jitter, Retry-After, idempotency keys). The mock SIS (`mock-sis/`) is a separate service that injects failures. |
| User experience | React, TypeScript, Vite, TanStack Query, Recharts (`web/`); nginx serves the app and proxies the API on the same origin |
| Security | Users in Postgres, scrypt passwords, server-side sessions (HttpOnly cookie), CSRF tokens, lockout and rate limits, admin/analyst roles, masked student data, security audit log, CSP |
| Operations | Structured JSON logs with request IDs; Prometheus `/metrics`; `/health` and `/ready`; Ops page; opt-in Prometheus with 15 alert rules and a provisioned Grafana dashboard (`ops/`); GitHub Actions CI |

### Repository layout

```
backend/          FastAPI app, ETL, forecast, worker, migrations, tests (one image, several commands)
  app/etl/        spec, extract, validate, transform, quality rules, load, CLI
  app/forecast/   candidate models, backtest engine, persistence, CLI
  app/integration outbox, retry policy, SIS client, worker
  app/auth/       passwords, users and sessions, bootstrap, recovery CLI
  app/api/        routes, auth endpoints and guards, schemas, middleware, errors
  migrations/     0001 schema · 0002 analytics views · 0003 outbox · 0004 auth
  tests/unit      no database needed
  tests/integration  against the running database
mock-sis/         the external system (standard-library Python, own image and storage)
web/              React app and nginx config
ops/              Prometheus config and alert rules; Grafana data source, dashboard provisioning and dashboard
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
| `GRAFANA_ADMIN_PASSWORD` | Grafana `admin` password, applied when Grafana first starts |
| `API_PORT`, `WEB_PORT`, `SIS_PORT`, `POSTGRES_PORT`, `PROMETHEUS_PORT`, `GRAFANA_PORT` | Host ports (Prometheus and Grafana bind to 127.0.0.1 only) |

Additional settings (session lifetimes, lockout thresholds, retry policy, pool sizes) have defaults in `backend/app/core/config.py` and can be overridden with environment variables of the same name.
