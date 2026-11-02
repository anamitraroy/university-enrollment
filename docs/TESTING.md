# Testing

Every test runs in Docker, so nothing needs installing beyond Docker and `make`. The same suites run in GitHub Actions on pushes to `main` and on pull requests.

| Suite | Tool | Tests | Needs the stack running | Command |
|---|---|---:|---|---|
| Static checks | ruff, mypy (strict), generators' `--check` | – | no | `make lint` |
| Backend unit | pytest | 131 | no | `make test` |
| Backend database | pytest, against the compose Postgres | 83 | yes (`make up`) | `make test-db` |
| Frontend unit and component | Vitest, Testing Library, jsdom | 75 | no | `make web-test` |
| End to end | Playwright (Chromium) | 7 | yes | `make e2e` |
| Load | k6 | 1 scenario, 14 endpoints | yes | `make load` |

A typical full check, from a fresh clone:

```bash
cp .env.example .env
make up                       # builds, migrates, loads the workbook, runs a forecast, starts everything
make lint && make test && make test-db && make web-test
make e2e                      # optional: browser test
make load                     # optional: load test (VUS=50 DURATION=3m for more)
```

None of the tests needs the optional services: the LLM (`make ai`), monitoring (`make monitoring`) or a real Azure account. Where a test touches those, it uses a stand-in (see [Test doubles](#test-doubles)).

---

## Static checks: `make lint`

| Check | What it catches |
|---|---|
| `ruff check` | Lint and import order for the backend, the mock SIS and LMS, and `ops/` |
| `mypy` (strict, blocking) | Every function annotated, untyped bodies checked, the Pydantic plugin |
| `python -m app.api.typescript --check` | `web/src/api/schema.gen.ts` is out of date with the API's Pydantic models. Regenerate with `make api-types` |
| `ops/check_metrics.py` | An alert rule or dashboard panel uses a metric the API doesn't export (it would never fire, or show "No data") |
| `ops/grafana/make_dashboard.py --check` | The committed dashboard JSON differs from its generator. Regenerate with `make dashboard` |

---

## Backend unit tests: `make test`

pytest in the backend image, no database and no network. Code that needs a server is tested against small stand-ins started inside the test (an HTTP server for the LLM client, an in-memory blob store). One test is skipped in the image: the check that the committed TypeScript file is current, which needs the `web/` folder (`make lint` runs that check instead).

| File | Tests | What it covers |
|---|---:|---|
| `test_validate.py` | 9 | Hard validation per table spec: types (raw value reported), required and blank values, fractional integers, allowed values and ranges, duplicate keys rejecting every copy, foreign keys checked against accepted parents only, optional columns, unique emails |
| `test_quality.py` | 15 | The business rules on small frames: corrections (term mismatch, grades in open terms); grade against score; duplicates count seats only; cancelled sections left out; the 14-day activity grace; cross-college and level mismatches; an enrollment against its term, student, history and section; waitlists next to free seats; room, instructor and asynchronous-pattern conflicts; student credit rules; activity against its enrollment; severities (`info` for review) |
| `test_pipeline_dataset.py` | 5 | The whole pipeline on the supplied workbook: every row passes validation, the known issue counts are found, no grades remain on unfinished terms, terms get season and order, a missing column fails fast |
| `test_partial_load.py` | 9 | A file of one data type against the stored data: only uploaded rows are written, parents and unique values checked against stored rows, ids the running system created refused, rules see the whole dataset, corrections to stored rows written, a new earlier term renumbers every term |
| `test_sources.py` | 9 | Reading uploads: data types from labels, sheet names and folders; CSV with any case, spacing or extra columns, semicolons and Windows encoding; the closest header suggested for a missing column; workbook sheet names matched forgivingly; unreadable files reported |
| `test_forecast.py` | 8 | The models (pooled rate, naive same-season, shrinkage), backtest selection in synthetic worlds where each model should win, no leakage of target-term registrations, interval and recommendation consistency, the real dataset beating the naive baseline |
| `test_integration_policy.py` | 18 | SIS delivery policy: which responses are retried (14 cases), exponential backoff with jitter and a cap, `Retry-After` honored up to the cap, deterministic idempotency keys, the capacity-plan payload |
| `test_lms_sync.py` | 5 | LMS events mapped to core ids, timestamps as UTC, every kind of bad event rejected with a reason, one bad event not blocking its page |
| `test_landing.py` | 7 | Event Grid messages (base64, plain JSON, lists), only new files in `incoming/` count, data type from the upload or its folder, the in-memory store redelivering until deleted and refusing overwrites, safe and sortable upload names |
| `test_assistant.py` | 13 | The LLM client per provider (Ollama, OpenAI-compatible, Azure) against a local stand-in server: request shapes, keys, a missing model's hint, readiness, one retry on 429, errors with status; tool specs read-only; bad tool calls returned to the model; the question's time budget and deadline |
| `test_api_unit.py` | 22 | API behavior without a database: health, request IDs, the error shape, validation errors, search tokenizing and `LIKE` escaping, sign-in required, masking helpers, API keys (format, scope, unknown keys, session-only routes, OpenAPI scheme), access log, `/features`, assistant and upload routes when not configured, Excel-safe export cells |
| `test_metrics.py` | 2 | `/metrics` exposes request and state series, and reports a database outage instead of failing |
| `test_config.py` | 2 | Special characters in the database password are URL-encoded; an explicit `DATABASE_URL` wins |
| `test_typescript.py` | 7 | The TypeScript generator: type mapping, required fields per direction, docstrings, response models on the schema base, deterministic output, every OpenAPI schema generated, the committed file current (skipped in the image) |

---

## Backend database tests: `make test-db`

pytest against the running compose database, after `make up` has loaded the workbook. They use the real API (FastAPI's test client), the real loader and SQL; only the systems outside the app are replaced by scripted stand-ins.

**What they do to the database:**
- Each run creates a fresh admin and analyst (`test-…@example.edu`) and deletes them at the end.
- Loads made by the tests are of the workbook itself, or of small files whose changes are restored afterwards, so the enrollment data you see in the app is unchanged. What they add stays in the history: load batches, uploads, a forecast run (which becomes the latest), and the assistant's recorded test questions.
- The worker and the LMS sync keep running alongside: the outbox tests create their rows already leased, so the worker never picks them up, and the LMS tests park the sync, drive it themselves, and restore its state and remove what they created.
- If the database isn't reachable, the suite is skipped rather than failed.

| File | Tests | What it covers |
|---|---:|---|
| `test_load_db.py` | 2 | Loading the same workbook again changes nothing; a failing load rolls back completely |
| `test_api_db.py` | 16 | Every read area: typo-tolerant search, the type filter, search totals and catalog size beyond the limit; a course's history covers every term; sections by term; a program's detail, history and courses (the department's first, seats adding up to its enrollments); 404s; section drill-down; trends adding up to course totals; a department drill-down adding up; forecast run and latest, a closed target term refused; Operations endpoints matching their response models; integration logs paging without gaps or overlaps |
| `test_auth_db.py` | 10 | Protected routes need a session; one generic error for wrong passwords; cookie flags; CSRF on state changes; lockout; a temporary password must be changed first; logout; analysts can't publish or manage users; the roster masked for analysts and audited for admins; the user lifecycle |
| `test_api_keys_db.py` | 14 | Keys shown once and listed by prefix; read keys read without a session or CSRF token; read can't write, write can; a key has its owner's role; keys can't manage keys, users or the audit log; bad credentials are 401 and never fall back to the cookie (4 cases); revocation is immediate; deactivation and password resets revoke keys; audit |
| `test_outbox_db.py` | 4 | The SIS outbox and worker with a scripted SIS: retry then success with every attempt logged, attempts exhausted, a conflict not retried, publishing idempotent per forecast |
| `test_lms_sync_db.py` | 3 | The LMS sync with a scripted LMS: pages stored once and the cursor advancing, backoff and recovery on the same cursor, nothing kept from a page that failed to store |
| `test_ingest_db.py` | 21 | The landing zone with an in-memory store and the real workbook: an already-loaded file recognized; an earlier version re-uploaded loads again; files load in the order received; a vanished file failed by the scan without holding others back; a CSV typed by its folder; a real enrollments CSV through the real loader (only that table changes, then restored); an event delivered twice loads once; an unreadable file moved to `failed/`; the scan finding unannounced files; retry then give up; the upload API (stores and announces, rejects what it can't load (6 cases), one data type, size limit) |
| `test_quality_export_db.py` | 5 | A rule's Excel export (every finding with its record), student details masked for analysts and audited for admins, 404 for a rule without findings, a load's drill-down showing each rejected row as it was in the file, a section's export holding exactly the findings its page counts (all rules, or one; 404 for an unknown section or rule) |
| `test_assistant_db.py` | 8 | The assistant with a scripted model: answered from tools and recorded, no student data reaching the model, tool errors returned to the model, the round limit, summaries built from SQL-computed facts; the API when not configured, ask and history, the hourly rate limit |

---

## Frontend tests: `make web-test`

Vitest with Testing Library in jsdom, built and run in the web image's `test` stage. The API is mocked per test; nothing calls a server.

| File | Tests | What it covers |
|---|---:|---|
| `api/client.test.ts` | 8 | URLs under `/api/v1` without empty parameters, CSRF on writes only, the API's error shape and request ID, a generic message for a non-JSON 500, readable messages for a proxy's 502 and 504, an unreachable server, session-expiry handling, 204 |
| `auth/AuthContext.test.tsx` | 6 | 401 from `/auth/me` is signed out, other failures are errors, signing out (also when the request fails), an expired session from any request, the temporary-password generator |
| `pages/LoginPage.test.tsx` | 4 | Disabled button until both fields are filled, the API's message, rate limiting in plain words, signing in |
| `pages/SearchPage.test.tsx` | 2 | The catalog's size, a count on each tab and the totals line; results still listed from an API that sends no totals |
| `components/ApiKeys.test.tsx` | 6 | Key status, keys listed by prefix only, a new key shown once with its name, scope and expiry, revoking, the admins' all-users view |
| `components/Badges.test.tsx` | 7 | Delivery status labels (4 cases), icons kept out of the accessible name, risk tooltips, unknown results shown as they are |
| `components/StatTile.test.tsx` | 3 | Label, value and sub-text; increases and decreases marked with an arrow, not only color; no change line without a base |
| `components/Trail.test.tsx` | 3 | Breadcrumbs show the way the user came, the fallback when a page is opened directly, drill-down links marked as such |
| `components/ExpectedLayout.test.tsx` | 2 | The columns a file of one data type needs; the sheets of a full workbook |
| `lib/format.test.ts` | 10 | Integers and percentages with a dash for missing values, relative change, signed changes, ages ("2 min ago", 7 cases) |
| `lib/trends.test.ts` | 4 | Same-season comparisons: last year, the two-year average, only one earlier year, years a course didn't run |
| `lib/searchSummary.test.ts` | 4 | Each tab's count, the browsing and search summaries, the catalog line |
| `lib/pagedRows.test.ts` | 3 | One row more than shown to know if there are more, "load all" in pages the API allows, stopping at a short page |
| `lib/ingestions.test.ts` | 6 | Upload checks per data type (extension, size, CSV for one type), statuses, accepted formats, data-type names |
| `lib/lmsSync.test.ts` | 4 | The *Sync now* result: nothing new, stored, duplicate and rejected counts, a remaining backlog, failures |
| `lib/assistant.test.ts` | 3 | A tool call labeled and linked to the page with the same data; no link for a search or a wrong id; unknown tools |

`npm run build` (in CI) also type-checks the whole app with `tsc --noEmit`.

---

## End-to-end test: `make e2e`

Playwright in Chromium against the running stack, through nginx like a user. `make e2e` (re)creates two accounts, `e2e-admin@example.edu` and `e2e-analyst@example.edu`, with a new random password each run; they stay in the database. The HTML report is in `e2e/results/report`.

| Test | What it does |
|---|---|
| Sign-in required | Protected pages redirect to sign-in; a wrong password is refused with a generic message |
| Search, course, section | Fuzzy search (`data scince`), the course page and its chart, a section drill-down with the breadcrumb, an unmasked roster for the admin |
| Search counts and a program's courses | The catalog's size and tab counts; a program page lists its department's courses; one drills into its course page, with the program in the breadcrumb |
| Trends and Operations | Both pages render with their charts and tables |
| Forecast and SIS | Run a forecast, publish it, wait for the SIS delivery and its attempt log |
| Analyst | Masked student data, no publish button, no user administration |
| Sign-out | Signing out ends the session |

This test found a real bug during development: signing out cleared the query cache from under the mounted layout, so the page never returned to sign-in ([`CHANGES_AFTER_REVIEW.md`](ai/CHANGES_AFTER_REVIEW.md), item 8b).

---

## Load test: `make load`

k6 through nginx, signed in once as `load-analyst@example.edu` (kept in the database, password rotated each run). Read-only: no forecasts are run and nothing is published.

- **Path per virtual user:** sign-in check → search → course → history and sections → section drill-down → program → trends → forecast → Operations.
- **Defaults:** 20 virtual users for 1 minute after a 15-second ramp-up; `make load VUS=50 DURATION=3m` for more.
- **Thresholds (fail the run):** under 1% failed requests, over 99% of checks passing, p95 below 500 ms for reads, 800 ms for search and 1 s for the Operations summary, overall and per endpoint (all adjustable: `P95_READ_MS`, `P95_SEARCH_MS`).
- **Output:** a per-endpoint summary in `load/results`.

The thresholds guard against regressions; they are not a capacity figure, since the numbers depend on the machine.

---

## Continuous integration

`.github/workflows/ci.yml` runs on pushes to `main` and on pull requests (the **Actions** tab of the repository). A newer run on the same branch cancels the older one.

| Job | Steps |
|---|---|
| **Backend** | Install; ruff; mypy; API types match the models; unit tests; migrate, load and forecast against a Postgres service; load again and assert nothing changed (idempotency); database tests |
| **Frontend** | Install; unit and component tests; type check and production build |
| **Images** (after both) | Build every image; `nginx -t` on the web image; `promtool` on the Prometheus config and alert rules; the dashboard JSON matches its generator; alerts and panels use only exported metrics |
| **End to end** (after Images) | Start the whole stack (SIS failures off, since the retry path is covered by the database tests) and wait for `/ready`; `make e2e`; a short load test (`make load VUS=5 DURATION=20s` with lenient limits for shared runners: p95 1.5 s for reads, 2.5 s for search); on failure, service logs, and the Playwright report, traces and videos with the load summary as an artifact (kept 7 days) |

---

## Test doubles

| Real system | Replaced in tests by | Why |
|---|---|---|
| The SIS | A scripted SIS (responses, failures, timeouts per call) | Retry, exhaustion and conflict paths on demand |
| The LMS | A scripted LMS (pages, repeats, bad events, failures) | Paging, rejects and backoff without the mock's timing |
| Azure Blob Storage and Queue (Azurite in the stack) | An in-memory store with the same interface | Redelivery and failure cases, no emulator needed |
| The LLM | A scripted model returning chosen tool calls and replies; a local HTTP stand-in for the client tests | Deterministic answers; checks of exactly what is sent to the model |

The stack itself still uses the mock SIS, mock LMS and Azurite, so `make e2e` and the manual demo exercise the real clients and SDK calls.

---

## What is checked by hand

- **Failure modes of the running stack** (the worker and mock SIS under injected failures, timeouts and payload conflicts; the LMS under failure bursts): with `make sis-failures`, `make sis-timeouts`, `make lms-failures` and `make lms-burst`, recorded in [`DEVELOPMENT_LOG.md`](ai/DEVELOPMENT_LOG.md).
- **The real LLM's answers:** their wording comes from a model, so they're checked by reading them; the tests check what reaches the model and what is done with its reply.
- **Monitoring:** alerts firing and clearing, and the dashboard, by triggering failures with the `make` targets above ([`RUNBOOK.md`](RUNBOOK.md)).

---

## When a test fails

| Symptom | Cause and fix |
|---|---|
| `make test-db` skips everything | The database isn't reachable: run `make up` first |
| `make test-db` fails on counts after uploading files | Uploads change the data the tests read; `make reset` returns to the workbook |
| `make lint`: `schema.gen.ts is out of date` | An API model changed: `make api-types`, and commit the file |
| `make lint`: dashboard differs from its generator | `make dashboard`, and commit the JSON |
| `make e2e` or `make load` can't sign in | The stack isn't up, or nginx's sign-in limit (10 a minute per IP, bursts of 5) was hit by repeated runs: wait a minute |
| A Playwright step fails | Open `e2e/results/report/index.html` for the trace, screenshots and the failing locator |
