# Design decisions

Each decision gives what was chosen, why, and what it costs. The aim throughout: the simplest design that handles the assignment's real concerns (data quality, reproducibility, a reliable integration, security) and has a clear path to scale.

## 1. Platform

| Decision | Why | Trade-off / alternative |
|---|---|---|
| **One PostgreSQL 16** for storage, search, analytics and the outbox | One engine to run and back up. Real constraints, trigram search, materialized views, JSONB and `SKIP LOCKED` cover every need here. Transactions span data and the outbox. | A separate search engine, warehouse or queue would each scale further but add moving parts the data volume doesn't justify (§6) |
| **Python backend** (pandas for the ETL, FastAPI and SQLAlchemy Core for the API) | One language for data and services; typed request and response models; OpenAPI for free | Sync endpoints in a threadpool rather than async: simpler and plenty fast here; async is a contained change later |
| **Plain SQL** over the views instead of an ORM model layer | The queries are reporting queries; SQL keeps them readable and shows the cost of each | Less mapping code to maintain; the schema is owned by migrations |
| **One backend image, several commands** (migrate, ETL, forecast, API, worker) | Every component runs the same code version | The image is slightly larger than per-service images |
| **React, TypeScript, TanStack Query, Recharts**, served by nginx on the same origin as the API | Typed client, caching and polling built in; same origin means no CORS and lets the session cookie be SameSite=Strict | — |
| **Docker Compose** with ordered, health-gated start-up and a Makefile | `make up` reproduces the whole system; start-up order is explicit | Kubernetes for production (§6) |

## 2. Data processing

| Decision | Why |
|---|---|
| **Layered schemas:** `raw` → `core` → `analytics`, plus `etl` | `raw` keeps every source row per batch (lineage, and the originals of anything corrected). `core` is constrained, so the database itself rejects bad data. `analytics` holds pre-computed figures. |
| **One declarative table spec** drives extraction, validation and loading | Rules and loader cannot drift apart; adding a column is one edit |
| **Two kinds of check.** Hard validation (types, required, allowed values, ranges, keys, foreign keys) rejects the row, and rejected parents cascade to their children. Business rules (17) load the row and record a finding. | A row that can't be stored safely is rejected. A row that is real but odd (late enrollment, over capacity) is kept and made visible. |
| **Correct only when the right value is unambiguous** (2 rules: term mismatch → use the section's term; grades on unfinished terms → cleared). Everything else is flagged. | Silent fixes hide problems; every correction is logged and the original stays in `raw` |
| **Duplicate keys reject every copy** | With conflicting rows there is no safe winner |
| **Idempotent, transactional load.** `COPY` into a temp table, then upsert only rows that changed, all in one transaction under an advisory lock, with the view refresh inside it. | Re-running is safe (0 changes on the same file); a failure changes nothing; two loads never run at once; readers never see new rows next to stale aggregates |
| **Rows missing from a newer file are reported, not deleted** | Children may reference them; deletion should be a deliberate decision |

**What the data-quality findings changed:**
- Letter grades disagree with scores about 78% of the time, so scores are excluded from analytics.
- About 90% of activity falls outside its term, so engagement is shown as indicative only and kept out of the forecast.
- Completed enrollments in open terms still count as seats, so open terms compare like-for-like with past terms.

## 3. Analytics and forecasting

**Metric definitions live in SQL views (migration 0002)**, so every screen and the forecast use the same numbers.
- **Demand includes the waitlist.** Otherwise demand can never exceed capacity, and a forecast built on it under-predicts exactly where it matters.

**Forecasting method: measure first, then let a backtest choose.** Measurements on the data:

| Measurement | Result |
|---|---|
| Correlation of demand with sections offered | 0.90 |
| Correlation of a section's demand with its capacity | 0.04 |
| A course's demand per section against its previous offering | −0.11 (no persistence) |
| Demand per section | about 19 ± 4, with no real season, level or department effect |
| Course history | No course ran in all 6 terms; 16 ran only once |

**Five candidates** were fitted, from simplest to most course-specific:
1. pooled rate per section
2. pooled rate by season
3. course rate shrunk toward the pooled rate (empirical Bayes; the shrinkage strength is estimated from the data)
4. course mean
5. naive last same-season offering (the baseline)

**Backtest.** For each closed term that has earlier history, every candidate is fitted on the terms before it and scored on that term. The lowest WAPE (weighted absolute percentage error) wins; ties go to the simpler model.

| Model | WAPE |
|---|---:|
| Pooled rate (selected) | **16.6%** |
| Naive baseline | 37.6% |
| Course mean | 36.4% |

- The shrinkage model collapses to the pooled rate, which is itself evidence that courses don't genuinely differ.
- **Sanity check:** forecasting the nearly complete Fall 2026 gives 626 against 628 registered.
- **No leakage:** registrations in the target term are never a model input (a unit test enforces this). They are shown alongside as "registered so far".

**Intervals:** 80% intervals come from the selected model's own backtest errors, scaled by √sections. They covered 79.8% of backtest actuals.

**Recommendations:**
- **Sections needed:** enough sections at the scheduled size to seat the upper bound.
- **Over capacity:** flagged when the upper bound exceeds scheduled seats.
- **Under-utilized:** flagged when the forecast is below half of the seats.

**Limits stated plainly:**
- With so little history, this is a planning aid, not a precise prediction.
- In this synthetic data demand follows the sections offered, so "fewer sections" recommendations assume students would consolidate into the remaining ones. Real data would need a test of that assumption.
- The pipeline (backtest, selection, intervals) is the durable part: on real data with course persistence, the course-specific candidates would win automatically.

## 4. Integration with an external system

| Decision | Why |
|---|---|
| **Transactional outbox:** publishing writes a row in the same transaction as the request; a worker delivers it | User requests never wait on, or fail because of, the SIS; nothing is lost if the SIS or the worker is down |
| **Deterministic idempotency key per forecast run**, unique in the outbox and required by the SIS | Publishing twice is one delivery here and at the SIS. A retry after a timeout gets the stored result back instead of creating a duplicate. |
| **`FOR UPDATE SKIP LOCKED` claims with a lease** (`locked_until`) | Several workers never take the same row; a crashed worker's rows are reclaimed when its lease expires |
| **Retry policy:** retry 408, 429, 5xx and timeouts with exponential backoff (equal jitter, honoring Retry-After); fail fast on other 4xx such as 409 and 422 | Retries that can succeed, without hammering a server that is recovering; client bugs surface at once |
| **One `integration.events` row per attempt**, in the dataset's `Integration_Events` shape | The app's history sits next to the dataset's and can be compared directly |
| **Mock SIS as a separate standard-library service**, with its own storage and token, and failures injectable at runtime | A real network boundary; failure behavior (including slow successes) can be demonstrated live |

## 5. Security

| Area | Implementation |
|---|---|
| **Authentication** | Users in Postgres. Passwords hashed with scrypt (N=2^14, r=8, p=1, per-password salt, versioned format so the next login rehashes when parameters change). |
| **Sessions** | Server-side. A 256-bit random token in an HttpOnly, SameSite=Strict cookie (Secure with HTTPS); only its SHA-256 is stored. Idle (30 min) and absolute (8 h) expiry. Logout, deactivation, password change and reset revoke sessions immediately. A JWT was rejected because it can't be revoked before it expires. |
| **CSRF** | Per-session token required in a header on every POST and PATCH, on top of SameSite=Strict |
| **Brute force** | Lockout after 5 failures for 15 minutes; nginx limits sign-in to 10 a minute per IP; one generic error message; a dummy hash is checked for unknown accounts so timing doesn't reveal which accounts exist |
| **Passwords** | At least 12 characters, no composition rules, common passwords and the email name blocked (NIST SP 800-63B). Admin-set passwords are temporary and must be changed at first sign-in. |
| **Authorization** | Every `/api/v1` route needs a session with a current password. Admin-only: publish, retry, users, audit. Checked in the API on every request (the UI only hides controls). An admin can't remove their own admin access, and the last admin can't be removed. |
| **Personal data** | Student names, emails and numbers are masked for analysts; full details are for admins, and each view is written to the audit log |
| **Audit** | Sign-ins, failures, lockouts, password and user changes, roster views: who, when, IP, request ID |
| **Transport and browser** | CSP (scripts only from the app's own origin, no framing), nosniff, frame denial, referrer policy. `/metrics` isn't exposed through nginx. |
| **Secrets** | Only in `.env` (git-ignored). The DB password is URL-encoded into the connection string, and SIS token comparison is constant-time. Containers run as non-root. |
| **Injection** | Parameterized queries throughout; user `%` and `_` escaped in search patterns; request IDs validated before they are logged |

**Production next steps:**
- TLS termination with `SESSION_COOKIE_SECURE=true`
- SSO via the institution's identity provider (OIDC), keeping local accounts for break-glass access
- a secrets manager instead of `.env`
- breached-password checks
- MFA for admins

## 6. Scalability strategy

The current design comfortably handles the supplied data (about 16k rows) and a department's worth of users.

**Data volume ×100 to ×10,000** (millions of enrollments, many years):
- **Partition** `core.enrollments`, `student_activity`, `integration.events` and `raw.source_row` by term or month.
- **Retention:** keep `raw` for N batches, then archive to object storage.
- **Incremental loads:** CDC or changed-since extracts from the SIS instead of full workbooks. The upsert-on-key loader already supports this, since unchanged rows aren't rewritten.
- **Views:** refresh `CONCURRENTLY` (unique indexes already exist), or replace them with incrementally maintained summary tables updated per batch.
- **Processing:** move the ETL to Spark, or to dbt on a warehouse, when a single node's memory becomes the limit. The spec-driven validation maps directly onto either.

**Users ×100:**
- Run the API stateless behind a load balancer (sessions are in the database).
- Add read replicas for reporting queries, and PgBouncer for connections.
- Cache trend and forecast responses (Redis or HTTP caching): they change only per load or forecast run.
- Serve the static frontend from a CDN.

**Integration volume:**
- More workers: `SKIP LOCKED` already lets them share the outbox safely.
- At very high volume, move delivery to Kafka or SQS, with the outbox feeding the topic (outbox relay pattern) so transactional guarantees remain.
- Add a per-target circuit breaker.

**Forecasting:**
- Run as a scheduled job with a model registry and stored backtests.
- With richer history, add hierarchical or time-series models as further candidates; the backtest-selection framework stays.

**Operations:** Kubernetes with Helm; managed Postgres with point-in-time recovery; centralized logs (Loki or ELK) and Prometheus with Grafana and alerting.

## 7. Monitoring and logging

- **Logs:** structured JSON logs to stdout with the request ID on every line, carried from nginx through the API, outbox and worker to the SIS.
- **Metrics:** Prometheus metrics for request rate and latency per route, plus database-derived state (ETL freshness, data quality, outbox backlog and age, attempt outcomes, forecast accuracy, auth activity).
- **Prometheus and Grafana** run in an opt-in Compose profile, so the core stack stays light. Both bind to localhost; Grafana has sign-up and anonymous access off.
- **Alerts:** 15 rules, grouped by area and severity (critical: act now; warning: act today; info: worth knowing):

| Group | Alerts |
|---|---|
| Availability | `EnrollmentApiDown`, `EnrollmentDatabaseUnreachable`, `EnrollmentApiHighErrorRate` (>5% 5xx), `EnrollmentApiSlow` (p95 > 1 s) |
| Data pipeline | `EtlLastLoadFailed`, `EtlStale` (>24 h), `EtlNeverSucceeded`, `EtlRowsRejected` |
| Integration | `SisDeliveryBacklogOld` (>15 min), `SisDeliveriesFailed`, `SisRetriesElevated` |
| Forecast | `ForecastStale` (>7 days), `ForecastAccuracyDegraded` (WAPE > 30%) |
| Security | `FailedSignInsSpike` (>50 in 24 h), `AccountsLocked` |

- **`for:` durations are short** so alerts can be shown live; production would lengthen them to avoid noise.
- **Why these alerts:** they are based on outcomes people care about (stale data, stuck deliveries, errors users see) rather than causes such as CPU use.
- **Dashboard as code:** the dashboard is generated JSON, kept in the repo, and provisioned read-only, so it can't drift from version control.
- **Health and readiness:** `/health` and `/ready` endpoints gate Compose start-up.
- **Ops page:** shows the same snapshot for people.

See [RUNBOOK.md](RUNBOOK.md) for using these to troubleshoot.

## 8. Testing approach

| Level | What | Where |
|---|---|---|
| Unit (no database) | Every validation check and quality rule; the pipeline on the real workbook (known issue counts); the forecast models, backtest selection and no-leakage guarantee; retry classification and backoff; password policy; masking; API error shape, request IDs, sign-in requirement; metrics output | `backend/tests/unit` |
| Database | Idempotent reload and full rollback on failure. Every API area: search, history, drill-down, trends, forecast. Outbox and worker with a scripted SIS (retry→success, exhaustion, no retry on 409). Auth: generic errors, cookie flags, CSRF, lockout, forced password change, logout, role checks, masking and audit, user lifecycle. | `backend/tests/integration` |
| End to end | During development: real Postgres, worker and mock SIS under injected failures, timeouts and payload conflicts; then the demo script in the README | manual, recorded in `docs/ai/DEVELOPMENT_LOG.md` |
| CI | ruff, mypy (advisory), unit tests, migrations, load, forecast, second-load no-op check, database tests, frontend type check and build, Docker builds | `.github/workflows/ci.yml` |

**Not yet covered:**
- frontend unit tests and a browser smoke test (Playwright)
- load tests
- mypy is advisory in CI until it has been run clean with every library's type stubs installed

## 9. Known limitations

- **Hand-written frontend API types:** they mirror the Pydantic schemas; generating them from `/api/openapi.json` would remove drift risk.
- **No Alertmanager:** alerts are visible in Prometheus and on the Grafana dashboard, but not sent anywhere. Production would add Alertmanager routing to email, Slack or on-call paging, with grouping and silences.
- **Long-term storage:** Prometheus keeps 15 days locally; long-term storage would use remote write (Thanos, Mimir).
- **Synchronous forecast runs:** they take well under a second here; at scale they would become a queued job.
- **Synthetic data:** the forecast conclusions are about this dataset.
