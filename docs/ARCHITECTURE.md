# Architecture

## System overview

PostgreSQL is the shared contract between every component. The browser talks only to nginx; only the worker calls the external system.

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
        M[migrate<br/>Alembic + bootstrap admin]
        E[ETL<br/>validate · flag · load]
        F[Forecast<br/>backtest · predict]
    end
    subgraph Data
        PG[(PostgreSQL 16<br/>raw · etl · core · analytics<br/>integration · auth)]
    end
    subgraph External
        S[Mock SIS<br/>own service and storage]
    end
    X[/Excel workbook/]
    P[Prometheus<br/>15 alert rules]
    G[Grafana<br/>provisioned dashboard]

    B -- HTTPS, session cookie --> N
    N -- /api --> API
    API <--> PG
    X --> E --> PG
    M --> PG
    F <--> PG
    W <-- claim, record attempts --> PG
    W -- POST + Idempotency-Key --> S
    P -. scrape /metrics every 15 s .-> API
    G -. PromQL .-> P
```

**Start-up order** (each step waits for the one before it to succeed):

```mermaid
flowchart LR
    db[(db healthy)] --> migrate --> etl --> forecast --> api[api healthy] --> web
    migrate --> worker
    sis[mock-sis healthy] --> worker
```

## Data flow and layers

```mermaid
flowchart TB
    X[/Workbook: 10 sheets/] --> EX[extract<br/>sheet and column check]
    EX --> RAW[(raw.source_row<br/>every row as received, per batch)]
    EX --> V[validate<br/>types · required · allowed values · ranges · keys · FKs]
    V -- rejected rows --> DQ[(etl.dq_issue)]
    V --> T[derive<br/>season, term order]
    T --> Q[quality rules<br/>17 checks: flag or correct]
    Q -- findings --> DQ
    Q --> CORE[(core.*<br/>typed, constrained entities)]
    CORE --> MV[(analytics materialized views<br/>section · course · department · program × term)]
    MV --> FC[forecast engine]
    FC --> FR[(analytics.forecast_run / result)]
    MV --> API[API]
    FR --> API
```

The whole load (raw rows, upserts into `core`, findings and the view refresh) is **one transaction under an advisory lock**. A failed load changes nothing; a repeated load changes nothing either.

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
    USERS ||--o{ AUDIT_LOG : "acts in"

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
    STUDENT_ACTIVITY { int activity_id PK
                       int section_id FK
                       timestamptz event_at }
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
                 text status
                 jsonb stats }
    DQ_ISSUE { bigint dq_issue_id PK
               text rule_code
               text action "rejected, flagged, corrected"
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

- **Logs:** structured JSON on stdout from every service. API lines carry `request_id`, `route`, `status`, `duration_ms`, and `user_id` when signed in. Worker lines carry `request_id`, `outbox_id`, `attempt`. Mock SIS lines carry `request_id`. A single request ID found in the UI ("Reference: …") or the attempt log can be grepped across all services.
- **Metrics** (`/metrics`, API port only):
  - request count and latency per route
  - ETL freshness and failures
  - data-quality findings per rule
  - outbox backlog and oldest waiting delivery
  - delivery attempts by result
  - forecast backtest WAPE
  - active sessions, failed sign-ins, locked accounts
- **Health:** `/health` (liveness) and `/ready` (database reachable and data loaded). Compose health checks gate start-up.
- **Ops page:** the same snapshot as the metrics, for people.
- **Prometheus and Grafana** (opt-in Compose profile `monitoring`, published on localhost only):
  - Prometheus scrapes the API every 15 s and evaluates the alert rules in `ops/prometheus/alerts.yml`.
  - Grafana starts with the data source and the *Enrollment Insights · Operations* dashboard already set up: headline status, API traffic and latency by route, error ratio, firing alerts, outbox backlog and attempt outcomes, data-quality findings, sign-in activity.
