# Runbook

How to check the system and fix the common problems. All commands run from the repository root.

## Is it healthy?

| Check | Command or place | Healthy looks like |
|---|---|---|
| Containers | `docker compose ps` | `db`, `api`, `worker`, `mock-sis`, `web` up; `migrate`, `etl`, `forecast` exited 0 |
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
| Start from scratch | `make reset` (deletes all data, including users) |
