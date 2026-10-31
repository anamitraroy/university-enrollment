# Runbook

How to check the system and fix the common problems. All commands run from the repository root.

## Is it healthy?

| Check | Command or place | Healthy looks like |
|---|---|---|
| Containers | `docker compose ps` | `db`, `api`, `worker`, `mock-sis`, `mock-lms`, `lms-sync`, `web` up; `migrate`, `etl`, `forecast` exited 0 |
| Liveness / readiness | `curl -s localhost:8000/health` · `curl -s localhost:8000/ready` | `{"status":"ok"}` · `"status":"ready"` with a `last_load_batch_id` |
| Overall state | Operations page (http://localhost:8080/ops) | *Last data load* is *Completed*; nothing waiting long in deliveries; no failed deliveries |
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
| `EtlRowsRejected` | Operations page → *Data-quality rules*: expand the `rejected` rules (▸) for example rows, or **Download .xlsx** for every rejected row with the values that failed; fix the source file |
| `SisDeliveryBacklogOld` | See *Deliveries stuck* below |
| `SisDeliveriesFailed` | See *Deliveries failed* below |
| `SisRetriesElevated` | The SIS is degraded but deliveries are still succeeding; watch it. Check `curl -s localhost:9000/health` and the SIS logs. |
| `LmsSyncStale` / `LmsSyncFailing` | See *LMS activity not arriving* below |
| `LmsRejectsHigh` | Integrations → *LMS activity sync* → *Latest rejected events*: the reasons say whether the LMS has students or sections we don't (roster out of step: load the newer workbook) or sends values we don't accept |
| `ForecastStale` | `make forecast` |
| `ForecastAccuracyDegraded` | Forecast page → *How the model was chosen*: check which model was selected and whether the newest load changed the data |
| `FailedSignInsSpike` | Users → *Security log*: look for one email or IP repeating. The per-IP limit and account lockout already slow guessing; consider blocking the IP at the edge. |
| `AccountsLocked` | Expected after a user's typing mistakes; an admin can unlock early with *Reset password* |
| `IngestionFailed` | Operations → *Data uploads*: the row's error says why. *Not a valid workbook* is a problem with the file (fix it and upload again); *failed … given up after N attempts* means the database or storage was unavailable each time (see *Uploads not loading* below, then upload the file again) |
| `IngestionStuck` | See *Uploads not loading* below |
| `AssistantFailing` | `make psql`: `SELECT created_at, kind, error FROM ai.interactions WHERE status = 'failed' ORDER BY 1 DESC LIMIT 10`. With Ollama: "unreachable" means it isn't running (`make ai`; `docker compose --profile ai logs ollama`), 404 means the model isn't downloaded (`make ai` again), a timeout means the machine is too slow for the model (use `LLM_MODEL=qwen2.5:3b`, a GPU with `make ai GPU=1`, or raise `LLM_TIMEOUT_S`). With a hosted API: 401/404 is a wrong key, URL or model name; 429 is its quota |

## Common problems

**`migrate` exits 1 on `make up`.** Read the cause with `docker compose logs migrate`. Then:
- **`ADMIN_PASSWORD … is not acceptable`:** the password must be at least 12 characters and must not contain the part of the email before the @.
- **Password authentication failed:** the database volume was created with a different `POSTGRES_PASSWORD`. Use the original password, or `make reset` (this wipes the data).

**ETL failed.** On the Operations page, *Recent loads* shows a failed batch; open it (▸) to see the error and the counts.

**Rows rejected by a load.** Open the load in *Recent loads* (▸): each rejected row is listed with its row number in the file, the rule and reason, and its values as they were in the file; **Download rejected rows (.xlsx)** has all of them. Fix them at the source and load the file (or just those rows, as one data type) again.
- The database is unchanged: the load is all-or-nothing.
- If the workbook is missing sheets or columns, `make etl-dry` names them.
- Fix the file and run `make etl`.

**New rules after an upgrade show no findings.** Rules run when data is loaded, so findings of a rule added in a new version appear after the next load: `make etl` reloads the workbook (idempotent), or upload a file. Migrations run with `make up`.

**Many findings for one rule.** Expand the rule (▸) for examples and download its records (.xlsx) to see what they have in common; on a section page, **Download .xlsx** gives the same for that section only. *For review* rules (listed last, counted apart from the other flags) are not errors and need no fix; for a *flagged* rule, fix the values at the source and load the file again.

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

**Uploads not loading** (stuck in *Waiting* or *Loading*).
- `docker compose ps ingest azurite` and `docker compose logs ingest --tail 50`.
- `make ingest-once` handles the queue and scans `incoming/` immediately and prints what it did; `make ingestions` lists the latest rows with their errors.
- **Waiting behind an older file:** files load in the order received, so one file still waiting or loading holds the later ones (`ingest.deferred` in the log). Find it with `make ingestions` (the oldest *queued* or *loading* row). It is retried on its own; a row left in *Loading* by a crashed service is taken over after 30 minutes; each try is counted and after 5 the file is marked failed; a waiting file whose blob was deleted is failed by the next scan.
- **"The landing zone is not configured" (503):** `AZURE_STORAGE_CONNECTION_STRING` is set but empty in `.env`; remove the line to use Azurite, or set a real value.
- **"The landing zone could not store the file":** storage unreachable; check `docker compose ps azurite` (or the storage account's firewall and credentials in Azure).
- **To look inside the container:** Azure Storage Explorer → *Attach to a local emulator* (ports 10000 and 10001). `incoming/` is work still to do; `processed/` and `failed/` hold every finished file, named `<ingestion id>-<blob name>`.
- **Load a file again:** a file identical to the latest load is marked *Already loaded* (it would change nothing). A file identical to an *older* load is loaded again, which restores that version's values.
- **"Not a valid workbook" with "missing sheets" or "missing columns":** the message names what's missing and the closest name found in the file; rename it, or choose the right data type. Names may differ in case, spaces and underscores. A CSV written by another tool must be in a folder named after its data type (`incoming/enrollments/`), or uploaded on the Operations page with the type chosen.
- **Rows rejected in a one-type upload:** *Recent loads* and the load summary show them; the usual reasons are a parent that doesn't exist (`FK_ORPHAN`: upload the students or sections first) or a unique value another row already has (`DUPLICATE_KEY`).
- **Check a file before uploading it:** copy it into `data/` and run `make etl-dry FILE=data/<file> TYPE=<type>`; nothing is stored.

**Moving the landing zone to Azure.**
1. Create a storage account with a `landing` container and a `landing-events` queue (the service creates both if it may).
2. Event Grid subscription on the account: event type *Blob Created*, subject begins with `/blobServices/default/containers/landing/blobs/incoming/`, endpoint type *Storage Queue* → `landing-events`.
3. In `.env`: `AZURE_STORAGE_BLOB_URL` and `AZURE_STORAGE_QUEUE_URL` (managed identity with *Storage Blob Data Contributor* and *Storage Queue Data Message Processor*), or `AZURE_STORAGE_CONNECTION_STRING`; and `INGEST_SEND_EVENTS=false`, so uploads aren't announced twice (harmless, but noisy).
4. `docker compose up -d api ingest`, upload a file, and check it reaches *Loaded*.

**Turning on the assistant.** Run `make ai`: it starts Ollama and downloads `LLM_MODEL` (`qwen2.5:7b`, about 5 GB, once; it needs about 8 GB of free RAM). Within 30 seconds the **Ask** page and the summary buttons appear. `make ai-down` stops it; the model stays downloaded.
- **"The server took too long to answer" (504), or "didn't answer within … s":** the model is slower than the time allowed. A question has `ASSISTANT_TIME_BUDGET_S` (300 s) for all its rounds and nginx waits 330 s; each call has at most `LLM_TIMEOUT_S` (180 s). On a CPU, reading the tool definitions and results is most of the time, and the first question after Ollama starts also loads the model (`make ai` loads it in advance). Ask narrower questions (one course or department), or use the options below.
- **Slow answers:** a 7B model on a CPU takes from tens of seconds to a few minutes per question; a GPU brings that to seconds. Use a GPU (`make ai GPU=1`, with the NVIDIA Container Toolkit), a smaller model (`LLM_MODEL=qwen2.5:3b` in `.env`, then `make ai`), or a hosted API.
- **Another model:** set `LLM_MODEL` (any Ollama model that supports tool calling, e.g. `llama3.1:8b`) and run `make ai`.
- **Ollama on another machine:** set `LLM_BASE_URL=http://<host>:11434`.
- **A hosted API:** `LLM_PROVIDER=openai` with `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`; or `LLM_PROVIDER=azure` with `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT`. Then `docker compose up -d api ingest`. **"limit of 30 assistant requests per hour reached" (429):** the per-user budget; raise `ASSISTANT_QUESTIONS_PER_HOUR` if needed.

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
| Load a new version of the workbook | Upload it on **Operations → Data uploads** (admin), which also runs a new forecast; or replace `data/University_Student_Synthetic_Dataset.xlsx` and run `make etl`. Either way, rows missing from the new file are reported, not deleted. |
| Load changes to one kind of data | **Operations → Data uploads**, choose the data type, upload a CSV or XLSX; or `make etl FILE=data/<file> TYPE=<type>`. Rows are added or updated by id; nothing is deleted. |
| New forecast | `make forecast`, or **Run new forecast** on the Forecast page |
| Database shell | `make psql` |
| Back up | `docker compose exec db sh -c 'pg_dump -U $POSTGRES_USER $POSTGRES_DB' > backup.sql` |
| Changed an API model | `make api-types`, then commit `web/src/api/schema.gen.ts` with the backend change. CI's *Frontend API types match the models* step fails until you do. |
| Frontend tests after a change | `make web-test` (Vitest in Docker), or `cd web && npm test` with Node installed |
| Load test | `make load` (stack must be up; `VUS=50 DURATION=3m` to push harder). Read the per-endpoint table at the end; the full k6 summary is in `load/results/summary.json`. Exit code 99 means a threshold failed. |
| Browser smoke test after a change | `make e2e` (stack must be up). On failure open `e2e/results/report/index.html`; each failed test has a trace (`npx playwright show-trace <file>` or trace.playwright.dev), a screenshot and a video. |
| Start from scratch | `make reset` (deletes all data, including users) |
