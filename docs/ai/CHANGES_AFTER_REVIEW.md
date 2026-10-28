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

## C. My own review notes

*(Add notes from your own review of the code: anything you changed, questioned or rewrote yourself, and anything you checked by hand.)*

- 
