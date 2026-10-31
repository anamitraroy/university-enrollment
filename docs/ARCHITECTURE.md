# Architecture

## System overview

PostgreSQL is the shared contract between every component. The browser talks only to nginx; only background services call the external systems: the worker pushes forecasts to the SIS, and the LMS sync pulls student activity from the LMS. Two Azure services are optional: Blob Storage with a Storage Queue as the landing zone for new workbooks (Azurite locally), read by the ingest service; and an LLM for plain-language answers and summaries: a local open-weights model served by Ollama (`make ai`), or a hosted API.

```mermaid
flowchart LR
    subgraph Client
        B[Browser<br/>React app]
    end
    subgraph Edge
        N[nginx<br/>static files · /api proxy<br/>request ID · CSP · login rate limit]
    end
    subgraph Backend["Backend image (one codebase, several commands)"]
        API[API<br/>FastAPI]
        W[Worker<br/>outbox delivery]
        LS[LMS sync<br/>cursor · map · validate]
        M[migrate<br/>Alembic + bootstrap admin]
        E[ETL<br/>validate · flag · load]
        F[Forecast<br/>backtest · predict]
        I[Ingest<br/>events · scan · load]
    end
    subgraph Data
        PG[(PostgreSQL 16<br/>raw · etl · core · analytics<br/>integration · auth)]
    end
    subgraph External
        S[Mock SIS<br/>own service and storage]
        L[Mock LMS<br/>activity feed, own storage]
    end
    subgraph Optional["Optional services"]
        AZ[(Blob Storage · Storage Queue<br/>Azurite locally)]
        AO[LLM<br/>Ollama, or a hosted API<br/>chat + tool calling]
    end
    X[/Excel workbook/]
    P[Prometheus<br/>21 alert rules]
    G[Grafana<br/>provisioned dashboard]

    B -- HTTPS, session cookie --> N
    N -- /api --> API
    API <--> PG
    X --> E --> PG
    M --> PG
    F <--> PG
    W <-- claim, record attempts --> PG
    W -- POST + Idempotency-Key --> S
    LS -- GET ?after=cursor --> L
    LS <-- rows, rejects, cursor --> PG
    API -- upload blob · BlobCreated event --> AZ
    AZ -- events, incoming/ --> I
    I <-- ingestions, load, forecast --> PG
    API -- question + tool results --> AO
    P -. scrape /metrics every 15 s .-> API
    G -. PromQL .-> P
```

**Start-up order** (each step waits for the one before it to succeed):

```mermaid
flowchart LR
    db[(db healthy)] --> migrate --> etl --> forecast --> api[api healthy] --> web
    migrate --> worker
    sis[mock-sis healthy] --> worker
    migrate --> lmssync[lms-sync]
    lms[mock-lms healthy] --> lmssync
    migrate --> ingest
    azurite[azurite healthy] --> ingest
```

## Data flow and layers

```mermaid
flowchart TB
    X[/Workbook: 10 sheets/] --> EX[extract<br/>sheet and column check]
    EX --> RAW[(raw.source_row<br/>every row as received, per batch)]
    EX --> V[validate<br/>types · required · allowed values · ranges · keys · FKs]
    V -- rejected rows --> DQ[(etl.dq_issue)]
    V --> T[derive<br/>season, term order]
    T --> Q[quality rules<br/>37 checks: flag, for review, or correct]
    Q -- findings --> DQ
    Q --> CORE[(core.*<br/>typed, constrained entities)]
    CORE --> MV[(analytics materialized views<br/>section · course · department · program × term)]
    MV --> FC[forecast engine]
    FC --> FR[(analytics.forecast_run / result)]
    MV --> API[API]
    FR --> API
```

The whole load (raw rows, upserts into `core`, findings and the view refresh) is **one transaction under an advisory lock**. A failed load leaves the data as it was (its batch row is marked failed). Loading the same file again inserts and updates nothing in `core`; it is still recorded as a new batch with its own raw rows and findings.

## Data model

```mermaid
erDiagram
    DEPARTMENTS ||--o{ PROGRAMS : offers
    DEPARTMENTS ||--o{ COURSES : owns
    DEPARTMENTS ||--o{ INSTRUCTORS : employs
    PROGRAMS ||--o{ STUDENTS : enrolls
    TERMS ||--o{ SECTIONS : schedules
    COURSES ||--o{ SECTIONS : "runs as"
    INSTRUCTORS ||--o{ SECTIONS : teaches
    SECTIONS ||--o{ ENROLLMENTS : contains
    STUDENTS ||--o{ ENROLLMENTS : holds
    SECTIONS ||--o{ STUDENT_ACTIVITY : logs
    STUDENTS ||--o{ STUDENT_ACTIVITY : performs
    TERMS ||--o{ FORECAST_RUN : targets
    FORECAST_RUN ||--o{ FORECAST_RESULT : produces
    FORECAST_RUN ||--o| OUTBOX : "published as"
    OUTBOX ||--o{ INTEGRATION_EVENTS : "one row per attempt"
    LOAD_BATCH ||--o{ DQ_ISSUE : finds
    LOAD_BATCH ||--o{ RAW_SOURCE_ROW : keeps
    USERS ||--o{ SESSIONS : has
    USERS ||--o{ API_KEYS : owns
    USERS ||--o{ AUDIT_LOG : "acts in"
    USERS ||--o{ INGESTIONS : uploads
    INGESTIONS |o--o| LOAD_BATCH : "loaded as"
    INGESTIONS |o--o| FORECAST_RUN : "then forecast"
    USERS ||--o{ AI_INTERACTIONS : asks

    DEPARTMENTS { int department_id PK
                  text department_code UK
                  text department_name }
    PROGRAMS { int program_id PK
               int department_id FK
               text program_code UK
               text degree_level }
    COURSES { int course_id PK
              int department_id FK
              text subject_code
              int course_number
              text search_text "trigram index" }
    TERMS { int term_id PK
            text term_name UK
            text season "derived"
            int term_seq "derived, UK"
            text status }
    SECTIONS { int section_id PK
               int course_id FK
               int term_id FK
               int instructor_id FK
               int capacity }
    STUDENTS { int student_id PK
               text student_number UK
               text email UK
               int program_id FK }
    ENROLLMENTS { int enrollment_id PK
                  int student_id FK
                  int section_id FK
                  text enrollment_status
                  text final_grade "cleared on open terms" }
    INSTRUCTORS { int instructor_id PK
                  int department_id FK
                  text rank }
    STUDENT_ACTIVITY { int activity_id PK "LMS rows from 1e9"
                       int section_id FK
                       timestamptz event_at
                       text source "dataset or lms"
                       text external_id "LMS event id" }
    SYNC_STATE { text source PK
                 text cursor
                 int consecutive_failures
                 timestamptz next_attempt_at }
    INBOUND_REJECTS { bigint reject_id PK
                      text external_id
                      text reason
                      jsonb payload }
    FORECAST_RUN { bigint forecast_run_id PK
                   text model_name
                   jsonb backtest
                   text status }
    FORECAST_RESULT { bigint forecast_run_id FK
                      text entity_type
                      int entity_id
                      numeric predicted
                      text risk_flag }
    OUTBOX { bigint outbox_id PK
             text idempotency_key UK
             jsonb payload
             text status
             int attempts
             timestamptz locked_until "lease" }
    INTEGRATION_EVENTS { bigint integration_event_id PK
                         text source "dataset or app"
                         text idempotency_key
                         int attempt_number
                         text result }
    LOAD_BATCH { bigint load_batch_id PK
                 char file_sha256
                 text scope "workbook or one data type"
                 text status
                 jsonb stats }
    INGESTIONS { bigint ingestion_id PK
                 text blob_name "UK with etag"
                 text etag
                 char file_sha256
                 text data_type "workbook or one data type"
                 text status "queued to succeeded, duplicate, invalid, failed"
                 text trigger "upload, event or scan"
                 int attempts }
    AI_INTERACTIONS { bigint interaction_id PK
                      text kind "question or summary"
                      text question
                      text answer
                      jsonb tools "calls, arguments, outcome"
                      int prompt_tokens
                      text request_id }
    DQ_ISSUE { bigint dq_issue_id PK
               text rule_code
               text action "rejected, flagged, corrected"
               text severity "error, warning, info (for review)"
               text entity
               bigint entity_id }
    RAW_SOURCE_ROW { bigint load_batch_id FK
                     text sheet
                     int row_num
                     jsonb data }
    USERS { bigint user_id PK
            text email UK
            text role
            text password_hash "scrypt"
            int failed_login_count
            timestamptz locked_until }
    API_KEYS { bigint api_key_id PK
               bigint user_id FK
               text prefix UK "public part"
               char key_sha256 UK
               text scope "read or write"
               timestamptz expires_at }
    SESSIONS { bigint session_id PK
               char token_sha256 UK
               text csrf_token
               timestamptz expires_at }
    AUDIT_LOG { bigint audit_id PK
                text action
                jsonb detail }
```

**Analytics views** (`analytics` schema, refreshed inside the load transaction; each has a unique index so it can also be refreshed without blocking readers):

| View | Grain | Key measures |
|---|---|---|
| `mv_section_enrollment` | section | enrolled, completed, waitlisted, dropped, seats taken |
| `mv_course_term_enrollment` | course × term | sections, capacity, seats taken, demand, fill rate, drop rate |
| `mv_department_term_enrollment` | department × term | as above, summed |
| `mv_program_term_enrollment` | program × term | active students, seats taken, demand, credit hours |

Seats taken = Enrolled + Completed. Demand = seats taken + Waitlisted. Fill rate = seats taken ÷ capacity.

## Publishing a forecast to the SIS

```mermaid
sequenceDiagram
    autonumber
    actor Admin
    participant UI as React
    participant API
    participant DB as PostgreSQL
    participant W as Worker
    participant SIS as Mock SIS

    Admin->>UI: Publish to SIS
    UI->>API: POST /forecasts/{id}/publish (cookie + CSRF token)
    API->>DB: INSERT outbox (key = sis-capacity-plan-run-{id}) ON CONFLICT DO NOTHING
    API-->>UI: 202 Queued (200 if already queued)
    loop every second
        W->>DB: claim due rows FOR UPDATE SKIP LOCKED, set lease
        W->>SIS: POST /capacity-plans (Idempotency-Key, X-Request-ID)
        alt 2xx (or replay of an earlier success)
            SIS-->>W: 201 / 200 sis_reference
            W->>DB: event SUCCESS · outbox delivered
        else 429, 5xx or timeout
            SIS-->>W: error
            W->>DB: event RETRYING · retry after backoff (Retry-After honored)
        else 4xx such as 409 (not retryable) or attempts exhausted
            W->>DB: event FAILURE · outbox failed (an admin can retry)
        end
    end
    UI->>API: poll publication status
```

If a worker dies mid-delivery, its lease expires and another worker claims the row. If the SIS stored a plan but our request timed out, the retry sends the same idempotency key and gets the stored result back. Either way the SIS never ends up with two copies.

## Pulling student activity from the LMS

```mermaid
sequenceDiagram
    autonumber
    participant LS as LMS sync
    participant DB as PostgreSQL
    participant LMS as Mock LMS

    loop every 30 s when caught up, at once while a backlog remains
        LS->>DB: pg_try_advisory_lock (one run at a time) · read cursor
        LS->>LMS: GET /activity?after={cursor}&limit=200
        alt 200 page
            LMS-->>LS: events, next_cursor, has_more
            LS->>DB: map student number → student_id, SIS section id → section_id
            LS->>DB: one transaction: INSERT activity ON CONFLICT (source, external_id) DO NOTHING · rejects · attempt · cursor
        else 429, 5xx or timeout
            LMS-->>LS: error (Retry-After)
            LS->>DB: attempt RETRYING · next try after backoff · cursor unchanged
        else other 4xx
            LS->>DB: attempt FAILURE · wait the maximum backoff
        end
    end
```

Storing a page and moving the cursor happen in one transaction, so a crash can't lose or double-count a page. The LMS delivers at least once; a repeated event matches an existing `(source, external_id)` and is counted as a duplicate. LMS rows get ids from 1,000,000,000 up, a range the workbook's ids are validated to stay out of, so reloading the workbook never touches them.

## New data through the landing zone

```mermaid
sequenceDiagram
    autonumber
    actor Admin
    participant API
    participant Blob as Blob Storage (landing)
    participant Q as Storage Queue
    participant I as Ingest service
    participant DB as PostgreSQL

    Admin->>API: POST /ingestions (multipart file + data_type, cookie + CSRF)
    API->>API: admin? format for the data type, ≤ 25 MB
    API->>Blob: put incoming/[<type>/]<time>-<id>-<name>.xlsx|.csv (never overwrite)
    API->>DB: ingestion row (queued) · audit
    API->>Q: BlobCreated event (in Azure: sent by Event Grid instead)
    API-->>Admin: 202 + ingestion
    loop every few seconds, plus a scan of incoming/ every 5 min
        I->>Q: receive events (hidden from others while processed)
        I->>DB: record (blob, etag) ON CONFLICT DO NOTHING · claim queued → loading
        alt an older file is still waiting or loading
            I->>Q: release the event (offered again in 15 s)
        else claimed
            I->>Blob: download
            alt same SHA-256 and data type as the latest successful load
                I->>DB: duplicate
            else full workbook
                I->>DB: validate against the file · flag · load in one transaction (advisory lock)
            else one data type
                I->>DB: lock · read stored tables · validate against them · rules over the combined data · upsert
            end
            I->>DB: forecast if rows changed · summaries
        end
        I->>Blob: move to processed/ (or failed/ if invalid)
        I->>DB: ingestion finished
        I->>Q: delete event
    end
```

If processing raises (database down, storage unreachable), the row goes back to *queued* and the event is not deleted, so it reappears after its visibility timeout; after 5 attempts the file is marked *failed* with the reason. The scan finds files whose event was lost, oldest first, and fails waiting files whose blob was deleted (otherwise they would hold every later file back).

## A question to the assistant

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant UI as React (Ask page)
    participant N as nginx
    participant API
    participant AO as LLM (Ollama)
    participant DB as PostgreSQL

    UI->>API: GET /features (is the LLM configured, running, model downloaded?)
    API->>AO: GET /api/tags (cached 30 s)
    User->>UI: types a question
    UI->>N: POST /api/v1/assistant/ask {question} (session + CSRF, or a write API key)
    N->>API: (this route may take up to 330 s)
    API->>DB: under 30 requests this hour for this user?
    loop up to 6 rounds, within 300 s
        API->>AO: POST /v1/chat/completions (system prompt, question, earlier tool results, 9 tool definitions)
        alt the model calls tools
            AO-->>API: tool_calls (e.g. search_catalog "computer science", department_trends)
            API->>DB: run each read-only tool (aggregates only; errors go back to the model as data)
        else the model answers
            AO-->>API: answer text
        end
    end
    API->>DB: ai.interactions (question, answer, tools, tokens, latency, request ID)
    API-->>UI: answer + model + the tools used
    UI-->>User: the answer, and "Data used", each tool linked to its page
```

Summaries skip the tools: the API computes the facts in SQL, sends them in one request (no tool definitions), and stores the text on the forecast run or load batch, so the page shows it again without calling the model.

## A signed-in request

```mermaid
sequenceDiagram
    participant B as Browser
    participant N as nginx
    participant A as API
    participant DB as PostgreSQL
    B->>N: GET /api/v1/... (Cookie: enroll_session)
    N->>A: + X-Request-ID (generated if absent)
    A->>A: bind request_id to every log line
    A->>DB: session by SHA-256(token): not revoked, not expired, not idle, user active
    alt POST / PATCH
        A->>A: X-CSRF-Token must equal the session's token
    end
    A->>A: must_change_password? role check for admin routes
    A->>DB: query
    A-->>N: JSON + X-Request-ID
    N-->>B: response
```

## Observability

- **Logs:** structured JSON on stdout from every service. API lines carry `request_id`, `route`, `status`, `duration_ms`, and, when the request is authenticated, `user_id` (plus `api_key`, the key's public prefix, for API-key requests). Worker lines carry `request_id`, `outbox_id`, `attempt`. Mock SIS lines carry `request_id`. A single request ID found in the UI ("Reference: …") or the attempt log can be grepped across all services.
- **Metrics** (`/metrics`, API port only):
  - request count and latency per route
  - ETL freshness and failures
  - data-quality findings per rule
  - outbox backlog and oldest waiting delivery
  - SIS delivery attempts by result
  - LMS sync: time since the last successful fetch, failures in a row, events stored and rejected
  - landing zone: uploads in the last 24 h by outcome, the oldest one waiting; assistant requests by outcome and tokens in the last 24 h
  - forecast backtest WAPE
  - active sessions, failed sign-ins, locked accounts
- **Health:** `/health` (liveness) and `/ready` (database reachable and data loaded). Compose health checks gate start-up.
- **Operations page:** the same snapshot as the metrics, for people.
- **Prometheus and Grafana** (opt-in Compose profile `monitoring`, published on localhost only):
  - Prometheus scrapes the API every 15 s and evaluates the alert rules in `ops/prometheus/alerts.yml`.
  - Grafana starts with the data source and the *Enrollment Insights · Operations* dashboard already set up: headline status, API traffic and latency by route, error ratio, firing alerts, outbox backlog and attempt outcomes, data-quality findings, sign-in activity, LMS sync health, landing zone and assistant.
