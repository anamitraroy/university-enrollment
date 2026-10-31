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
| **Frontend API types generated from the Pydantic models** (`make api-types` → `web/src/api/schema.gen.ts`, committed; CI fails on drift) | One source of truth for the contract: a renamed or retyped field breaks the frontend build instead of a page at runtime. Generated through Pydantic's own JSON schema (what FastAPI publishes as OpenAPI), by a small Python module, so it needs no running server and no Node tooling in the backend job. A unit test checks that every schema in the OpenAPI document is exported. | `openapi-typescript` on `/api/openapi.json` is the common alternative; it adds a Node step and a running (or dumped) server for the same result |
| **mypy blocking, with strict settings** (every function annotated, untyped bodies checked, the Pydantic plugin, real library types instead of a blanket `ignore_missing_imports`) | Type errors stop a merge the same way a failing test does | Rows from SQLAlchemy and pandas scalars stay `Any`; the type checker can't see inside SQL |
| **Docker Compose** with ordered, health-gated start-up and a Makefile | `make up` reproduces the whole system; start-up order is explicit | Kubernetes for production (§6) |

## 2. Data processing

| Decision | Why |
|---|---|
| **Layered schemas:** `raw` → `core` → `analytics`, plus `etl` | `raw` keeps every source row per batch (lineage, and the originals of anything corrected). `core` is constrained, so the database itself rejects bad data. `analytics` holds pre-computed figures. |
| **One declarative table spec** drives extraction, validation and loading | Rules and loader cannot drift apart; adding a column is one edit |
| **Two kinds of check.** Hard validation (types, required, allowed values, ranges, keys, foreign keys) rejects the row, and rejected parents cascade to their children. Business rules (37) load the row and record a finding. | A row that can't be stored safely is rejected. A row that is real but odd (late enrollment, over capacity) is kept and made visible. |
| **Correct only when the right value is unambiguous** (2 rules: term mismatch → use the section's term; grades on unfinished terms → cleared). Everything else is flagged. | Silent fixes hide problems; every correction is logged and the original stays in `raw` |
| **Duplicate keys reject every copy** | With conflicting rows there is no safe winner |
| **Idempotent, transactional load.** `COPY` into a temp table, then upsert only rows that changed, all in one transaction under an advisory lock, with the view refresh inside it. | Re-running is safe (the same file inserts and updates nothing; each run is still recorded as a batch, with its raw copy and findings); a failure leaves the data unchanged; two loads never run at once; readers never see new rows next to stale aggregates |
| **Rows missing from a newer file are reported, not deleted** | Children may reference them; deletion should be a deliberate decision |
| **Rules flag inconsistencies, not normal sequences of events.** A duplicate enrollment means two *seats* (Enrolled or Completed) in one course and term; a waitlisted or dropped attempt next to a seat is how registration works. Cancelled sections are left out of the capacity, section-code and inactive-course rules. Activity counts as outside its term only beyond 14 days either side. | Flags that fire on normal behavior teach people to ignore flags. These were found by checking each rule's findings against what they contained: 14 of the 62 duplicate findings were waitlisted-then-enrolled or dropped-then-re-enrolled students, and 205 activity findings were within two weeks of the term. |
| **One exporter for every view of the findings**: a rule (Operations), a load (its drill-down) and a section (its page) all write the same workbook layout, filtered differently; the section page and its export share one SQL filter | The same masking, audit and layout everywhere, and the download always holds exactly what the page counted |
| **Rejected rows keep their row number in the file** | The load's drill-down and its export show each rejected row as it was in the file (from the raw copy), with the reason, so it can be fixed at the source |
| **Enrollment-fit findings are "for review", a third severity (`info`)** next to error and warning: students from another college than the course's (by the student's program), and Bachelor's students in Graduate courses or graduate students in Undergraduate courses; seats and waitlist places only | They are legitimate enrollments, not bad values, so they shouldn't read as data errors: the Operations page counts them apart from the other flags and lists them last, but they use the same storage, drill-down and Excel export as every rule. In this synthetic dataset about 75% of enrollments cross colleges (3,411 findings), so the count says more about the data generator than about students |
| **Rules check records against their context, with conservative thresholds**: registration more than 180 days before the term; double-booking only for an identical meeting pattern (asynchronous and cancelled sections left out); *Repeat* with no earlier attempt only for students who entered after the data's first year; credits recorded against courses completed in Closed terms only | Each threshold makes a finding a real contradiction rather than a guess about the data's edges: an earlier attempt before the data starts, an overlapping but different time slot, or a course completed in a term that hasn't closed would otherwise be flagged. Overlapping slots and wider windows would find more, at the price of findings that need explaining |
| **Still *Enrolled* in a Closed term is flagged, not corrected** | Completed and Dropped are both possible; there is no safe value. The enrollment keeps counting as a seat, since the student held it |
| **Waitlists next to free seats, activity while waitlisted and part-time overload are *for review*** | Each has an ordinary explanation (a waitlist not yet processed, course sites opened to waitlisted students, an approved overload), so they are worth a look, not errors |
| **Gaps in the dataset's integration attempt numbers are not a rule** | Each delivery has one row whose attempt number is often 3 or 4: the dataset records the final attempt only. That is how the history was recorded, not an error in a record (the app's own deliveries log every attempt) |

**What the data-quality findings changed:**
- Letter grades disagree with scores about 78% of the time, so scores are excluded from analytics.
- About 88% of activity is more than two weeks outside its term, so engagement is shown as indicative only and kept out of the forecast.
- Completed enrollments in open terms still count as seats, so open terms compare like-for-like with past terms.

## 3. Analytics and forecasting

**Metric definitions live in SQL views (migration 0002)**, so every screen and the forecast use the same numbers.
- **Demand includes the waitlist.** Otherwise demand can never exceed capacity, and a forecast built on it under-predicts exactly where it matters.

**Trend comparisons are seasonal, two ways.** Spring runs busier than Fall, so a term is compared with the same season: a year earlier, and the average of that season over the two previous years. One year can be unusual (a cancelled section, a one-off cohort); the two-year average shows whether a change is a trend. It is shown only when two earlier years of the season exist. For a course, a year it didn't run has no demand: it is left out (otherwise a course that skipped a year would look like it doubled). Comparisons are computed in the browser from the per-term figures the API already returns, so the API stays a source of facts, not of one particular view.

**A program's courses are derived, not declared.** The dataset has no curriculum table, so the program page lists its department's courses first and, behind a toggle, the other courses its students take (seat or waitlist, any term), with how many of its students took each. That is honest about the data and still answers "what do this program's students study"; with real data, a curriculum table would drive the first list instead.

**Search shows the catalog's size and every match count.** The page lists at most 30 results, so the API also returns how many courses and programs match (by the same rule as the list) and how many the catalog holds, and the page says when only some are listed.

**Breadcrumbs carry the way the user came.** Each drill-down link passes the trail so far in the navigation state, so *Trends › Computer Science › CS 110* and *Search › CS 110* both lead to the same course page with the right way back; nothing is stored, and a page opened from a bookmark shows its usual parents instead.

**Long logs are paged on the API** (`limit` and `offset` on deliveries, attempts and LMS rejects): the page asks for one row more than it shows to know whether there are more, and "Load all" fetches in pages of at most 500, so no request is unbounded.

**Department drill-down.** `/trends/departments/{id}` returns the department's per-term totals and each of its courses per term, from the same views; the course figures add up to the department's (a database test checks it).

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

- The shrinkage model almost collapses to the pooled rate (16.7% against 16.6%): the data estimates very strong shrinkage, which is itself evidence that courses don't genuinely differ.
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

**Reproducing the figures.** The backtest numbers are on the Forecast page (*How the model was chosen*). The data figures used in this document and in [PROGRESS.md](PROGRESS.md) come from queries like these (`make psql`):

```sql
-- fill rate per term (seats taken / capacity): about 40-49%
SELECT t.term_name, round(sum(m.seats_taken)::numeric / sum(m.capacity), 3) AS fill_rate
FROM analytics.mv_section_enrollment m JOIN core.terms t USING (term_id)
GROUP BY t.term_name, t.term_seq ORDER BY t.term_seq;

-- sections over capacity, and under 30% full (11 and 44 of 240)
SELECT count(*) FILTER (WHERE seats_taken > capacity)       AS over_capacity,
       count(*) FILTER (WHERE seats_taken < 0.3 * capacity) AS under_30_pct,
       count(*)                                             AS sections
FROM analytics.mv_section_enrollment;

-- share of graded enrollments whose letter grade contradicts the score (about 78%),
-- and of workbook activity more than 14 days outside its term (about 88%), in the latest workbook load
WITH b AS (SELECT max(load_batch_id) AS id FROM etl.load_batch
           WHERE status = 'succeeded' AND source_file <> 'test.xlsx')
SELECT round(100.0 * count(*) FILTER (WHERE rule_code = 'GRADE_SCORE_MISMATCH')
             / (SELECT count(*) FROM core.enrollments WHERE final_grade IS NOT NULL AND final_score IS NOT NULL), 1)
         AS grade_score_mismatch_pct,
       round(100.0 * count(*) FILTER (WHERE rule_code = 'ACTIVITY_OUTSIDE_TERM')
             / (SELECT count(*) FROM core.student_activity WHERE source = 'dataset'), 1)
         AS activity_outside_term_pct
FROM etl.dq_issue, b WHERE load_batch_id = b.id;
```

## 4. Integration with an external system

| Decision | Why |
|---|---|
| **Transactional outbox:** publishing writes a row in the same transaction as the request; a worker delivers it | User requests never wait on, or fail because of, the SIS; nothing is lost if the SIS or the worker is down |
| **Deterministic idempotency key per forecast run**, unique in the outbox and required by the SIS | Publishing twice is one delivery here and at the SIS. A retry after a timeout gets the stored result back instead of creating a duplicate. |
| **`FOR UPDATE SKIP LOCKED` claims with a lease** (`locked_until`) | Several workers never take the same row; a crashed worker's rows are reclaimed when its lease expires |
| **Retry policy:** retry 408, 429, 5xx and timeouts with exponential backoff (equal jitter, honoring Retry-After); fail fast on other 4xx such as 409 and 422 | Retries that can succeed, without hammering a server that is recovering; client bugs surface at once |
| **One `integration.events` row per attempt**, in the dataset's `Integration_Events` shape | The app's history sits next to the dataset's and can be compared directly |
| **Mock SIS as a separate standard-library service**, with its own storage and token, and failures injectable at runtime | A real network boundary; failure behavior (including slow successes) can be demonstrated live |

**Inbound: student activity from the LMS** (the second external system, the opposite direction):

| Decision | Why |
|---|---|
| **Pull with a cursor** (`GET /activity?after=…`), stored in `integration.sync_state` | The common shape of LMS event feeds; the consumer controls the pace, and a backlog is paged through in bounded runs (20 pages of 200 per run) |
| **Store the page and move the cursor in one transaction** | A crash between the two can't skip a page or count it twice: effectively exactly-once over an at-least-once feed |
| **Idempotent insert on `(source, external_id)`** | The LMS may repeat events (the mock does it on purpose); a repeat inserts nothing and is counted as a duplicate |
| **Map the LMS's identifiers** (student number, SIS section id) to ours, and **quarantine** what doesn't map or validate in `integration.inbound_rejects` with the reason | One bad event never blocks a page; operators see exactly what was refused and why |
| **Separate id range for LMS rows** (from 1,000,000,000), enforced by a check constraint; the workbook's ids are validated to stay below it | Reloading the workbook can never overwrite a synced event, and the load's "missing from file" report only compares workbook rows |
| **Same retry classification and backoff as the SIS worker**; one `integration.events` row per page that returned data or failed (empty polls aren't logged) | One policy to reason about; the attempt log stays readable |
| **Advisory lock** around a run | The background service and an admin's **Sync now** never overlap |
| **Its own service** (`lms-sync`), not a thread in the SIS worker | A slow or failing LMS can't delay SIS deliveries; each scales and restarts on its own |

**Landing zone: new data through Azure Blob Storage**

| Decision | Why |
|---|---|
| **Object storage as the entry point**, not an upload straight into the ETL | The file is kept durably whatever happens next; any tool that can write a blob (AzCopy, Data Factory, a partner's SFTP) can deliver data, not only the app; a load can be replayed from the stored file |
| **Event Grid *BlobCreated* events on a Storage Queue**, not polling only and not an Event Grid webhook | The queue decouples delivery from processing: events wait while the ingest service is down, and a message is invisible to others while one replica works on it. A webhook would need a public endpoint and would lose events while the service is down. |
| **The upload API sends the same event itself locally** (`INGEST_SEND_EVENTS`), in Event Grid's schema and Base64 encoding | Azurite has no Event Grid. The consumer can't tell the difference, so the code path tested locally is the one used in Azure; in Azure the setting is turned off and Event Grid sends them. |
| **A periodic scan of `incoming/`** next to the events | Events can be lost (subscription misconfigured, queue cleared). The scan turns a lost event into a delay of at most 5 minutes instead of a missing load. |
| **One row per `(blob name, ETag)`, claimed before work** | At-least-once events and the scan can announce the same file several times; it is loaded once |
| **A full workbook, or one data type** (CSV, or XLSX with that sheet) | Planning staff often have one table to change (this term's enrollments), not a whole snapshot. A CSV is what other systems export. The data type comes from the upload, or from the folder (`incoming/enrollments/`) for files written by other tools, so nothing has to be guessed from the content. |
| **One data type is validated against the stored data, inside the load's transaction and lock** | Its parents are in the database, not the file. Reading them before taking the lock would let another load change them between the check and the write. Unique values are checked against stored rows so a clash is a rejected row with a reason, not a failed load. |
| **Rules run over the stored data plus the new rows; rejections of untouched tables carry over** | Every page that shows data quality reads the latest batch. A partial batch with only its own findings would make the Operations page show a handful of findings after a 3-row upload; this way the latest batch always describes the whole dataset. |
| **Upsert by id, no deletes, no "missing" counts** for one data type | A file of one type is a set of changes. Deleting rows absent from it would turn every partial upload into a mass delete; reporting them as missing would be noise. |
| **Files load in the order received** (the claim waits for older pending files) | Two uploads of the same rows must end with the later one's values. Arrival order is the only version a file has here; production feeds would carry the source's own version instead (see [OVERVIEW › Production-scale data sync](OVERVIEW.md#production-scale-data-sync)). |
| **Skip only a file identical to the latest load** (same hash and data type) | Skipping any file seen before would break versioning: re-uploading last week's file after a newer one must restore last week's values, so it is loaded. Identical to the latest load, it would change nothing. |
| **Forgiving sheet and column names; errors name the closest match** | The most common reason a file fails is a renamed sheet or header. Matching ignores case, spaces and underscores; anything still missing is reported with the nearest name found, before anything is stored. |
| **Delete the event only after the file is finished**; give up after 5 attempts | A crash mid-load retries automatically; a file that can never load stops being retried and is shown as failed with the reason. A waiting file whose blob was deleted is failed by the scan, so the order rule can't block later files. |
| **Move files to `processed/` or `failed/`** with the ingestion id in the name | The container itself shows what happened; `incoming/` holds only work still to do |
| **The same `load_file` as `make etl`** | One pipeline: the validation, rules, transaction and advisory lock are shared, so a file from the landing zone can't be treated differently |
| **A new forecast after each successful load that changed rows**, then summaries | New data should show up in the forecast without someone remembering to run it (`INGEST_RUN_FORECAST=false` turns it off); a load that changed nothing needs none |
| **nginx allows 30 MB on the upload route only** | The API's limit is 25 MB with its own clear 413; nginx's default 1 MB would have cut larger files off first with a bare error page. Other routes keep the default. |
| **Azurite locally, the Azure SDK in code**; connection string or managed identity | The same code against the emulator and Azure; in Azure no storage key needs to be in `.env` |
| **Its own service** (`ingest`) | A long load can't delay SIS deliveries, the LMS sync or API requests |

**Plain-language features: an LLM, local by default (Ollama)**

| Decision | Why |
|---|---|
| **Tool calling over read-only functions**, not text-to-SQL | The model never writes queries: it can only call 9 functions with typed arguments, each a wrapper around queries the pages already use. Nothing it asks for can change data, run an expensive query or reach a table it shouldn't. |
| **Aggregates only, no personal data in any tool** | Whoever asks (admin or analyst), no names, emails, student numbers, rosters or instructors are sent to the model. The masking rules can't be bypassed through the assistant. |
| **Summaries from facts computed in SQL** | The model only words the numbers; every figure can be traced, and the tests check the facts rather than the prose |
| **Answers list the tools behind them, linked to the pages** | A reader can check a figure on the page it came from; generated text is labeled as such |
| **Every interaction recorded** (`ai.interactions`) with tools, tokens, latency and request ID | Answers can be reviewed, costs measured, and the per-user budget enforced |
| **30 requests per user per hour; 6 tool rounds per question; results trimmed** | Bounds cost and latency; a model that loops on tools stops with a clear message |
| **A local open-weights model served by Ollama, by default** (`qwen2.5:7b`) | Azure OpenAI wasn't an option. Ollama runs in Compose, needs no account and costs nothing, and no data leaves the server, so a reviewer can run the whole feature. Qwen 2.5 7B is good at tool calling for its size and fits in about 8 GB of RAM; `qwen2.5:3b` for small machines. |
| **One client for every provider, in the OpenAI chat-completions format** | Ollama, vLLM, LM Studio, OpenAI and Gemini's compatible endpoint all speak it, and Azure OpenAI differs only in URL and header; changing provider is `LLM_PROVIDER` / `LLM_BASE_URL` / `LLM_MODEL`, not code. A provider with its own format (Anthropic's Messages API) would be one adapter behind the same `Chat` function. |
| **Opt-in Compose profile (`make ai`)** | The model is a few GB; the core stack stays light and starts without it, and the pages say how to turn it on |
| **A time budget per question, and a longer proxy timeout for the LLM routes only** | A local model on a CPU can need minutes; nginx's 30 s answered the browser with a bare 504 while the API was still working. The question's 300 s budget is enforced in the API (no round starts, and no call waits, past it), and nginx waits 330 s on those three routes only. |
| **Readiness is checked, not assumed** | `/features` asks Ollama for its models (cached 30 s): the pages and the ingest service know whether the model is there before a user waits on a call that can't succeed |
| **Context raised to 16,384 tokens; temperature 0.2** | Ollama's default context would silently cut off the tool definitions and results; a low temperature keeps answers to the figures. Azure gets no sampling parameters, since newer deployments reject them. |
| **REST with the standard library**, not an SDK | One endpoint is called; no extra dependency or version coupling, and the request is easy to read and test against a local stand-in |
| **Off when `LLM_PROVIDER` is empty** | The rest of the app is unaffected; the pages say what to set |

## 5. Security

| Area | Implementation |
|---|---|
| **Authentication** | Users in Postgres. Passwords hashed with scrypt (N=2^14, r=8, p=1, per-password salt, versioned format so the next login rehashes when parameters change). |
| **Sessions** | Server-side. A 256-bit random token in an HttpOnly, SameSite=Strict cookie (Secure with HTTPS); only its SHA-256 is stored. Idle (30 min) and absolute (8 h) expiry. Logout, deactivation, password change and reset revoke sessions immediately. A JWT was rejected because it can't be revoked before it expires. |
| **CSRF** | Per-session token required in a header on every POST and PATCH, on top of SameSite=Strict |
| **API keys** (programmatic access) | `Authorization: Bearer eik_<prefix>_<secret>`, 32 random bytes; only the SHA-256 is stored and the key is shown once. Scoped (`read` = GET only, `write`), always expiring (≤ 365 days), revocable; deactivation and an admin's password reset revoke them. A key has its owner's role, so masking and admin-only rules apply unchanged. Keys can't manage keys, users or the audit log, or sign out (session only), so a leaked key can't entrench itself. No CSRF token: a browser never attaches an Authorization header on its own. Usage recorded per key (at most once a minute); nginx limits each key to 20 requests a second, keyed by the public prefix so secrets never sit in nginx memory. An Authorization header always wins over a cookie, so a bad key is a 401, never a silent fallback to the browser session. |
| **Brute force** | Lockout after 5 failures for 15 minutes; nginx limits sign-in to 10 a minute per IP; one generic error message; a dummy hash is checked for unknown accounts so timing doesn't reveal which accounts exist |
| **Passwords** | At least 12 characters, no composition rules, a short list of the most common passwords and the email name blocked (NIST SP 800-63B; a production system would check a breached-password corpus). Admin-set passwords are temporary and must be changed at first sign-in. |
| **Authorization** | Every `/api/v1` route needs a session with a current password. Admin-only: publish, retry, users, audit. Checked in the API on every request (the UI only hides controls). An admin can't remove their own admin access, and the last admin can't be removed. |
| **Personal data** | Student names, emails and numbers are masked for analysts; full details are for admins, and each view is written to the audit log. The same applies to the data-quality Excel export (`GET /ops/data-quality/{rule}/export`), which also writes values starting with `=` as text so a crafted value can't become a formula. |
| **Audit** | Sign-ins, failures, lockouts, password and user changes, roster views, API keys, uploads to the landing zone: who, when, IP, request ID |
| **Landing zone** | Uploads are admin only, checked (extension, zip signature, 25 MB) before storing, named by the server, never overwrite; files are parsed only by the validating pipeline. In Azure, a managed identity with *Storage Blob Data Contributor* and *Storage Queue Data Message Processor* instead of an account key. |
| **LLM** | With the default local model nothing leaves the server; with a hosted one, only the question and aggregated tool results are sent; tool output is described to the model as data, not instructions, and the model can't act beyond read-only functions, so prompt injection can at worst produce a wrong answer, which is recorded with its sources |
| **Transport and browser** | CSP (scripts only from the app's own origin, no framing), nosniff, frame denial, referrer policy. `/metrics` isn't exposed through nginx. |
| **Secrets** | Only in `.env` (git-ignored). The DB password is URL-encoded into the connection string, and SIS token comparison is constant-time. Containers run as non-root. |
| **Injection** | Parameterized queries throughout; user `%` and `_` escaped in search patterns; request IDs validated before they are logged |

**Production next steps:**
- TLS termination with `SESSION_COOKIE_SECURE=true`
- SSO via the institution's identity provider (OIDC), keeping local accounts for break-glass access
- a secrets manager instead of `.env`
- breached-password checks
- MFA for admins
- for API keys: per-key IP allow-lists, and OAuth client credentials for service-to-service access through the identity provider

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
- LMS sync: shard the feed by course or term with one cursor per shard, or switch to the LMS's webhooks with this pull as the reconciliation path.
- Landing zone: several ingest replicas share the queue safely (message visibility plus the ingestion claim, which also keeps the order received); large files can go straight from the client to blob storage with a short-lived SAS URL instead of through the API.
- **Production-scale data sync** (a bulk first load, then CDC, vendor change feeds, incremental files or a bulk ingestion API; versions taken from the source; set-based validation in staging tables; history and deletes): see [OVERVIEW › Production-scale data sync](OVERVIEW.md#production-scale-data-sync).
- Assistant: stateless calls; scale with the deployment's quota or several deployments behind API Management.

**Forecasting:**
- Run as a scheduled job with a model registry and stored backtests.
- With richer history, add hierarchical or time-series models as further candidates; the backtest-selection framework stays.

**Operations:** Kubernetes with Helm; managed Postgres with point-in-time recovery; centralized logs (Loki or ELK) and Prometheus with Grafana and alerting.

## 7. Monitoring and logging

- **Logs:** structured JSON logs to stdout with the request ID on every line, carried from nginx through the API, outbox and worker to the SIS.
- **Metrics:** Prometheus metrics for request rate and latency per route, plus database-derived state (ETL freshness, data quality, outbox backlog and age, attempt outcomes, LMS sync freshness and volumes, landing-zone uploads and the oldest waiting, assistant requests and tokens, forecast accuracy, auth activity).
- **Prometheus and Grafana** run in an opt-in Compose profile, so the core stack stays light. Both bind to localhost; Grafana has sign-up and anonymous access off.
- **Alerts:** 21 rules, grouped by area and severity (critical: act now; warning: act today; info: worth knowing):

| Group | Alerts |
|---|---|
| Availability | `EnrollmentApiDown`, `EnrollmentDatabaseUnreachable`, `EnrollmentApiHighErrorRate` (>5% 5xx), `EnrollmentApiSlow` (p95 > 1 s) |
| Data pipeline | `EtlLastLoadFailed`, `EtlStale` (>24 h), `EtlNeverSucceeded`, `EtlRowsRejected` |
| Integration | `SisDeliveryBacklogOld` (>15 min), `SisDeliveriesFailed`, `SisRetriesElevated`, `LmsSyncStale` (no fetch for 10 min), `LmsSyncFailing` (5 in a row), `LmsRejectsHigh` (>10% of events) |
| Forecast | `ForecastStale` (>7 days), `ForecastAccuracyDegraded` (WAPE > 30%) |
| Security | `FailedSignInsSpike` (>50 in 24 h), `AccountsLocked` |
| Landing zone and assistant | `IngestionFailed` (an upload failed in 24 h), `IngestionStuck` (one waiting > 15 min), `AssistantFailing` (> 5 failed requests in 24 h) |

- **`for:` durations are short** so alerts can be shown live; production would lengthen them to avoid noise.
- **Why these alerts:** they are based on outcomes people care about (stale data, stuck deliveries, errors users see) rather than causes such as CPU use.
- **Dashboard as code:** `ops/grafana/make_dashboard.py` generates the dashboard JSON; both are in the repo, and Grafana loads the JSON read-only, so it can't drift from version control. CI and `make lint` fail if the JSON is out of date with the script, or if an alert or panel uses a metric the API doesn't export (`ops/check_metrics.py`), since a renamed metric otherwise fails silently: the alert never fires, the panel shows "No data".
- **Health and readiness:** `/health` and `/ready` endpoints gate Compose start-up.
- **Operations page:** shows the same snapshot for people.

See [RUNBOOK.md](RUNBOOK.md) for using these to troubleshoot.

## 8. Testing approach

Every test file, and what it covers, is in [TESTING.md](TESTING.md).

| Level | What | Where |
|---|---|---|
| Unit (no database) | Every validation check and quality rule; LMS event mapping and every kind of rejected event; the pipeline on the real workbook (known issue counts); the forecast models, backtest selection and no-leakage guarantee; retry classification and backoff; password policy; masking; API error shape, request IDs, sign-in requirement; metrics output; landing-zone event parsing and filtering, redelivery and blob names; the LLM client (Ollama, OpenAI-compatible, Azure) against a local stand-in server; the assistant's tool loop; "not configured" responses | `backend/tests/unit` |
| Database | Idempotent reload and full rollback on failure. Every API area: search and its totals, history, drill-down, a program's courses, trends, forecast. Outbox and worker with a scripted SIS (retry→success, exhaustion, no retry on 409). LMS sync with a scripted LMS (paging, repeats, rejects, backoff and recovery on the same cursor, nothing kept from a failed page), run alongside the real sync service without disturbing it. Auth: generic errors, cookie flags, CSRF, lockout, forced password change, logout, role checks, masking and audit, user lifecycle. Landing zone with an in-memory store: duplicate, repeated event, invalid file, scan, retries and giving up, the upload API. Assistant with a scripted model: answers from tools, no student data sent, tool errors, the round limit, summaries from facts, not configured, rate limit. | `backend/tests/integration` |
| Frontend (unit and component) | Vitest and Testing Library in jsdom: formatting helpers; the API client (URLs, CSRF only on writes, error shape and request ID, session-expiry handling, 204); badges and stat tiles; the auth provider (including a regression test for sign-out); the sign-in page (disabled button, error messages, rate-limit message, success); the search page's counts | `web/src/**/*.test.ts(x)`, `make web-test` |
| End to end (browser) | Playwright in Chromium against the full stack: sign-in required and wrong password refused; fuzzy search, course page, section drill-down with unmasked roster; the search counts, and a program's course list drilling into a course; trends and ops; run a forecast, publish it and wait for SIS delivery and its attempt log; analyst masking, no publish button, no user admin; sign-out ends the session. Dedicated `e2e-*` accounts are (re)created by `make e2e` with a random password each run. | `e2e/`, `make e2e` |
| End to end (failure modes) | Real Postgres, worker and mock SIS under injected failures, timeouts and payload conflicts | manual during development, recorded in `docs/ai/DEVELOPMENT_LOG.md` |
| Load | k6, through nginx like a browser: search → course → history and sections → section and roster → program → trends → forecast (→ ops for one visit in five). One shared session, think time between pages, thresholds on error rate and on p95 per endpoint; the summary lists median, p95, p99 and max per endpoint. | `load/api.js`, `make load` |
| CI | ruff, mypy (blocking), API-types drift check, unit tests, migrations, load, forecast, second-load no-op check, database tests, frontend tests, type check and build, Docker builds, `nginx -t`, Prometheus rules check, dashboard-generator and metric-name checks, then the browser smoke test and a 20-second load test against the composed stack (reports, traces and videos uploaded on failure) | `.github/workflows/ci.yml` |

**Not yet covered:**
- component tests for the chart and table pages (the browser smoke test covers them on the main path)
- cross-browser runs: the smoke test uses Chromium only
- load tests of the write paths (forecast runs, publishing) and soak tests

## 9. Known limitations

- **Generated types cover shapes, not values:** a field typed `number` can still hold a value the UI doesn't expect; request bodies are typed but the client's endpoint paths are still written by hand.
- **No Alertmanager:** alerts are visible in Prometheus and on the Grafana dashboard, but not sent anywhere. Production would add Alertmanager routing to email, Slack or on-call paging, with grouping and silences.
- **Long-term storage:** Prometheus keeps 15 days locally; long-term storage would use remote write (Thanos, Mimir).
- **Synchronous forecast runs:** they take well under a second here; at scale they would become a queued job.
- **LMS sync is pull-only and one-way:** it doesn't push rosters to the LMS (the mock reads its roster from the workbook at start-up), and an event the LMS later corrects or deletes is not updated here.
- **Load-test numbers are machine-specific:** the thresholds (p95 < 500 ms for reads, 800 ms for search at 20 users) are a guard against regressions, not a capacity figure; CI uses looser limits because shared runners vary.
- **Test accounts:** `make e2e` keeps `e2e-admin@example.edu` and `e2e-analyst@example.edu`, and `make load` keeps `load-analyst@example.edu`, in the database (password rotated every run, never stored). On a shared deployment, deactivate them on the Users page or run the suite only against disposable environments.
- **One data type is validated in memory against the whole stored dataset**, and versions are by arrival order: right for this size and for files from people; a large feed would validate set-based in staging tables and take versions from the source.
- **No row-level history:** an updated row holds its new values; the old ones are in earlier batches' raw rows, and an earlier file can be re-uploaded to restore them.
- **No Event Grid locally:** the upload API sends the event itself; a blob written into `incoming/` by another tool is found by the scan, within 5 minutes.
- **Generated text can be imperfect:** answers and summaries are grounded in tool results and computed facts and list their sources, but the wording comes from a model; important figures should be checked on the linked pages.
- **Assistant cost** is capped per user, not per deployment; token use is exported as a metric.
- **No Azure call in the test suite:** storage tests use an in-memory store with the same interface, assistant tests a scripted model; the SDK calls run against Azurite in the running stack.
- **A program's courses are derived, not a curriculum:** the program page lists its department's courses and the others its students take; with a curriculum table it would list required courses.
- **Rules use fixed thresholds:** identical meeting patterns for double-booking (no overlap check), 180 days for an implausible registration date, 14 days of activity grace, 12 credits for part-time load; findings move with them.
- **Synthetic data:** the forecast conclusions are about this dataset.
