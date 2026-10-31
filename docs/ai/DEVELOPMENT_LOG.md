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

## Phase 8: browser smoke test (after the 3-day build)

**My instruction:** add back item 2 of the scope cut: a Playwright end-to-end test of the demo path, run in CI.

**Generated:**
- `e2e/`: Playwright 1.47.2 config and 6 serial tests in Chromium: sign-in required and wrong password refused; fuzzy search, course page and section drill-down with an unmasked roster; trends and ops; run a forecast, publish it, wait for SIS delivery and its attempt log; analyst masking, no publish button and no user admin; sign-out ends the session.
- `e2e/Dockerfile`: the official Playwright image (browsers preinstalled), run as its unprivileged user, so no local Node or browsers are needed.
- Backend: `set_password()` in the auth service, and an `ensure-user` CLI command that creates or updates an account with a ready-to-use password (`--ready`) or a temporary one.
- Compose: an `e2e` service in an opt-in profile, on the compose network, writing to `e2e/results`.
- Makefile: `make e2e` generates a random password, (re)creates `e2e-admin` and `e2e-analyst` with it, and runs the suite.
- CI: an `e2e` job starts the stack with `SIS_FAILURE_RATE=0`, waits for `/ready`, runs `make e2e`, and on failure prints service logs and uploads the report, traces, screenshots and videos.
- Docs: README commands and layout, DECISIONS §8 and §9, RUNBOOK.

**Checked in the sandbox:**
- `ensure-user` against Postgres: password set, not marked temporary, failed-login counter cleared, old sessions revoked; `reset-password` still sets a temporary one
- `playwright test --list` loads the config and lists all 6 tests (with the locally installed Playwright)
- the spec type-checks with `tsc --strict`
- every heading, label, region and message the tests look for exists in the frontend source

The suite itself was not run here (no Docker daemon); the CI job is its first real run.

**Design choices the AI made:**
- **One sign-in per role:** nginx allows a burst of 5 sign-ins per minute, so later tests copy the session cookie instead of signing in again.
- **Dedicated accounts with a fresh random password each run:** the suite never needs the bootstrap admin's password, and nothing secret is stored.
- **`SIS_FAILURE_RATE=0` in CI:** the publish test checks the happy path deterministically; retries and failures are covered by the database tests.
- **Serial tests:** later tests depend on state from earlier ones (a section link, a fresh forecast run).

---

## Phase 9: generated API types and blocking mypy (after the 3-day build)

**My instruction:** add back items 3 and 4 of the scope cut: generate the frontend's API types instead of writing them by hand, and make mypy blocking in CI.

**Generated:**
- `backend/app/api/typescript.py`: converts the Pydantic models to TypeScript through Pydantic's JSON schema (the same schema FastAPI publishes). Named unions for the Literal aliases (`TermStatus`, `RiskFlag`, `OutboxStatus`, `RunStatus`, `Role`), JSDoc from docstrings and field descriptions, `--check` mode for CI.
- `web/src/api/schema.gen.ts` (generated, committed); `types.ts` now only re-exports it and adds two client-only names.
- Contract tightened so the generated types are as precise as the hand-written ones: typed models for the forecast backtest and the three Ops endpoints (previously untyped dicts), `TermStatus` instead of `str` for every term status, auth models moved into `schemas.py`, and a `Schema` base whose response fields are always required.
- Tests: a database test that the three Ops endpoints return payloads matching their new models; converter cases, the required/optional rule per direction, a guard that response models use the `Schema` base, the committed file is current, every OpenAPI schema is exported.
- mypy: strict settings and the Pydantic plugin in `pyproject.toml`, `types-openpyxl` added, `continue-on-error` removed from CI, `make lint` runs ruff, mypy and the drift check.
- Docs: README, DECISIONS §1, §8 and §9, RUNBOOK.

**Checked in the sandbox:**
- the frontend type-checks against the generated types (with stand-in declarations for React and the other libraries)
- a canary confirmed the checker really sees the generated types
- the new response models validate every real payload from the local Postgres: Ops summary, the recent load batches, 501 data-quality samples, all 7 succeeded forecast runs
- mypy passes with strict settings and the Pydantic plugin for the libraries installed here
- generator tests pass; ruff passes

FastAPI, SQLAlchemy, structlog, prometheus-client and pandas-stubs could not be installed here, so mypy's first run with all library types is `make lint` or CI.

**Design choices the AI made:**
- **Generate from the models, not from a running server:** same schema as OpenAPI, no Node step in the backend job, works offline; a test ties it back to the OpenAPI document.
- **Committed generated file plus a drift check:** the frontend build never depends on the backend being up, and reviewers see contract changes in the diff.
- **`warn_return_any` off:** database rows and pandas scalars are `Any` by nature; turning it on would mean casts everywhere without catching real bugs.

---

## Phase 10: LMS sync, frontend tests, load test (after the 3-day build)

**My instruction:** add back items 5 to 7 of the scope cut.

**Generated: item 5, inbound sync from an LMS**
- `mock-lms/`: a second external system (standard library only). It reads its own copy of the roster from the workbook (a minimal `.xlsx` reader), records new activity for students in Active-term sections every few seconds, and serves a cursor-paginated feed. It injects 5xx, 429 with Retry-After, repeated events and bad events (unknown student, section or activity type), all changeable at runtime; `/admin/burst` adds a backlog.
- Migration `0005`: `source`, `external_id` and `received_at` on `core.student_activity`, a separate id range for LMS rows enforced by check constraints, `integration.sync_state` (cursor and health) and `integration.inbound_rejects`.
- `app/integration/lms_sync.py`: maps LMS identifiers to ours, validates, stores the page and moves the cursor in one transaction, rejects bad events with a reason, backs off with the SIS worker's policy, logs each page in `integration.events`, and runs under an advisory lock. Runs as its own `lms-sync` service; `make lms-sync` and an admin **Sync now** run it on demand.
- ETL: workbook activity rows are tagged `source = 'dataset'` and their ids validated below the LMS range.
- API: `GET /integrations/lms`, `POST /integrations/lms/sync` (admin, audited); the Ops snapshot gained an `lms` section.
- UI: an *LMS activity sync* panel on Integrations (health tiles, latest rejects, Sync now), a *System* column in the attempt log, an LMS tile on Ops.
- Monitoring: 3 metrics, 3 alert rules (`LmsSyncStale`, `LmsSyncFailing`, `LmsRejectsHigh`), an *LMS activity sync* row on the dashboard.
- Tests: unit tests for mapping and every reject reason; database tests with a scripted LMS that park the real sync service and restore its state afterwards.

**Generated: item 6, frontend tests**
- Vitest, Testing Library and jsdom; tests for the formatting helpers, the sync-result text, the API client, badges, stat tiles, the auth provider (including a regression test for the sign-out bug the e2e test found) and the sign-in page.
- `make web-test` runs them in Docker (a `test` stage in `web/Dockerfile`); CI runs `npm test` before the build.

**Generated: item 7, load test**
- `load/api.js` (k6): the read path through nginx, one shared session, think time, thresholds on error rate and per-endpoint p95, and a compact per-endpoint summary without external k6 libraries.
- `make load` creates `load-analyst@example.edu` with a fresh random password and runs k6 in Docker on the compose network; CI runs a 20-second version with looser limits after the browser test.

**Checked in the sandbox:**
- the mock LMS's roster reader against pandas: the same 205 active enrollments
- migration 0005 up, down and up on the local Postgres, with the 8,000 workbook rows untouched
- the sync against the mock LMS running locally: a 450-event backlog in 3 pages, rejects by reason, repeats counted as duplicates, 503/500/429 back off on the same cursor (Retry-After honored) and recover, a held lock returns *busy*, a crash after the insert keeps nothing from the page, the id-range check rejects a bad row
- the new database tests, run through the local stand-in: all pass and leave nothing behind
- the new response models against the real payloads; regenerated TypeScript types; the frontend type-checks
- the pure frontend tests (21) with a small local runner; the component tests type-check but could only run with real Vitest
- the k6 script's options and summary with stand-ins for the k6 modules
- every metric used by the new alerts and panels exists; no dashboard panels overlap; all 7 architecture diagrams render
- ruff and mypy pass

Not run here: Docker builds, the services together, Vitest itself, k6 itself.

**Design choices the AI made:**
- **Pull, not webhooks:** the most common LMS integration shape, and it shows paging, cursors and backoff; webhooks are noted as the next step with this pull kept for reconciliation.
- **LMS identifiers, not ours, in the feed:** makes the mapping and quarantine real instead of trivially passing ids through.
- **The load test signs in once:** the nginx sign-in limit would otherwise dominate the results.
- **Component tests mock the API module, not `fetch`,** except the session-expiry test, which uses the real request function to cover the path from a 401 to the sign-in page.

---

## Phase 11: API keys for programmatic access

**My instruction:** let scripts request data from the API instead of the GUI. I chose API keys, with personal data handled as in the GUI.

**Generated:**
- Migration `0006`: `auth.api_keys`: owner, name, public prefix, SHA-256 of the key, scope, mandatory expiry (≤ 366 days, enforced by a check), last use (time and IP), revocation with a reason.
- `app/auth/api_keys.py`: key generation (`eik_` + 8-character prefix + 43-character secret), create (at most 20 active per user), list, revoke (owner, or any key for admins; other users' keys look like 404), resolve (usage written at most once a minute).
- Guards (`app/api/auth.py`): one `authenticate` dependency accepts a browser session or a Bearer key. An Authorization header always wins, so a bad key is 401, never a fallback to the cookie. Read keys may only GET. Keys need the owner to be active with a current password. Key, user and audit administration, `/auth/me` and sign-out are session-only. A new `/auth/whoami` works with both. The OpenAPI document declares the scheme, so `/api/docs` has an *Authorize* button.
- Deactivating a user and an admin's password reset revoke the user's keys.
- nginx: 20 requests a second per key (bursts of 40), keyed by the public prefix; requests without a key aren't counted. CI now validates the nginx config with `nginx -t`.
- UI: an *API keys* panel on Account (create with name, scope and expiry; the key shown once with Copy; list by prefix with last use and status; revoke; admins can view everyone's).
- Ops: active keys in the snapshot and as a metric.
- Tests: guard unit tests (identity, scope, malformed keys, session-only routes, OpenAPI scheme, key format); database tests (shown once, scopes, owner's role and masking, session-only areas, no cookie fallback, revocation by owner and admin, deactivation and reset, validation, audit); component tests for the panel.
- Docs: a README section with curl and Python examples, DECISIONS §5, RUNBOOK (leaked key, 429s), ARCHITECTURE (ER diagram), OVERVIEW.

**Checked in the sandbox:**
- migration 0006 up, down and up on the local Postgres
- the key service against it: the format, only the hash stored, resolve and last use, wrong and malformed keys, validation, expiry, the other-user protection, owner revocation, deactivation and reset revoking keys (and reactivation not reviving them), the 20-key limit, the admin listing, audit entries, the response model, the Ops count
- ruff, mypy, regenerated TypeScript types, the frontend type check, all diagrams render

Not run here: the FastAPI guards and endpoints, the nginx config, the component tests.

**Design choices the AI made:**
- **Keys, not OAuth:** right for personal scripts and BI tools; OAuth client credentials through the institution's identity provider are the production step for service-to-service access.
- **Session-only administration:** a leaked key can read what its owner can, but can't mint more keys, change accounts or erase its tracks.
- **Prefix-keyed rate limit:** limits per key without putting secrets into nginx memory.

---

## Phase 12: monitoring as checked code

**My instruction:** commit the dashboard generator, and add the metric check the overview had claimed.

**Generated:**
- `ops/grafana/make_dashboard.py`: the generator, moved from the AI's workspace into the repository, with `--check` and `--stdout` modes; `make dashboard` regenerates the JSON. It now also plots active API keys, the one exported metric nothing used.
- `ops/check_metrics.py`: every metric used by an alert expression or a panel query must be exported by `backend/app/metrics.py` (allowing Prometheus's `_total`, `_bucket` and similar suffixes); it also lists exported metrics that nothing uses. Standard library only.
- `make lint` and CI run both checks; CI's ruff run now covers `mock-lms/` and `ops/`.
- Docs: README, DECISIONS §7, OVERVIEW §10 (the corrected CI claim, and a section on how Prometheus and Grafana fit in and how to extend them).

**Checked in the sandbox:**
- the moved generator reproduces the committed JSON byte for byte before the new line was added
- the metric check passes on the repository and fails, naming the alert, when a metric in a rule is renamed
- its first version missed metrics declared in a table the collector loops over (the sign-in gauges); it now reads every quoted metric name
- ruff passes

---

## Phase 13: documentation audit

**My instruction:** check the Markdown files for claims that are overstated or out of line with the code.

**How the AI checked:** every number and behavioral claim in the README, OVERVIEW, ARCHITECTURE, DECISIONS, RUNBOOK and AI_USAGE was traced to the code or configuration, and the data figures were recomputed:
- from the local Postgres: fill rates, over- and under-filled sections, grade/score mismatch, activity outside term, view indexes, row counts per sheet
- from the forecast engine on the real data: correlations, demand per section, course history, backtest WAPEs, interval coverage, the Fall 2026 check

Confirmed as written: the forecasting figures (16.6% / 36.4% / 37.6% WAPE, 79.8% coverage, 626 vs 628, correlations 0.90 / 0.04 / −0.11, 19 ± 4 per section, no course in all 6 terms, 16 once), the data-quality shares (77.8%, 90.2%), 11 and 44 of 240 sections, about 16,000 rows in 10 sheets, the security parameters, the search behavior, the alert and panel counts, the test counts, the mock systems' behavior.

Corrected: items 35 to 42 in [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md), including one code fix (user ids in the access log).

Not re-checked: the dated records (PROGRESS.md and the earlier phases of this log), which describe the project as it was at the time.

---

## Phase 14: Azure landing zone and plain-language assistant

**My instruction:** add two Azure integrations: object storage as the data landing zone, and plain-language questions and summaries. My choices when asked: build it to work without Azure access yet (Azurite for storage; the assistant off until `AZURE_OPENAI_*` is set; tests use a scripted model); Event Grid-style events on a Storage Queue, plus a periodic scan; an admin upload page; three AI features (ask a question, forecast summary, load summary).

**What was built:**
- **Landing zone** (`app/ingest/`, migration `0007`): a `LandingStore` interface with an Azure SDK implementation (connection string or managed identity) and an in-memory one for tests; Event Grid *BlobCreated* messages (and CloudEvents) parsed and filtered to `incoming/*.xlsx`; the `ingest` service (queue, then a scan every 5 minutes); `etl.ingestions` keyed by blob name and ETag with a claim, duplicate detection by SHA-256, archive to `processed/` or `failed/`, retries and giving up after 5; a forecast and summaries after each load. `app/etl/run.py` gained `load_file()`, shared by `make etl` and the service. Upload API (`POST /ingestions`, admin) with extension, signature and size checks and audited uploads; Azurite in Compose.
- **Assistant** (`app/assistant/`): an Azure OpenAI REST client (standard library, one retry on 429/5xx, no sampling parameters); 9 read-only, aggregated tools; the tool loop (6 rounds), budget (30 an hour per user) and `ai.interactions` record; summaries from facts computed in SQL, stored on the forecast run and load batch. Endpoints for asking, history and summaries; 503 when not configured.
- **Frontend:** an **Ask** page (answers with their tools linked to pages, history, example questions), *In plain English* on the Forecast page, the load summary and **Data uploads** on the Ops page, all hidden or explained when not configured.
- **Monitoring:** four metrics, three alerts (`IngestionFailed`, `IngestionStuck`, `AssistantFailing`), a dashboard row (the dashboard now has 25 panels in five rows).
- **Tests:** 18 unit, 18 database and 6 frontend tests (see [`OVERVIEW.md`](../OVERVIEW.md#11-testing-approach)).

**How the AI checked it before delivery:**
- Migration 0007 up, down and up on the local Postgres.
- Every ingest path on the local Postgres with the in-memory store and the real workbook: the start-up workbook recognized as a duplicate, a repeated event loading once, a new file, the scan, an unreadable file moved to `failed/`, retries and giving up (from events and from the scan alone).
- The assistant against a local server standing in for Azure OpenAI: request path, `api-key` header, no sampling parameters, tool-call ids, no student emails or numbers in anything sent, no instructor in the section tool, every tool on real data, the round limit, a 401 recorded as failed, the budget, summaries stored.
- ruff, mypy (without the Pydantic plugin, which needs packages the sandbox lacks), the TypeScript compiler, the frontend helper tests, the dashboard and metric checks.

**Not verifiable in the sandbox (first run is `make up` and the test suite):** the Azure SDK calls against Azurite, the FastAPI endpoints (upload, ask, summaries), and the new React components at runtime.

Corrections it made to its own work: items 43 to 46 in [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md).

---

## Phase 15: uploads of one data type, versioning, production-scale sync

**My instruction:** let the uploader choose the type of data being uploaded and send a CSV or XLSX of just that type; keep versioning correct; explain what production-scale first-time and incoming sync would need.

**What was built:**
- `app/etl/sources.py`: what can be uploaded (the full workbook, or one of the ten data types), reading CSV (UTF-8 or Windows-1252, comma or semicolon) and XLSX (the matching sheet, or the only one), and forgiving sheet and column names with "closest found" suggestions. `read_workbook` now goes through it.
- One data type is validated against the stored data inside the load's transaction and lock (`Loader.load_partial`): parents and unique values checked against stored rows, ids owned by the running system refused, quality rules over the combined data, corrections to stored rows written, terms renumbered without breaking the unique sequence, rejections of untouched tables carried over so the latest batch describes the whole dataset.
- Versioning: batches record their scope (migration `0008`); the landing zone loads files in the order received (the claim waits for older pending files), skips only a file identical to the latest load, and fails waiting files whose blob was deleted so they can't block others.
- Upload API with `data_type`, `GET /ingestions/types` (formats, sheets, columns), CSV checks; nginx accepts uploads up to 30 MB on that route; the Ops page's type picker with the expected columns, a data-type column, and what each load contained; `make etl` / `make etl-dry` with `FILE=` and `TYPE=`.
- Docs: how one data type is loaded and versioned, and a production-scale data-sync section (bulk first load, CDC and other feeds, versions from the source, history, deletes, throughput, contracts).

**How the AI checked it:** migration 0008 up, down and up; the real loader against the local Postgres through the driver stand-in (an enrollments CSV: rows updated, a new row inserted, an orphan rejected, findings over the whole dataset matching the stored data, raw rows kept; a new earlier term renumbering every term; both restored afterwards); 12 landing-zone database tests and the assistant tests through the stand-ins; the new unit tests; ruff, mypy (without the Pydantic plugin), the TypeScript compiler and the frontend helper tests.

**Not verifiable in the sandbox:** the upload endpoints and the Ops page at runtime, nginx's new location (CI runs `nginx -t`), and Azurite.

Corrections it made to its own work: items 47 to 50 in [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md).

---

## Phase 16: explaining and exporting data-quality findings

**My instruction:** a short explanation under the *Data-quality rules* header, a visible expander beside each rule, and an Excel export of the records each rule identified.

**What was built:** the explanation (what rejected, corrected and flagged mean; counts are findings; most come from the synthetic data); a ▸ expander column that rotates when open, with an accessible label, next to the still-clickable rule code; a **Download .xlsx** button per rule. `GET /api/v1/ops/data-quality/{rule}/export` (`app/quality_export.py`) writes every finding of the rule in the latest load: what the rule saw at load time, then the record as stored now (or "no" for rejected rows), plus an About sheet. Student names, emails and numbers are masked for analysts as on the roster; admins' exports with student details are audited as `pii.quality_exported`, others as `ops.quality_exported`; values starting with `=` are written as text; times are UTC.

**How the AI checked it:** the export against the local Postgres for three rules (7,218 rows in 2.7 s, 586 KB), and for a student finding masked and unmasked, including a formula-like value; the cell helpers in a unit test; ruff, mypy and the TypeScript compiler. **Not verifiable here:** the endpoint through FastAPI and the button in a browser (database tests cover the endpoint).

---

## Phase 17: Operations naming, trends drill-down, load drill-down, rule logic

**My instruction:** rename Ops to Operations; drill into each department for course-wise trends and add a comparison with the same term's two-year average; show "Completed" instead of "succeeded" for loads and let a load be opened to see which records were rejected and why; stop flagging students who were waitlisted and then enrolled as duplicates, and check the other rules for similar logic problems.

**What was built:**
- *Operations* in the navigation, page title and docs.
- Trends: each comparison with the same season a year earlier **and** that season's average over the two previous years (`web/src/lib/trends.ts`); a department drill-down page (`/trends/departments/:id`, API `GET /trends/departments/{id}`) with the department's tiles and chart and every course's demand per term, both comparisons, fill rate and sections. Years a course didn't run are left out of its comparisons.
- Loads: status labels Completed / Failed / Running; ▸ on each load opens its counts per table, findings per rule, and every rejected row with its row number in the file, the reason and its values in the file (`GET /ops/loads/{id}`, `GET /ops/loads/{id}/findings`, `GET /ops/loads/{id}/export`). Rejections now record their file row number. The Excel export became one sheet per kind of record, with rejected rows as they were in the file.
- Rule logic, after checking each rule's findings in the data:
  - `DUPLICATE_COURSE_IN_TERM` counts only seats (Enrolled, Completed): 62 → 48. The 14 findings removed are 7 students: 2 waitlisted in one section and seated in another, 5 who dropped one section and took another.
  - `ACTIVITY_OUTSIDE_TERM` allows 14 days either side (course sites open early and close after grading): 7,218 → 7,013.
  - Cancelled sections are left out of `SECTION_OVER_CAPACITY`, `DUPLICATE_SECTION_CODE` and `INACTIVE_COURSE_SCHEDULED` (none in this dataset, so no change in counts).
  - Checked and kept: `ENROLLED_AFTER_TERM_END` (enrollment dates run up to 21 months after the term ends, median about 7 months: a real problem), `GRADE_ON_UNFINISHED_ENROLLMENT` (1,015 *Enrolled* rows with grades in closed terms, whose status was never set to Completed, and 171 *Waitlisted* rows with grades), `COMPLETED_IN_OPEN_TERM`, `SECTION_STATUS_CONFLICT` (59 sections still *Open* in closed terms), `WITHDRAWAL_GRADE_ON_COMPLETED`, `GRADE_SCORE_MISMATCH`.

**How the AI checked it:** the rule changes on the workbook (new counts above) and unit tests for each; a full reload and a one-type upload with three bad rows against the local Postgres, then the load detail, the rejected rows with their file rows and values, and the export; the department drill-down's sums against the department totals; the comparison helpers in tests; ruff, mypy, the TypeScript compiler.

---

## Phase 18: obvious links, drill-down breadcrumbs, paged logs

**My instruction:** make clickable links (sections, departments, …) obvious, show the links back during nested drill-downs, and keep the Integrations logs short with *load more* and *load all*.

**What was built:** link styling in page content (color, hover underline; a chevron on drill-down links; department badges link to that department's trends); `components/Trail.tsx` (`TrailPage`, `DrillLink`, `Breadcrumbs`), which carries the way the user came through the navigation state and shows it as a breadcrumb with links back, with a usual fallback when a page is opened directly; it replaces the old "← Search" link. `limit` and `offset` on the deliveries, attempts and LMS-reject endpoints (a new `GET /integrations/lms/rejects`), `lib/usePagedList.ts` and `components/LoadMore.tsx`: 20 rows first, **Load more**, **Load all** (in pages of 500), **Show fewer**, still live.

**How the AI checked it:** the paging helper and the breadcrumb component in tests, the TypeScript compiler, ruff and mypy; an e2e step now checks the breadcrumb on the section page. **Not verifiable here:** how it looks in a browser.

---

## Phase 19: a local language model with Ollama instead of Azure OpenAI

**My instruction:** Azure OpenAI isn't an option; use Ollama.

**What was built:**
- `app/assistant/llm.py`: one client for every provider, in the OpenAI chat-completions format: `ollama` (the default), `openai` (any OpenAI-compatible API) and `azure`. It sends the model name and a low temperature to Ollama and OpenAI-compatible servers, and normalizes tool arguments some servers return as objects. It gives Ollama-specific advice in errors (`make ai` when the server is down or the model missing). `unavailable_reason()` checks that Ollama answers and has the model (cached 30 s).
- Settings `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_TIMEOUT_S`, `LLM_TEMPERATURE`. Compose defaults to Ollama at `http://ollama:11434` with `qwen2.5:7b`.
- Compose services `ollama` (`ollama/ollama:0.23.4`, context 16,384, kept loaded for 30 minutes, bound to localhost) and `ollama-pull`, both in the `ai` profile, plus `docker-compose.gpu.yml`. `make ai` (`GPU=1`) and `make ai-down`.
- `/features` reports the provider and why the model isn't ready; the Ask page and the summaries say how to start it; the ingest service skips summaries while it isn't ready. Wording in the alert, dashboard and metric help is provider-neutral.

**How the AI checked it:** the client against a local stand-in server for each provider's request shape, the readiness check (server up, model present, server down), a missing model's 404, retries and errors; the assistant's database tests with a scripted model; ruff, mypy, the TypeScript compiler, the dashboard check. **Not verifiable here:** pulling the image and the model, and the quality of the local model's answers; the first real answers come from `make ai`.

## Phase 20: reviewer guide, the model warm-up, wording and stale tests

- A reviewer setup guide (a shared doc): prerequisites, accepting the repository invitation, clone, `.env`, `make up`, the URLs, signing in, the optional services, the checks, troubleshooting, clean-up.
- `make ai`'s warm-up hung: `ollama run` without a terminal reads its input to the end before sending the prompt. It now reads `/dev/null`, and a failed warm-up is a hint, not an error (8q).
- The Ask page says where answers come from (the enrollment database behind the pages, read-only, no student details) and lists the nine lookups (8r).
- Stale tests: a bare `Settings()` picks up Compose's `LLM_*`; a fake `make_chat` without the deadline; the landing-zone tests could call a running Ollama; a client test written before the readable 502/504 messages (8s, 8t).

**How the AI checked it:** the `ai` target's command with a dry run; the assistant unit and database tests with Compose-like settings.

## Phase 21: search totals, a program's courses, 20 more data-quality rules

- Search: every match counted per type by the same rule as the list, and the catalog's size; shown under the search box, on each tab and above the results (8u, 8w).
- `GET /api/v1/programs/{id}/courses` and a *Courses* section on the program page, drilling into the course with the program in the breadcrumb (8x).
- Data quality: a third severity, `info` (*for review*, migration `0009`), counted apart on the Operations page and listed last. Rules on who takes a course (another college; another level of study) (8v), and 17 rules from a check of the data for contradictions: enrollments against their term, student and history; sections against rooms and instructors; students against their program and courses; activity against its enrollment (8y). 37 rules in all.

**How the AI checked it:** about 40 candidate inconsistencies in SQL against the loaded workbook first, keeping only those that occur and refining the ones with innocent explanations (the data's first year, registration timing, asynchronous sections); every rule's count on the real workbook matched the SQL; migration 0009 up, down and up; a full load through the real loader into the local Postgres, the Operations summary, and Excel exports of a section, a student (masked) and an activity rule; the program courses query against the local data, with seats adding up to the program's enrollments; ruff, mypy and the TypeScript check; the search-summary tests. The component and browser tests (search counts, program courses) couldn't run in the AI's sandbox (no npm registry, no browser) and run in `make web-test` and `make e2e`.

## Phase 22: a section's findings, downloadable

- A section's data-quality findings export as .xlsx, per rule or all at once, from the section page; the page and the export share one filter (the section, its enrollments, its activity). *For review* findings are marked there too (8z).

**How the AI checked it:** the export against the local Postgres for the section with the most findings (112 findings over three sheets, the per-rule counts equal to the page's), one rule alone, and 404s for an unknown section and rule; ruff, mypy, the API types check and the TypeScript check.

## Phase 23: documentation audit

Every `.md` file checked against the code: rule counts and severities from `quality.py`, alerts and dashboard panels from `ops/`, migrations, the assistant's tools, the CI jobs from the workflow, test counts per file, and every relative link and anchor (all resolve). Fixed: the business-rule count in DECISIONS (17 → 37), for-review counts, the migration and panel counts, the CI description in TESTING.md, a CPU answer time that disagreed with the runbook, a limitation that said real model answers were never checked, and a status label (*Completed*, not "succeeded"). Added: data quality and a program's courses to the README's feature list, the shared exporter as a decision, the derived program courses and the rules' fixed thresholds as limitations. Corrections of the AI's own earlier text are items 51–53 in [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md).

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
