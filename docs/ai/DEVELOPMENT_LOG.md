# AI-assisted development log

What the AI produced in each phase, how it was checked, and the architecture and debugging help it gave. The reasoning behind each design decision is in [`docs/PROGRESS.md`](../PROGRESS.md).

---

## Phase 0: analysis (before any code)

**AI work:**
- Read `assignment.docx`.
- Profiled all 10 sheets: row counts, types, allowed values, and how the sheets relate.
- Checked uniqueness and foreign keys between sheets.
- Measured candidate data-quality problems.

**Findings that changed the design:**

| Finding | Design consequence |
|---|---|
| Only 6 terms (4 closed, 1 active, 1 planning); no course offered in all 6; 16 courses offered only once | Forecasting must pool across courses and be backtested. A model per course has too little to learn from. |
| 887 grades on unfinished terms, 11 over-capacity sections, 16 duplicate section codes per term, grades that contradict scores | The ETL flags and records problems instead of dropping rows. Only unambiguous problems are corrected. |
| `Integration_Events` has idempotency keys, attempt numbers and a ~5% failure rate | The simulated integration copies this shape: one row per attempt, retries, idempotency. |
| The waitlist is a distinct enrollment status | Demand = seats taken + waitlisted. Otherwise demand is capped at capacity. |

## Phase 1: Day 1 morning (data foundation)

**Generated:**
- `docker-compose.yml` (db → migrate → etl)
- `Makefile`, `.env.example`, backend `Dockerfile`
- Settings and structured JSON logging
- Migration `0001` (5 schemas, constraints, indexes, outbox, forecast tables)
- ETL modules: `spec`, `extract`, `validate`, `transform`, `quality`, `pipeline`, `load`, `run`
- 20 unit tests and 2 database tests

**How it was checked in the AI sandbox** (no Docker, no package installs):
- A real PostgreSQL 16 was started locally.
- The migration was run up, down and up again.
- The full ETL was run twice against Postgres, through a minimal stand-in for the psycopg driver written for the purpose (not part of the repo):
  - 1st run: 15,930 rows inserted
  - 2nd run: 0 inserted, 0 updated
  - one value edited, then reloaded: exactly 1 update
  - a failure forced mid-load: everything rolled back

**Checked by me:** `make up`, `make test` (20 passed), `make test-db` (2 passed) on WSL2 with Docker.

## Phase 2: Day 1 afternoon (API and UI)

**Generated:**
- Migration `0002`: 4 materialized views and `analytics.refresh_all()`
- FastAPI app: middleware, error handling, data layer, routes
- React app: search, course and program pages; chart, figure and loading/error components
- nginx config, web `Dockerfile`, Compose `api` and `web` services
- 6 API unit tests and 7 API database tests

**How it was checked in the AI sandbox:**
- Both migrations run up, down and up against Postgres.
- Every data-layer query run against the loaded database, including search edge cases: typos, multi-word queries, `%` and `_` in input, empty input.
- Chart colors checked with the color-vision validator in light and dark mode.
- All TypeScript files parsed with esbuild. A full type check wasn't possible because React type definitions weren't available offline.

**Checked by me:** `make up` built and started all services, and the app works in the browser.

## Phase 3: Day 2 morning (drill-down, trends, forecast)

**Analysis first.** Before choosing a forecasting method, the AI measured what drives course demand in the data:

| Measurement | Result |
|---|---|
| Correlation of demand with the number of sections | **0.90** |
| Correlation of a section's demand with its capacity | 0.04 |
| A course's demand per section vs its previous offering | −0.11 (no persistence) |
| Demand per section | 18.8 ± 4.1, with no real season, level or department effects |

On that evidence the AI proposed **testing** course-history models against a pooled per-section rate, rather than assuming either one. The backtest settles it.

**Generated:**
- `app/forecast/`:
  - 5 candidate models: pooled rate, seasonal pooled rate, course rate shrunk toward the pooled rate (empirical Bayes), course mean, and a naive last-same-season baseline
  - a rolling-origin backtest that selects the model by WAPE
  - an empirical 80% interval
  - recommended sections and risk flags
  - saving runs to the database, and a CLI that Compose runs after every load
- API: section drill-down, institution and department trends, forecast run/list/latest, and each course's forecast.
- UI: section page, trends page (department sparklines), forecast page (model comparison, range bars, risk filter); sections linked from the course page; a forecast tile on the course page.
- 8 forecast unit tests (including that registrations in the target term never feed the model) and 4 new API database tests.

**Backtest result on the real data:**

| Model | WAPE (weighted absolute % error) |
|---|---:|
| Pooled rate (selected) | **16.6%** |
| Naive last same season | 37.6% |
| Course mean | 36.4% |

- The shrinkage model collapsed to the pooled rate, which confirms courses don't genuinely differ.
- The 80% interval covered 79.8% of backtest actuals.
- Sanity check: forecasting Fall 2026 gives 626 against 628 already registered.

**Checked in the sandbox:**
- every new SQL query against Postgres
- forecast persistence (a run saved and read back; closed target terms rejected)
- unit tests: 28 passed
- all TypeScript files parsed with esbuild

## Phase 4: Day 2 afternoon (integration with an external system)

**Generated:**
- **`mock-sis/`:** a separate service built only on the Python standard library, with its own image and its own SQLite storage. It has:
  - bearer-token authentication
  - a required `Idempotency-Key`: the same key with the same body replays the stored response; the same key with a different body returns 409
  - failures injected at the dataset's rate and status codes (429 and 503 with Retry-After, 500, 502, 504)
  - "slow success": the plan is stored but the reply arrives after the caller's timeout
  - a runtime admin endpoint for demos (`make sis-failures`, `make sis-timeouts`, `make sis-healthy`)
- **Migration `0003`:** lease, max attempts, delivery time and external reference on the outbox.
- **`app/integration/`:**
  - the retry policy (retryable vs permanent errors; exponential backoff with jitter that honors Retry-After)
  - a standard-library SIS client
  - outbox functions (publish once per forecast run, retry a failed delivery, attempt log, summary)
  - the worker: claims rows with `FOR UPDATE SKIP LOCKED` under a lease, writes one `integration.events` row per attempt, stops gracefully on SIGTERM
- **API:**
  - publish a forecast (202 when queued, 200 if it was already queued)
  - publication status for a forecast
  - outbox list and retry
  - attempt log and summary
- **UI:** a "Publish to SIS" panel with live status on the Forecast page, and an Integrations page (outcome summary next to the dataset's history, live deliveries with Retry, filterable attempt log with request IDs).
- **Tests:** 18 policy and payload unit tests; 4 database tests that drive the worker with a scripted SIS (rows are pre-leased so the running worker container can't interfere).

**Verified end to end in the sandbox** (real Postgres, the real worker code, the real mock SIS):

| Scenario | Result |
|---|---|
| 50% injected failures, 3 publications plus a duplicate publish | All delivered; the duplicate created no second row |
| Total outage | Failed after 3 attempts; a manual retry after recovery delivered it on attempt 4; retrying a delivered item is refused |
| SIS stores the plan but replies after our 1 s timeout | Attempt 1 recorded as RETRYING (timeout), attempt 2 got the stored result back (HTTP 200); delivered once |
| Same key, different payload | 409, failed immediately, no retries |
| Duplicates at the SIS | 6 plans stored under 6 distinct keys |

## Phase 5: Day 3 (authentication, authorization, personal data)

**My instruction:** "Make the login and authentication be an actual webpage with database and passwords and user creation. Not just jwt."

The AI's design, and why:

| Decision | Why |
|---|---|
| **Server-side sessions** in `auth.sessions`; the browser holds a random 256-bit token in an HttpOnly, SameSite=Strict cookie, and the database stores only its SHA-256 | Logout, deactivation and password changes revoke access immediately (a stateless JWT can't be revoked before it expires). A database leak doesn't expose usable tokens. |
| **scrypt** password hashing (Python standard library), with a self-describing format so hashes are upgraded at the next login | Memory-hard and OWASP-recommended; no native dependency, so it could be tested in the sandbox |
| **CSRF token per session**, required on every POST and PATCH | Stops other sites from making a signed-in browser change things |
| **Lockout** after 5 failures for 15 minutes, plus an nginx limit of 10 sign-ins per minute per IP; one generic error message; a dummy hash checked for unknown accounts | Slows password guessing without revealing which emails exist, either by message or by timing |
| **Idle (30 min) and absolute (8 h) session expiry** | Limits the damage from an unattended or stolen session |
| **Temporary passwords**: the bootstrap admin, new users and reset passwords must be changed at first sign-in, and the API enforces it | An admin never knows a user's real password |
| **Length-first password policy** (minimum 12, no composition rules, block common passwords and the email name) | Follows NIST SP 800-63B |
| **Roles: admin and analyst.** Only admins publish to the SIS, retry deliveries, manage users and read the security log | Least privilege |
| **Student roster:** masked for analysts; full for admins, and every admin view is written to the audit log | Personal data shown only to those who need it, and every view is accountable |
| **Audit log** of sign-ins, failures, lockouts, password changes, user changes and personal-data views | Supports security review and troubleshooting |
| **Content-Security-Policy and security headers** in nginx | Limits the impact of any script-injection bug |
| **Admin safeguards:** you can't remove your own admin access, and the last active admin can't be removed | Prevents locking everyone out |

**Generated:**
- migration `0004` (`auth` schema)
- `app/auth/` (passwords, service, bootstrap)
- `app/api/auth.py` (sign-in, sign-out, current user, change password; user admin; audit; route guards)
- `app/api/privacy.py`, and the roster endpoint
- the API protected at router level
- React: session context, sign-in page, forced and voluntary password change, account page, Users page (create, role, activate/deactivate, reset, security log), user menu, admin-only controls, roster on the section page
- tests: 2 new unit tests; 10 new database tests (generic errors, cookie flags, CSRF, lockout, forced change, sign-out, role checks, masking and audit, user lifecycle); test users are deleted afterwards

**Verified in the sandbox against Postgres:**
- migration 0004 up, down and up
- hashing takes about 70 ms
- policy rejections work
- lockout and the counter reset after the lock expires
- unknown email and wrong password give the same result
- idle expiry
- password change keeps the current session and revokes the others
- deactivation revokes sessions
- self-demotion is blocked
- reset forces a change
- sign-out
- raw tokens are never stored
- the audit trail is complete

The frontend was checked with esbuild and with a partial TypeScript check against library stand-ins.

## Phase 6: Day 3 (operations, CI, documentation)

**Generated:**
- `app/ops.py`: one set of operational queries shared by the Ops page and the metrics, so people and alerts see the same numbers
- `app/metrics.py`: Prometheus metrics (request count and latency per route template; ETL freshness, data quality, outbox backlog, attempt outcomes, forecast WAPE and auth activity read from the database at scrape time; reports `db_up=0` instead of erroring)
- Ops API and Ops page
- `app/auth/cli.py` and `make reset-password` for recovery when no admin can sign in
- `.github/workflows/ci.yml`: lint, type check, unit tests, then migrate, load, forecast, a second-load no-op check and database tests against a Postgres service; frontend build; image builds
- `README.md`, `docs/ARCHITECTURE.md` (6 Mermaid diagrams, all rendered to check them), `docs/DECISIONS.md` (including scalability, security, monitoring and testing), `docs/RUNBOOK.md`

**Checked in the sandbox:**
- `ruff` clean on the backend and mock SIS. This took raising line-length from 110 to 120 (63 of 65 findings were long lines), fixing the other two, plus later findings in new code.
- `mypy` clean, but only with the libraries untyped because they aren't installed here, so CI runs it as advisory.
- The Ops queries, run against Postgres.
- Diagrams rendered with mmdc and inspected.

## Phase 7: monitoring stack (after the 3-day build)

**My instruction:** add back item 1 of the scope cut for the 3-day plan: Prometheus and Grafana in Compose, with alert rules.

**Generated:**
- `ops/prometheus/prometheus.yml`: scrapes the API every 15 s.
- `ops/prometheus/alerts.yml`: 15 rules in five groups (availability, data pipeline, integration, forecast, security), each with a severity and a summary, most with a runbook link.
- `ops/grafana/`: data source and dashboard provisioning, plus a 19-panel dashboard generated from a script (headline stats; API rate, latency and error ratio by route; firing alerts; outbox and attempt outcomes; data-quality findings; sign-in activity).
- Compose: `prometheus` and `grafana` in an opt-in `monitoring` profile, published on 127.0.0.1 only, with Grafana sign-up and anonymous access off.
- Makefile: `make monitoring`, `monitoring-down`, `monitoring-reload`; `down` and `reset` now include the profile.
- CI: `promtool check config` validates the config and every alert expression; the dashboard JSON is parsed.
- Docs: README, ARCHITECTURE (diagram), DECISIONS §7 and §9, and a RUNBOOK table with the first action for each alert.

**Checked in the sandbox:**
- every YAML and JSON file parses
- every metric used by the alert rules and dashboard panels exists in the exporter (15 used, none missing)
- the dashboard grid has no overlapping panels
- the architecture diagram re-renders

PromQL validation was left to CI, because `promtool` isn't available offline.

**Design choices the AI made:**
- **Opt-in profile:** the core demo stays fast to start.
- **`--no-deps` on `make monitoring`:** without it, Compose would re-run the migrate, load and forecast chain just to start Prometheus.
- **Short `for:` durations:** chosen so alerts can be shown live; production would lengthen them (stated in DECISIONS).
- **No Alertmanager:** alerts are visible but not routed anywhere; listed as a known limitation.

---

## Architecture help

| Topic | What the AI proposed | Why I kept it |
|---|---|---|
| Schema layering | `raw` / `etl` / `core` / `analytics` / `integration` | Lineage, an audit trail, and a clean boundary between what was received and what is trusted |
| Spec-driven ETL | One declarative table spec drives extraction, validation and loading | No drift between rules and loader; one edit per new column |
| Idempotent load | `COPY` into a temp table, upsert on the primary key, only rewrite changed rows, one transaction, advisory lock | Safe to re-run and to schedule; failures leave no trace |
| Metric definitions in SQL views | Seats taken, demand, fill rate and drop rate defined once in migration `0002` | Every screen and the forecast use the same numbers |
| Typo-tolerant search | Trigram word-similarity per word, every word must match, `LIKE` input escaped | Usable search without adding a search engine; index-backed |
| Request tracing | nginx assigns `X-Request-ID`; the API binds it to every log line and every error body | One ID traces a click across services, which helps live troubleshooting in the review |
| Integration (planned for Day 2) | Transactional outbox, worker with backoff, idempotency keys, one log row per attempt | Mirrors the dataset's `Integration_Events`; user requests never wait on the external system |

## Debugging help

| Problem | Diagnosis | Fix |
|---|---|---|
| `migrate` exited 1 on first `make up` | The password contained characters that break the database URL; Postgres also keeps the first password it was created with | Use a letters-and-digits password, then `make reset` |
| Terminal appeared frozen after `make up` | `docker compose logs -f` keeps following logs after the one-shot containers exit | `make up` now uses `docker compose wait etl` and prints the logs once |
| `PytestCacheWarning: Permission denied` | Containers run as a non-root user that can't write to `/app` | pytest cache disabled (`-p no:cacheprovider`) |
| `.env` appeared in a delivered zip | The Makefile had a rule named `.env` alongside `-include .env`, so make created the file even on a dry run | Rule renamed to `env-file`; zips built with exclusions and an abort check |
| `*:Zone.Identifier` files in `git status` | Windows marks files copied into WSL through Explorer | Deleted, added to `.gitignore`, unzip inside WSL instead |
| Issues the AI caught in its own output before delivery | See [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md), section B | – |
