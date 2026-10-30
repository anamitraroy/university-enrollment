# Material changes after reviewing AI-generated output

Two kinds of change are recorded here:

- **A.** Changes made because **I** ran or reviewed the output and found a problem.
- **B.** Changes the AI made to its own output after checking it (running it against Postgres, re-reading it) before delivering it. They are listed because they show what the first draft got wrong.

---

## A. Found by me when running or reviewing

| # | What I found | Root cause | Change |
|---|---|---|---|
| 1 | `make up` failed: `migrate` exited with code 1 | The database password contained URL-special characters, and the volume kept the old password | Changed the password; `make reset`. **Then fixed properly (Day 2):** settings now build the URL from `POSTGRES_*` with URL-encoding, so any password works (`app/core/config.py`, unit-tested with `p@ss:w/rd#%`). |
| 2 | Terminal looked stuck after a successful `make up` | `logs -f` kept following logs after the one-shot containers finished | `make up` now runs `docker compose wait etl`, prints the logs once, then shows the app URLs (`Makefile`) |
| 3 | `PytestCacheWarning: Permission denied` on every test run | Tests run as the non-root container user and `/app` isn't writable | `addopts = "-p no:cacheprovider"` in `backend/pyproject.toml`. Kept the non-root user rather than weakening it. |
| 4 | **The delivered zip contained `.env`** (I skipped it before unzipping) | `-include .env` plus a rule named `.env:` made make create the file even on `make -n` | Replaced it with a phony `env-file` target that only copies when `.env` is missing. Packaging now excludes `.env` and aborts if one is found. |
| 5 | `*:Zone.Identifier` files in `git status`, one already committed | Windows "downloaded" markers created when copying into WSL | Deleted them, added `*:Zone.Identifier` to `.gitignore`, and now unzip inside WSL |
| 6 | `make: warning: Clock skew detected` | Zip stores local times without a zone; the AI's sandbox runs on UTC, so files looked 5 hours in the future on my machine (UTC−5) | One-time `touch` of the files; packaging now dates files one day back |
| 7 | `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated` in every test run | The current Starlette moved its test client from `httpx` to `httpx2` | Dev dependency switched to `httpx2` (`backend/pyproject.toml`) |
| 8 | The plan's authentication was a JWT with two seeded users | I wanted real accounts: a sign-in page, passwords in the database, user creation, not just JWT | Replaced with database-backed users and server-side sessions, user administration, an audit log and roles (`DEVELOPMENT_LOG.md`, phase 5) |
| 8a | First `make e2e` run failed: *strict mode violation*, the "Students" region matched 2 sections | Playwright matches accessible names by substring, so "Where students come from" also matched; the AI had checked the label existed but not that it was unique | `exact: true` on the region locators in `e2e/tests/smoke.spec.ts` |
| 8b | The e2e sign-out test failed: after **Sign out** the page never returned to the sign-in screen | A real app bug the test caught: `signOut` called `queryClient.clear()`, which removed the signed-in user's query from under the mounted observer, so the layout kept showing the signed-in view | `signOut` now sets the user to null in place and then removes only the data queries (`web/src/auth/AuthContext.tsx`), the same order the expired-session handler already used |
| 8c | `make lint` failed: ruff couldn't create `/app/.ruff_cache` | The container runs as a non-root user and `/app` isn't writable (same cause as item 3); the mypy cache had been moved to `/tmp`, the ruff cache hadn't | `RUFF_CACHE_DIR=/tmp/ruff` alongside `MYPY_CACHE_DIR` in the `lint` target |
| 8d | First full mypy run: 8 errors in 3 files | With the real library types: structlog's processor list was inferred as `list[object]`; pandas types Series index labels as `Hashable`, so `int(label)` and tuple unpacking failed; the type stubs don't accept `include_groups` on `groupby().apply()` | Processor lists annotated (`app/core/logging.py`); a `_by_course()` helper converts labels explicitly (`app/forecast/models.py`); backtest metrics computed with vectorized group aggregates instead of `apply` (`app/forecast/engine.py`). Forecast output on the real data is byte-for-byte identical before and after (model, parameters, backtest, every course and department row). |
| 8e | `make test` failed after items 5–7: `KeyError: 'lms'` in the metrics test, and still failed after the fixed test file was copied in | The test's hand-written snapshot lacked the new `lms` section (the test is skipped in the AI's sandbox, so it wasn't caught). It kept failing because `make test` ran the previously built image, which still had the old test file. | Snapshot fixture updated and the LMS metrics asserted; `make test` and `make test-db` now rebuild the backend image first (`--build`), so they always test the code on disk |
| 8f | `make test-db`: the Ops endpoint test expected exactly six sections | Written in phase 9, before the Ops snapshot gained `lms`; the AI updated the snapshot but not this assertion | Test expects `lms` too and checks its shape |
| 8g | Next `make test-db`: the latest load batch was `running` | A Day-1 bug in the tests: the rollback test starts a batch (committed first, as in production) and never finishes it, so every `make test-db` left a batch stuck in *running* in the shared database. It also made the Ops page and `/metrics` report a load in progress. | The load tests' fixture deletes unfinished `test.xlsx` batches when it ends, which also clears the ones left by earlier runs; the Ops test checks that a successful load exists rather than the newest batch's status |
| 8h | Then: the newest load batch had `rows_read = 0` | Same root cause as 8f and 8g: the Ops test asserted on whichever batch was newest, and in the shared database that is usually one of the load tests' own batches (they record empty stats) | The test now checks only what it is for: every Ops endpoint returns a payload that passes its response model, and the values have valid shapes |

## B. Self-corrections before delivery

| # | First draft | Problem found | Change |
|---|---|---|---|
| 9 | Migration `0001` executed as one multi-statement SQL string | Relies on driver behavior for running several statements at once | Split into one statement per `execute` (`_statements()` helper) |
| 10 | `refresh_all()` used `format('… %I', v)` | Every `%` passes through SQLAlchemy's and psycopg's placeholder handling, and a parameterless call can leave `%%` unconverted | Switched to `quote_ident(v)`, so no `%` reaches the driver |
| 11 | Validation planned with the **pandera** library | Its errors don't map naturally to one finding per row, and it adds a dependency | Plain pandas checks driven by the table spec; the planning doc was updated |
| 12 | `INVALID_TYPE` issues reported the typed value | A value that failed to parse shows up as empty, which hides what was wrong | Issues now record the **raw** source value, keyed by the typed primary key |
| 13 | Search matched the whole query as one phrase | "data scince" missed obvious matches; "comp sci" matched nothing | Each word is matched separately and every word must match; the fuzzy threshold was tuned to 0.4 against real queries |
| 14 | Search escaped `%` and `_` in the token used for both matching and scoring | Escape backslashes distorted the similarity scores | Raw words used for scoring, escaped `LIKE` patterns used for matching |
| 15 | `NotFoundError` defined in the API error module | The data layer then depended on FastAPI | Moved to `app/core/errors.py`, so the data layer doesn't import the web framework |
| 16 | nginx: `add_header Cache-Control` inside locations | nginx drops server-level `add_header`s (the security headers) in any location that has its own | Used `expires` instead, so the security headers apply everywhere |
| 17 | nginx: `proxy_pass http://api:8000` | nginx fails to start if `api` can't be resolved at boot | Docker DNS resolver plus a variable upstream, so the name is resolved per request |
| 18 | Chart colors set as `var(--series-1)` | SVG presentation attributes (which Recharts writes) don't resolve CSS variables | `useChartTheme()` reads the computed values and updates on light/dark changes |
| 19 | `vite.config.ts` included in `tsc` | It uses `process`, and `@types/node` isn't installed | Excluded from the type check (Vite compiles it separately) |
| 20 | `URLSearchParams.size` in the API client | Missing from some TypeScript DOM library versions | Replaced with `toString()` |
| 21 | Mock SIS kept HTTP keep-alive and returned 401/400 before reading the request body | The unread body was parsed as a second request, producing `BrokenPipeError` tracebacks in the end-to-end test | One request per connection (`Connection: close`); write errors from callers that already gave up are caught and logged as `delivered: false` |
| 22 | `.env.example` set `ADMIN_PASSWORD=change-this-admin-passphrase` | The password policy rejects passwords containing the email name (`admin`), so the first start would have failed | Example changed to a compliant passphrase, checked against the policy function |
| 23 | Every e2e test signed in again | nginx limits sign-ins to a burst of 5 per minute; 7 sign-ins (more with CI retries) would hit 429 | Each role signs in once; later tests copy its session cookie into their own page, which keeps traces and videos |
| 24 | `QualitySample.details` typed as always present | `etl.dq_issue.details` is nullable; the generated type made the Ops page's `Object.entries(x.details)` a compile error | Typed `dict \| None`; the page falls back to `{}` |
| 25 | Ops, backtest and term-status fields untyped (`dict`, `str`) | Generated types would have been looser than the hand-written ones | Typed models added and validated against every real payload in the local database |
| 26 | `publish_forecast` returned `dict(row)` from `.first()` (possibly `None`) | Found by reading the code against SQLAlchemy's types while enabling strict mypy | `.one()`: the row always exists at that point |
| 27 | `# type: ignore` on registering the Prometheus collector | The collector didn't derive from `prometheus_client.registry.Collector` | It does now; the ignore is gone |
| 28 | The Ops page's and the metrics' *delivery attempts* counted every `source = 'app'` event | With the LMS sync also logging attempts, LMS pulls would have shown up as SIS deliveries and could fire `SisRetriesElevated` | Those queries are limited to `target_system = 'SIS'`; the LMS has its own metrics |
| 29 | `WHERE student_number = ANY(:n)` relied on the driver to send a typed array | Running against the local stand-in showed the comparison failing as `integer = text`; psycopg would usually cope, other drivers may not | Explicit `CAST(:n AS text[])` / `integer[]` |
| 30 | Mock LMS read the sheet list with `find(...) or []` | An XML element's truth value is its number of children, which is deprecated and misleading | Explicit `is not None` check |
| 31 | `e2e/results` (and the new `load/results`) created by the host user, written by the container's user | On a Linux CI runner the two user ids differ, so reports could fail to write | The Makefile makes both folders writable before running |
| 32 | k6 summary showed no per-endpoint request counts | k6 only reports tagged sub-metrics that have a threshold | An always-true count threshold per endpoint |
| 33 | The Grafana dashboard generator lived only in the AI's workspace | Only its output, the JSON, was delivered, so the dashboard could only be changed by hand-editing JSON | The generator is in the repository (`ops/grafana/make_dashboard.py`), and CI fails if the JSON drifts from it |
| 34 | `OVERVIEW.md` said CI cross-checked metric names against the exporter | That check had been done once, by hand, during development; CI only parsed the JSON | `ops/check_metrics.py` now does it in CI and `make lint`; the overview describes what actually runs |
| 35 | ARCHITECTURE said API log lines carry `user_id` when signed in | The access-log line is written by the middleware after the response, and an id bound inside a dependency doesn't flow back to it; the logs pasted from my test runs show lines without it | Code fix: the auth guard also puts the caller on `request.state`, and the middleware logs `user_id` (and `api_key` for key requests); unit-tested |
| 36 | "A repeated load changes nothing" (README, OVERVIEW, ARCHITECTURE, DECISIONS) | The same file inserts and updates nothing in `core`, but each run still adds a batch with a full raw copy and its findings | Reworded everywhere to say exactly that |
| 37 | README demo: "about two minutes" for six SIS attempts, and `SisRetriesElevated` firing after one publish | Backoff totals 31 to 62 s; the rule needs more than 5 retries in 15 minutes and one failing delivery makes exactly 5; "the alerts clear" ignored the 15-minute window | Timings and alert behavior described as they are; the demo says to publish twice to see the retry alert |
| 38 | README demo: the attempt log shows "RETRYING against the same cursor" | The attempt log has no cursor column | Says what is shown: LMS rows with a rising attempt number |
| 39 | README demo: Sync now brings in a 2,000-event backlog "in pages of 200" | Sync now fetches at most 5 pages; the background sync does the rest | Both described |
| 40 | "Common passwords blocked" (DECISIONS, OVERVIEW) | The check uses a short list of the most common passwords, not a breach corpus | Says "a short list", with the production step |
| 41 | "The shrinkage model collapses to the pooled rate" | Its backtest WAPE is 16.7% against 16.6%: nearly, not exactly | Reworded with the numbers |
| 42 | AI_USAGE: figures reproducible with "the queries in PROGRESS.md"; design decisions "in PROGRESS.md"; checks and runs listed as of Day 1 | PROGRESS.md has no such queries and is the Day-1 snapshot; the lists of what the AI checked and what I ran were out of date | Queries added to DECISIONS §3 (*Reproducing the figures*, run verbatim against the database); links and both lists updated |

## C. My own review notes

*(Add notes from your own review of the code: anything you changed, questioned or rewrote yourself, and anything you checked by hand.)*

- 
