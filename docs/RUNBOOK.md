# Runbook

How to check the system and fix the common problems. All commands run from the repository root.

## Is it healthy?

| Check | Command or place | Healthy looks like |
|---|---|---|
| Containers | `docker compose ps` | `db`, `api`, `worker`, `mock-sis`, `mock-lms`, `lms-sync`, `web` up; `migrate`, `etl`, `forecast` exited 0 |
| Liveness / readiness | `curl -s localhost:8000/health` · `curl -s localhost:8000/ready` | `{"status":"ok"}` · `"status":"ready"` with a `last_load_batch_id` |
| Overall state | Ops page (http://localhost:8080/ops) | Last load succeeded; nothing waiting long in deliveries; no failed deliveries |
| Metrics | `curl -s localhost:8000/metrics \| grep ^enrollment_` | `enrollment_db_up 1.0`; `enrollment_etl_last_batch_failed 0.0` |
| Dashboards *(after `make monitoring`)* | Grafana http://localhost:3000 → *Enrollment Insights · Operations* | Headline stats green; *Firing alerts* empty |
| Alert rules | Prometheus http://localhost:9090/alerts | All rules *inactive* (green) |
| Scraping | Prometheus http://localhost:9090/targets | `enrollment-api` *UP* |

## Trace one request end to end

Every request gets an `X-Request-ID` at nginx (or keeps a well-formed one sent by the client). The API logs it on every line, stores it with a publication, and the worker sends it on to the SIS.

1. Find the ID. In the UI, errors show "Reference: …". On the Integrations page, the attempt log has a Request ID column. In a browser's dev tools, every response carries the `X-Request-ID` header.
2. Search every service's logs for it:
   ```bash
   docker compose logs --no-log-prefix api worker mock-sis | grep <request-id>
   ```
   You'll see the API request line (route, status, duration, user), each worker attempt (result, HTTP status, retry delay), and the SIS's response lines.

## When an alert fires

| Alert | First action |
|---|---|
| `EnrollmentApiDown` | `docker compose ps api` and `docker compose logs api --tail 50`; restart with `docker compose up -d api` |
| `EnrollmentDatabaseUnreachable` | `docker compose ps db`; check disk space; the API's `/ready` shows the same thing |
| `EnrollmentApiHighErrorRate` / `EnrollmentApiSlow` | In Grafana, find the route (*Requests per second* and *Latency p95* panels), then search the API logs for that route with `status` ≥ 500 and follow the `request_id` |
| `EtlLastLoadFailed` / `EtlNeverSucceeded` | See *ETL failed* below |
| `EtlStale` | No load in 24 h: run `make etl`, or check whatever schedules it |
| `EtlRowsRejected` | Ops page → *Data-quality rules*: open the `rejected` rules for example rows; fix the source file |
| `SisDeliveryBacklogOld` | See *Deliveries stuck* below |
| `SisDeliveriesFailed` | See *Deliveries failed* below |
| `SisRetriesElevated` | The SIS is degraded but deliveries are still succeeding; watch it. Check `curl -s localhost:9000/health` and the SIS logs. |
| `LmsSyncStale` / `LmsSyncFailing` | See *LMS activity not arriving* below |
| `LmsRejectsHigh` | Integrations → *LMS activity sync* → *Latest rejected events*: the reasons say whether the LMS has students or sections we don't (roster out of step: load the newer workbook) or sends values we don't accept |
| `ForecastStale` | `make forecast` |
| `ForecastAccuracyDegraded` | Forecast page → *How the model was chosen*: check which model was selected and whether the newest load changed the data |
| `FailedSignInsSpike` | Users → *Security log*: look for one email or IP repeating. The per-IP limit and account lockout already slow guessing; consider blocking the IP at the edge. |
| `AccountsLocked` | Expected after a user's typing mistakes; an admin can unlock early with *Reset password* |

## Common problems

**`migrate` exits 1 on `make up`.** Read the cause with `docker compose logs migrate`. Then:
- **`ADMIN_PASSWORD … is not acceptable`:** the password must be at least 12 characters and must not contain the part of the email before the @.
- **Password authentication failed:** the database volume was created with a different `POSTGRES_PASSWORD`. Use the original password, or `make reset` (this wipes the data).

**ETL failed.** On the Ops page, *Recent loads* shows a failed batch; hover the status to see the error.
- The database is unchanged: the load is all-or-nothing.
- If the workbook is missing sheets or columns, `make etl-dry` names them.
- Fix the file and run `make etl`.

**Deliveries stuck in Queued or Sending.**
- Check that the worker is running: `docker compose ps worker`, then `docker compose logs worker --tail 50`.
- Check that the SIS is reachable: `curl -s localhost:9000/health`.
- Rows a dead worker was sending are reclaimed automatically when their lease expires (60 s).

**Deliveries failed.** Open the Integrations page and read *Last error* on the delivery:
- **HTTP 5xx, 429 or timeouts (attempts exhausted):** the SIS was unavailable. Once it recovers, an admin presses **Retry**. The idempotency key prevents duplicates even if an earlier attempt actually landed.
- **HTTP 409:** the same key was sent with a different payload, which is a bug. Don't retry; investigate.
- **HTTP 401:** `SIS_API_TOKEN` differs between the worker and the SIS. Fix `.env`, then `docker compose up -d worker mock-sis`.

**Demo switches for the SIS:** `make sis-failures RATE=0.8`, `make sis-timeouts`, `make sis-healthy`.

**LMS activity not arriving.** Integrations → *LMS activity sync* shows the last successful fetch, failures in a row and the last error.
- `docker compose ps lms-sync mock-lms` and `docker compose logs lms-sync --tail 50`.
- **HTTP 401:** `LMS_API_TOKEN` differs between the sync and the LMS (both read it from `.env`); fix it and `docker compose up -d lms-sync mock-lms`. Non-retryable errors wait the maximum backoff (5 min) between tries.
- **429 / 5xx / timeouts:** the sync backs off and retries the same cursor by itself; nothing is lost. `make lms-healthy` ends a demo failure mode.
- **Catch up at once:** `make lms-sync`, or **Sync now** on the Integrations page (admin).
- **Start over from the beginning of the feed:** `UPDATE integration.sync_state SET cursor = NULL WHERE source = 'lms'` in `make psql`. Re-fetched events are recognized by their LMS id and not stored twice.

**An API key may have leaked.** Revoke it at once: **Account → API keys → Revoke** (the owner), or an admin ticks *All users' keys* and revokes it there. The next request with it gets 401. The key list shows when and from which IP it was last used; the security log has its creation. If the account itself may be compromised, deactivate the user or reset their password: both revoke all of their keys.

**A script gets 429.** It is above 20 requests a second for that key (through nginx). Add a short pause or back off when it sees 429; a script using several keys to go faster is still limited per key.

**Someone is locked out.** After 5 wrong passwords the account locks for 15 minutes. An admin can unlock it at once with **Users → Reset password**; this also sets a temporary password.

**No admin can sign in.**
```bash
make reset-password EMAIL=admin@example.edu     # prompts for a temporary password
```
This is recorded in the security log. The user must choose a new password at sign-in.

**"Security token missing or invalid" on an action.** The session's CSRF token doesn't match, for example after signing in from another tab. Reload the page.

**Sign-in returns 429.** The nginx limit is 10 sign-in attempts a minute per IP. Wait a minute.

**Grafana says the password is wrong.** `GRAFANA_ADMIN_PASSWORD` is only applied the first time Grafana starts. Either sign in with the original password, or wipe Grafana's data so the setting applies again:
```bash
docker compose --profile monitoring rm -sf grafana && docker volume rm university-enrollment_grafanadata && make monitoring
```

**Grafana panels say "No data".** Check that Prometheus is scraping: http://localhost:9090/targets should show `enrollment-api` *UP*. Monitoring needs the main stack running (`make up`); Prometheus retries until the API answers.

**`make: warning: Clock skew detected`.** File timestamps are in the future (for example, files unzipped from another time zone). Harmless; to clear it:
```bash
find . -path ./.git -prune -o -type f -newermt now -exec touch {} +
```

## Routine operations

| Task | Command |
|---|---|
| Load a new version of the workbook | Replace `data/University_Student_Synthetic_Dataset.xlsx`, then `make etl` (rows missing from the new file are reported, not deleted) |
| New forecast | `make forecast`, or **Run new forecast** on the Forecast page |
| Database shell | `make psql` |
| Back up | `docker compose exec db sh -c 'pg_dump -U $POSTGRES_USER $POSTGRES_DB' > backup.sql` |
| Changed an API model | `make api-types`, then commit `web/src/api/schema.gen.ts` with the backend change. CI's *Frontend API types match the models* step fails until you do. |
| Frontend tests after a change | `make web-test` (Vitest in Docker), or `cd web && npm test` with Node installed |
| Load test | `make load` (stack must be up; `VUS=50 DURATION=3m` to push harder). Read the per-endpoint table at the end; the full k6 summary is in `load/results/summary.json`. Exit code 99 means a threshold failed. |
| Browser smoke test after a change | `make e2e` (stack must be up). On failure open `e2e/results/report/index.html`; each failed test has a trace (`npx playwright show-trace <file>` or trace.playwright.dev), a screenshot and a video. |
| Start from scratch | `make reset` (deletes all data, including users) |
