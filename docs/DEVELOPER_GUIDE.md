# Developer guide

How to change this project: where each kind of thing lives, the steps to add or modify it, how to query the database directly, and how to read and change the alerts. For how the parts fit together, see [OVERVIEW.md](OVERVIEW.md) and [ARCHITECTURE.md](ARCHITECTURE.md). For what each test suite covers, see [TESTING.md](TESTING.md). For what to do when something breaks, see [RUNBOOK.md](RUNBOOK.md).

**Contents**

1. [The map: where things live](#1-the-map-where-things-live)
2. [The development loop](#2-the-development-loop)
3. [Recipes: adding or changing things](#3-recipes-adding-or-changing-things)
   - [3.1 An API endpoint](#31-an-api-endpoint)
   - [3.2 A page or a part of a page](#32-a-page-or-a-part-of-a-page)
   - [3.3 A database change (migration)](#33-a-database-change-migration)
   - [3.4 A column in an existing table](#34-a-column-in-an-existing-table)
   - [3.5 A new table (a new kind of data)](#35-a-new-table-a-new-kind-of-data)
   - [3.6 A pre-computed metric (materialized view)](#36-a-pre-computed-metric-materialized-view)
   - [3.7 A data-quality rule](#37-a-data-quality-rule)
   - [3.8 A forecast model, or the forecast's logic](#38-a-forecast-model-or-the-forecasts-logic)
   - [3.9 Something the assistant can look up (LLM tool)](#39-something-the-assistant-can-look-up-llm-tool)
   - [3.10 A setting](#310-a-setting)
   - [3.11 Tests](#311-tests)
4. [Querying Postgres directly](#4-querying-postgres-directly)
5. [Alerts, metrics and the dashboard](#5-alerts-metrics-and-the-dashboard)
6. [Before you commit](#6-before-you-commit)

---

## 1. The map: where things live

| Area | Where | What's there |
|---|---|---|
| API routes | `backend/app/api/routes.py` | Catalog, courses, programs, sections, trends, forecasts, integrations, ops. One router, `api`, prefix `/api/v1`, signed-in users only. |
| | `backend/app/api/assistant.py`, `auth.py`, `landing.py` | The LLM, sign-in and users, landing zone and `/features`. |
| Read queries | `backend/app/api/repository.py` | Plain SQL (`sqlalchemy.text`) for every page. `_rows` returns a list, `_one` returns one row or raises `NotFoundError` (404). |
| | `backend/app/ops.py` | The Operations page's queries, shared with `/metrics`. |
| Response shapes | `backend/app/api/schemas.py` | Pydantic models, one per response. They are also the source of the frontend's types. |
| Auth dependencies | `backend/app/api/auth.py` | `Db` (a connection), `User` (any signed-in user or API key), `Admin` (admin role), `AdminSession` (admin, browser session only). |
| ETL | `backend/app/etl/` | `spec.py` declares every sheet and table; `sources.py` reads files; `validate.py`, `transform.py`, `quality.py` and `pipeline.py` check and derive; `load.py` writes; `run.py` is the command line. |
| Forecast | `backend/app/forecast/` | `models.py` has the candidate models; `engine.py` does the backtest, ranges and flags; `service.py` reads the inputs and stores a run; `run.py` is the command line. |
| Assistant | `backend/app/assistant/` | `ask.py` is the question loop, `tools.py` the read-only tools, `summaries.py` the plain-English summaries, `llm.py` the provider client. |
| Metrics | `backend/app/metrics.py` | Request counters and histograms, and gauges read from the database on each scrape. |
| Database schema | `backend/migrations/versions/` | Alembic migrations, 0001–0009, run in order by the `migrate` service. |
| Settings | `backend/app/core/config.py` | `Settings`, read from environment variables and `.env`. Defaults are documented in `.env.example`. |
| Frontend | `web/src/` | `App.tsx` (routes and navigation), `pages/`, `components/`, `lib/`, `api/client.ts` (every request), `api/schema.gen.ts` (generated types). |
| Monitoring | `ops/` | `prometheus/alerts.yml` (rules), `prometheus/prometheus.yml` (scraping), `grafana/make_dashboard.py` (generates the dashboard JSON), `check_metrics.py` (a lint). |
| Tests | `backend/tests/unit`, `backend/tests/integration`, `web/src/**/*.test.ts(x)`, `e2e/`, `load/` | See [TESTING.md](TESTING.md). |

**The rule of thumb.** The ETL writes the `core` tables and refreshes the `analytics` views. The forecast writes `analytics.forecast_*`. The API only reads, except for the few actions that write: running a forecast, publishing, uploads, users, API keys and assistant history. The pages only call the API.

---

## 2. The development loop

```bash
make up          # build and start everything, run migrations, load the workbook, seed a forecast
make test        # backend unit tests (no database)
make test-db     # backend tests against the running database
make web-test    # frontend tests (Vitest, in Docker)
make lint        # ruff, mypy, API-types drift, monitoring checks
make e2e         # browser test against the running stack
```

- **Backend changes.** The containers run built images, not your working copy, so run `make up` again after a change. It rebuilds what changed and restarts it. Note that `make up` also re-runs the `etl` service, which reloads the workbook in `data/` (see [6](#6-before-you-commit) and the study guide on why restarts revert uploaded edits).
- **Frontend changes with hot reload.** `make web-dev` runs Vite on http://localhost:5173 against the API from `make up`. It needs Node on your machine; `make web-test` doesn't.
- **Re-running one step.** `make migrate`, `make etl`, `make forecast`. `make etl-dry FILE=data/x.csv TYPE=enrollment` validates a file without loading it.
- **API docs.** http://localhost:8000/api/docs lists every endpoint with its request and response shapes, and lets you try them.
- **Logs.** `make logs`, or `docker compose logs api --tail 100`. Every line is JSON and carries `request_id`; ETL lines also carry `load_batch_id`.

---

## 3. Recipes: adding or changing things

Each recipe lists the files in the order you'd touch them. Most changes go down the same stack: database → ETL → query → schema → types → page → tests → docs.

### 3.1 An API endpoint

**Add one:**

1. **The query.** Add a function to `backend/app/api/repository.py` that takes `conn: Connection` and the parameters, and runs SQL with named parameters (`:id`). Never format values into the SQL string. Use `_rows` for a list and `_one(…, "course", course_id, …)` for one row; `_one` gives the 404. If the endpoint is about one entity, call its getter first (as `course_sections` calls `get_course`) so an unknown id is a 404 rather than an empty list.
2. **The response shape.** Add a Pydantic model to `backend/app/api/schemas.py`, subclassing `Schema` like the others. Use the `Literal` aliases already there (`RiskFlag`, `TermStatus`…) for fields with fixed values; they become TypeScript unions.
3. **The route.** Add it to `backend/app/api/routes.py`:
   ```python
   @api.get("/courses/{course_id}/instructors", response_model=list[CourseInstructor], tags=["courses"],
            summary="Instructors who taught the course, per term")
   def course_instructors(course_id: int, conn: Db) -> list[dict]:
       return repo.course_instructors(conn, course_id)
   ```
   - Routes on `api` already require a signed-in user. Add `admin: Admin` as a parameter for an admin-only action, as `publish_forecast` does.
   - Constrain query parameters with `Annotated[int, Query(ge=1, le=100)]`.
   - Turn domain errors into HTTP ones, as `create_forecast` turns `ForecastInputError` into 422.
   - A new router file must be added with `app.include_router(...)` in `backend/app/main.py`.
4. **The frontend types.** Run `make api-types` to regenerate `web/src/api/schema.gen.ts`. `make lint` fails if you forget.
5. **The client call.** Add a line to the `api` object in `web/src/api/client.ts`, e.g. `courseInstructors: (id: number) => get<CourseInstructor[]>(\`/courses/${id}/instructors\`)`. Import the type from `./types`, which re-exports the generated ones.
6. **Tests.** An integration test in `backend/tests/integration/test_api_db.py` using the `client` fixture: status code, shape, and a figure you can check against the workbook. Add a 404 case for an unknown id.

**Change one:** change the SQL and the schema together, run `make api-types`, then fix whatever the TypeScript compiler flags (`npm run typecheck`, or `make web-test`, which compiles). Removing or renaming a field breaks clients that use the API with keys, so prefer adding a field to changing one.

### 3.2 A page or a part of a page

**Add a page:**

1. **The component.** Create `web/src/pages/InstructorsPage.tsx`. Follow an existing page such as `ProgramPage.tsx`:
   - `useQuery({ queryKey: [...], queryFn: () => api.something(id) })` for each request. The key must include every parameter, so different ids don't share a cache entry.
   - `<TrailPage>` for the page frame and breadcrumbs.
   - `<LoadingBlock>`, `<ErrorState>` and `<EmptyState>` from `components/States.tsx` for the three states every request has.
   - `<StatTile>`, `<EnrollmentChart>` and the table styles for figures.
   - `document.title` set in a `useEffect`.
2. **The route.** Add `<Route path="/instructors" element={<InstructorsPage />} />` in `web/src/App.tsx`, and a `<NavLink>` in the header if it belongs in the navigation.
3. **Actions.** A button that changes something uses `useMutation`. On success, update or invalidate the queries it affects, as the Forecast page's Run button does (`setQueryData` for the new run, `invalidateQueries({ queryKey: ["course"] })` for the course pages).
4. **Tests.** A `*.test.tsx` next to the page. Mock the `api` functions with `vi.mock("../api/client", …)` and render inside a `QueryClientProvider` and `MemoryRouter`, as `SearchPage.test.tsx` does. Test what the user sees: the figures, the empty state and the error state.
5. **E2E, if it's a main path.** Add a step to `e2e/`.

**Add something to an existing page:** if the data is already in a response, use it. If not, add the field to the endpoint (3.1), or add a second `useQuery` for a new endpoint. Small derived values (a sum over rows, the Active term) are fine to work out in the component; anything that needs other rows from the database belongs in SQL.

### 3.3 A database change (migration)

Every schema change is a new Alembic migration. Never edit one that has already been applied.

1. **Create the file:** `backend/migrations/versions/0010_short_name.py`, following `0009_review_findings.py`:
   ```python
   """What this changes, in one line.

   Revision ID: 0010
   Revises: 0009
   Create Date: 2026-11-01
   """
   from alembic import op

   revision = "0010"
   down_revision = "0009"
   branch_labels = None
   depends_on = None


   def upgrade() -> None:
       op.execute("ALTER TABLE core.courses ADD COLUMN delivery_notes text")


   def downgrade() -> None:
       op.execute("ALTER TABLE core.courses DROP COLUMN delivery_notes")
   ```
   The migrations use plain SQL through `op.execute`, so what runs is exactly what you read.
2. **Run it:** `make migrate`, or `make up`, which runs the `migrate` service before anything else.
3. **Check it:** `make psql`, then `\d core.courses`. Check `downgrade()` too: `docker compose run --rm migrate alembic downgrade -1`, then `alembic upgrade head` again.
4. **Starting over:** `make reset` wipes every volume and rebuilds from migration 0001.

Things to remember:

- **CHECK constraints mirror the spec.** The allowed values in `spec.py` and the CHECK constraints in the migrations must agree. Change both.
- **Materialized views block some changes.** You can't drop or change the type of a column a view selects. Drop the view in the migration, change the table, and recreate the view (3.6).
- **Data migrations.** If existing rows need a value, fill it in the same migration (`UPDATE …`), before adding a `NOT NULL`.

### 3.4 A column in an existing table

Say the Courses sheet gets a new column, `delivery_notes`:

1. **Migration** (3.3): `ALTER TABLE core.courses ADD COLUMN delivery_notes text`, plus a CHECK if it has fixed values.
2. **Spec:** add `Column("delivery_notes", "str", required=False)` to `COURSES` in `backend/app/etl/spec.py`. The spec drives everything else in the ETL:
   - extraction looks for the header (matched forgivingly: case, spaces, underscores and hyphens are ignored);
   - validation applies the type, `required`, `allowed`, `min` and `max`;
   - the upsert writes it, and only rewrites rows where it changed;
   - single-type uploads read it back with the stored data (`read_current`);
   - the data-quality exports include it.
3. **The source file.** Every column in the spec must be present in the file, even when `required=False`; `required` only controls whether a cell may be blank. A file without the header is refused with "missing columns". So add the column to the workbook in `data/` (and to any CSVs you upload) at the same time.
4. **A computed column** (worked out by the ETL, not read from the file) goes in the spec's `derived` tuple instead, and is set in `transform.py` or `pipeline.py`, as `term_seq` and `season` are for terms.
5. **Rules:** if the column can be wrong in a way worth reporting, add a rule (3.7).
6. **Show it:** add it to the SELECT in `repository.py`, the field in `schemas.py`, run `make api-types`, and show it on the page (3.1, 3.2). Add it to the assistant's `_pick(...)` field list in `tools.py` if the assistant should see it.
7. **Tests:**
   - Unit tests that build small frames for a table (`tests/unit/test_quality.py`, `test_validate.py`, `test_partial_load.py`) need the new column in those frames.
   - `test_pipeline_dataset.py` checks the real workbook end to end.
   - Run `make test` and `make test-db`.

**Changing a column** (a new allowed value, a new range): change `allowed`/`min`/`max` in `spec.py` and the CHECK constraint in a migration, together. **Removing one:** remove it from the spec and from every SELECT that uses it, then drop it in a migration; drop and recreate any view that selects it first.

### 3.5 A new table (a new kind of data)

Say the workbook gets an `Advisors` sheet:

1. **Migration:** `CREATE TABLE core.advisors (...)` with its primary key, foreign keys and CHECKs, following `core.instructors` in `0001_initial_schema.py`.
2. **Spec:** add a `TableSpec` to `spec.py`:
   ```python
   ADVISORS = TableSpec(
       name="advisor", sheet="Advisors", target="core.advisors", pk="advisor_id",
       columns=(
           Column("advisor_id", "int", min=1),
           Column("department_id", "int"),
           Column("email", "str"),
       ),
       unique=(("email",),),
       fks=(ForeignKey("department_id", "department"),),
   )
   ```
   Then put it in `TABLES`. **Order matters:** parents before children, because foreign keys are checked against the rows already accepted. A table that points at students goes after `STUDENTS`.
3. **Upload label:** add `"advisor": "Advisors"` to `LABELS` in `backend/app/etl/sources.py`. An `assert` there fails at import if a table has no label. That alone makes it a data type on the Operations upload form and for `make etl TYPE=advisor`.
4. **"All ten sheets":** the full-workbook wording says ten sheets in `sources.py`, `ingest/service.py` and `web/src/components/DataUploads.tsx` (and its test). Update the count.
5. **The workbook:** a full workbook upload must now have the new sheet, or it is refused with "missing sheets". Add it to the file in `data/`.
6. **Rules, views and pages** as needed (3.6, 3.7, 3.1, 3.2).
7. **Tests:** `test_sources.py` (the sheet is found), `test_pipeline_dataset.py` (row counts), and `test_load_db.py` (load and reload are idempotent).

**Removing a kind of data** is the reverse:

- remove it from `TABLES` and `LABELS`;
- remove every query, rule and view that uses it;
- drop the table in a migration, after dropping its foreign keys and views.

The workbook may keep the sheet: sheets the spec doesn't name are ignored.

### 3.6 A pre-computed metric (materialized view)

The pages read figures from four views in `analytics`: `mv_section_enrollment`, `mv_course_term_enrollment`, `mv_department_term_enrollment` and `mv_program_term_enrollment`. They are defined in `0002_analytics_views.py` and refreshed at the end of every load by `analytics.refresh_all()`, inside the load's transaction.

**Add a column to a view, or change how one is counted:**

1. **A new migration.** Postgres can't alter a materialized view's query, so the migration does `DROP MATERIALIZED VIEW … CASCADE`, then `CREATE MATERIALIZED VIEW … WITH DATA` with the new query, then recreates its unique index. `CASCADE` also drops the views built on it. The course and department views read from `mv_section_enrollment`, so recreate those as well, in order.
2. **`downgrade()`** recreates the old definitions.
3. **Expose the column:** `repository.py` (SELECT) → `schemas.py` → `make api-types` → the page.
4. **Check it against a count from the core tables.** `docs/sql/verify_data.sql` query 4b does this for the course view and should return 0 rows.

**Add a new view:**

- create it in a migration with a unique index (needed for `REFRESH … CONCURRENTLY`);
- add its name to the array in `analytics.refresh_all()` by recreating that function in the same migration, after any view it reads from;
- don't refresh it anywhere else, so readers never see new core rows with stale figures.

**Definitions** live in the views, not in the pages: seats taken = Enrolled + Completed; demand = seats taken + Waitlisted; fill rate = seats taken ÷ capacity. If you change one, also change the assistant's system prompt in `assistant/ask.py`, which states them, and the docs.

### 3.7 A data-quality rule

Rules live in `backend/app/etl/quality.py` and run on every load, after validation, on the whole data as it will be after the load.

1. **Declare it** in `RULES`:
   ```python
   Rule("SECTION_WITHOUT_ROOM", "section", "flagged",
        "An in-person section has no room assigned."),
   ```
   - `entity` is the kind of record the finding is about. It must match a `TableSpec.name` so exports can find the record.
   - `action` is `flagged` (reported only) or `corrected` (the ETL changes the value and reports it). Rejections come from validation, not from these rules.
   - `severity` defaults to `warning`. Use `"info"` for "for review" findings, which describe a situation rather than a value that looks wrong.

   The description shows on the Operations page and in the exports, and the assistant gets it too.
2. **Check it** in the matching `check_*` function, building a boolean mask and turning it into findings with `_issues`:
   ```python
   no_room = live & (df["delivery_mode"] != "Online") & df["room"].isna()
   issues += _issues(df, no_room, "SECTION_WITHOUT_ROOM", pk, ("delivery_mode", "room"))
   ```
   The last argument lists the columns kept in the finding's `details`: what the rule saw. A correction also changes the frame and returns it, as `check_enrollments` does for `GRADE_IN_OPEN_TERM`.
3. **Thresholds** go in a named constant at the top of the file (as `ACTIVITY_GRACE_DAYS`, `REGISTRATION_WINDOW_DAYS`), with a comment saying why that value.
4. **A new `check_*` function** has to be called from `run_quality_rules`. Use the corrected frames (`out[...]`) when a rule depends on earlier corrections.
5. **Section page:** findings on a section, its enrollments or its activity show on the section page automatically (`SECTION_FINDINGS` in `repository.py`). A new entity related to sections needs adding there.
6. **Tests:**
   - `tests/unit/test_quality.py`: a small frame where the rule fires, and one where it shouldn't (the false positive you thought of).
   - `make test-db`, then compare the finding count with a SQL count in `make psql`; `verify_data.sql` query 5b lists counts per rule.
7. **Docs:** the rules table in `docs/OVERVIEW.md`, and the rule count wherever it's quoted.

**Changing a rule:** change its mask or constant, and its description if the meaning changed. Findings are recorded per load, so the next `make etl` shows the new counts. Query 5g in `verify_data.sql` shows which rules changed between the last two loads.

### 3.8 A forecast model, or the forecast's logic

**Add a candidate model.** The backtest picks the model with the lowest error, so a new model only needs to exist; nothing else chooses it.

1. **Write a class** in `backend/app/forecast/models.py` that satisfies the `Model` protocol: `name`, `description`, `fit(history) -> self`, `predict(target) -> Series`.
   ```python
   @dataclass
   class TrendRate:
       name: str = "trend_rate"
       description: str = "Pooled demand per section, adjusted by the year-on-year trend"
       rate: float = 0.0

       def fit(self, history: pd.DataFrame) -> "TrendRate":
           ...
           return self

       def predict(self, target: pd.DataFrame) -> pd.Series:
           return target["sections"].astype(float) * self.rate
   ```
   - `history` has one row per course and closed term: `course_id`, `department_id`, `course_level`, `term_seq`, `season`, `sections`, `capacity`, `demand`.
   - `target` has the same columns for the target term. `demand` there is registrations so far and must not be used.
   - Return one prediction per target row, in the same order.
2. **Register it** in `CANDIDATES`. Order matters only for ties: the earlier (simpler) model wins.
3. **Numeric fields** on the instance (`rate` above) are saved as the run's `params`, so the Forecast page shows them.
4. **Tests** in `tests/unit/test_forecast.py`: it fits and predicts on a small frame, it never reads target-term demand, and the backtest includes it.
5. **Run it:** `make forecast`, then open the Forecast page. "How the model was chosen" lists your model with its WAPE.

**Change the forecast's outputs** in `backend/app/forecast/engine.py`:

| What | Where |
|---|---|
| The 80% range (backtest error percentiles, scaled by √sections) | `interval_quantiles` and `build_forecast` |
| Recommended sections (⌈upper ÷ seats per section⌉, at least 1) | `build_forecast` |
| Risk flags (`over_capacity`: upper above seats; `under_utilized`: below `UNDER_UTILIZED_BELOW` × seats) | `_risk` and the constant at the top |
| How models are compared (WAPE, rolling origin) | `run_backtest` and `select_model` |
| Which term is forecast (earliest Planning, else Active; closed refused) | `default_target_term` in `service.py` |

A new output column needs:

- a migration on `analytics.forecast_result`;
- `_store_results` in `service.py`;
- the SELECTs in `get_forecast_run` and `course_forecast` (`repository.py`), the schemas, `make api-types` and the page;
- the assistant's `latest_forecast` tool and `forecast_facts` in `summaries.py`, if the LLM should see it;
- the SIS payload in `integration/` if the published plan should carry it.

### 3.9 Something the assistant can look up (LLM tool)

The assistant can only use the tools in `backend/app/assistant/tools.py`; it never writes SQL.

1. **Write a function** `(conn, settings, **args) -> (result, summary)` that calls a repository function and returns only the fields the model needs, chosen with `_pick(...)`. The `summary` is the short line the Ask page shows under "what it looked up". Never return student or instructor personal fields.
2. **Register it** in `TOOLS` with a description and its parameters. The description is what the model reads to decide when to use the tool, so say what it returns and when to call it.
3. **Mention it** in the "What it can look up" list on `web/src/pages/AskPage.tsx`, and give it a label in `web/src/lib/assistant.ts` (and a page link in `describeToolCall`, if a page shows the same figures).
4. **Tests:** `tests/unit/test_assistant.py` runs the loop with a scripted fake model, so no LLM is needed. Add a case where the model calls your tool, and a case with a bad argument (the error must come back to the model as data). `test_assistant_db.py` runs the tools against the real database.

Results are capped at 12,000 characters (`MAX_RESULT_CHARS`), so prefer a `limit` parameter for lists. To change the rules the model follows, edit `SYSTEM_PROMPT` in `assistant/ask.py`; for summaries, `SUMMARY_PROMPT` and the facts in `summaries.py`.

### 3.10 A setting

1. **Add a field** to `Settings` in `backend/app/core/config.py`, with a type and a default. The environment variable is the field name in capitals.
2. **Document it** in `.env.example`, with the default and a one-line explanation. Never put a real secret there.
3. **Containers:** backend containers read `.env` (`env_file` in `docker-compose.yml`). Only add it under `environment:` there if the value inside Docker must differ from `.env`, as `POSTGRES_HOST` does.
4. **In code:** read it with `get_settings().your_field`. In tests, pass a `Settings(...)` explicitly instead of relying on the environment.

### 3.11 Tests

| Kind | Where | Run |
|---|---|---|
| Backend logic, no database | `backend/tests/unit/` | `make test` |
| Backend against Postgres | `backend/tests/integration/` (fixtures: `client`, `admin_client`, `analyst_client`) | `make test-db` (stack running) |
| Frontend units and components | `web/src/**/*.test.ts(x)` | `make web-test` |
| Browser, end to end | `e2e/` | `make e2e` (stack running) |
| Load | `load/` | `make load` |

Write the test with the change: a rule with the frame it fires on, an endpoint with its 404, a page with its empty state. [TESTING.md](TESTING.md) describes each suite and its conventions.

---

## 4. Querying Postgres directly

The database runs in the `db` container (Postgres 16). The user, password and database come from `.env` (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, all `enrollment` by default except the password).

**An interactive shell inside the container** (no password needed there):

```bash
make psql
# same as: docker compose exec db psql -U enrollment -d enrollment
```

**Useful psql commands** (backslash commands need no semicolon; SQL ends with `;`):

| Command | Shows |
|---|---|
| `\dn` | Schemas: `raw`, `etl`, `core`, `analytics`, `integration`, `auth`, `ai` |
| `\dt core.*` | Tables in a schema |
| `\dm analytics.*` | Materialized views |
| `\d core.enrollments` | A table's columns, keys, indexes and constraints |
| `\d+ analytics.mv_course_term_enrollment` | A view's definition |
| `\x auto` | Wide rows one column per line when they don't fit |
| `\pset pager off` | No paging of long results |
| `\timing on` | How long each query took |
| `\q` | Quit |

**Without a shell:**

```bash
# one query
docker compose exec db psql -U enrollment -d enrollment -c "SELECT count(*) FROM core.enrollments;"
# a file (-T: no terminal, so the file can be piped in)
docker compose exec -T db psql -U enrollment -d enrollment < docs/sql/verify_data.sql
```

**From your own machine.** The container publishes `POSTGRES_PORT` (5432) on the host, so any client works (psql, DBeaver, pgAdmin, VS Code): host `localhost`, port 5432, database and user `enrollment`, and the password from `.env`. If 5432 is already taken by a local Postgres, set `POSTGRES_PORT` to another port in `.env` and run `make up`.

**Ready-made queries.** [`docs/sql/verify_data.sql`](sql/verify_data.sql) has commented, read-only queries for:

- loads and their stats;
- raw rows as they were in the file;
- the core tables, against the workbook's counts;
- the views, recomputed from the core tables;
- findings by rule, with the records behind them;
- rejected rows next to the raw file row;
- the forecast and its backtest;
- SIS deliveries, the LMS sync and uploads.

Run all of it with the command above, or paste one query at a time into `make psql`.

**Where to look for what:**

| Question | Table |
|---|---|
| What the file said | `raw.source_row` (per load: `load_batch_id`, `sheet`, `row_num`, `data` JSON) |
| What loaded, when, and what changed | `etl.load_batch` (`status`, `scope`, `stats` JSON) |
| Findings | `etl.dq_issue` (per load: `rule_code`, `action`, `severity`, `entity`, `entity_id`, `details`) |
| The current data | `core.*` |
| The figures the pages show | `analytics.mv_*` |
| Forecasts | `analytics.forecast_run`, `analytics.forecast_result` |
| Uploads | `etl.ingestions` |
| SIS and LMS | `integration.outbox`, `integration.events`, `integration.sync_state`, `integration.inbound_rejects` |
| Assistant questions and summaries | `ai.interactions` |
| Users, sessions, audit | `auth.*` |

**Be careful with writes.** Changing `core` rows by hand is undone by the next load (the workbook wins) and leaves the views stale until a refresh. To test a data change, put it in a file and load it (`make etl FILE=… TYPE=…`). If you do refresh by hand, `SELECT analytics.refresh_all();` refreshes every view in the right order. Wrap experiments in `BEGIN; … ROLLBACK;`.

---

## 5. Alerts, metrics and the dashboard

### 5.1 How it fits together

1. **The API exports metrics** at http://localhost:8000/metrics (`backend/app/metrics.py`). They come in two kinds:
   - request counters and latency histograms, updated as requests are handled;
   - gauges read from the database on every scrape by `DatabaseStateCollector`: last load, rejected rows, findings per rule, outbox, LMS sync, uploads, assistant, forecast accuracy, sign-ins. The queries are `ops.snapshot()` in `backend/app/ops.py`, the same ones as the Operations page, so the two never disagree.
2. **Prometheus** scrapes `/metrics` every 15 seconds (`ops/prometheus/prometheus.yml`) and evaluates the rules in `ops/prometheus/alerts.yml` every 15 seconds.
3. **Grafana** shows the dashboard generated by `ops/grafana/make_dashboard.py` (25 panels in five rows).
4. **No notifications.** There is no Alertmanager, so alerts are visible in Prometheus and on the dashboard but not sent anywhere. Production would add Alertmanager routing to email, Slack or paging.

### 5.2 Viewing the alerts

```bash
make up            # the app first
make monitoring    # Prometheus and Grafana (needs GRAFANA_ADMIN_PASSWORD in .env)
```

- **Prometheus alerts:** http://localhost:9090/alerts. Each rule is in one of three states:
  - *inactive*: the condition is false;
  - *pending*: true, but not yet for as long as its `for:` duration;
  - *firing*: true for at least that long.

  Expand a rule to see its expression, labels and the current value.
- **Grafana:** http://localhost:3000 (user `admin`, password from `.env`). The Enrollment Insights dashboard is the home dashboard. Its top row of status tiles (database, last load, SIS deliveries, forecast error, sessions) shows the same conditions as the main alerts.
- **The raw numbers:** `curl -s localhost:8000/metrics | grep ^enrollment_`, or run any expression at http://localhost:9090/graph.

### 5.3 Making sense of an alert

Every rule in `alerts.yml` has the same parts:

```yaml
- alert: SisDeliveryBacklogOld                                  # the name you see
  expr: enrollment_outbox_oldest_undelivered_age_seconds > 900  # PromQL: fires while this returns a value
  for: 1m                                                       # ...for at least this long
  labels: {severity: warning}                                   # critical = act now; warning = today; info = worth knowing
  annotations:
    summary: A delivery to the SIS has been waiting {{ $value | humanizeDuration }}.
    runbook: docs/RUNBOOK.md#common-problems                    # what to do first
```

- **Read the summary first;** `{{ $value }}` is the current value of the expression.
- **Then the runbook.** [RUNBOOK.md → When an alert fires](RUNBOOK.md#when-an-alert-fires) has the first action for every alert.
- **To see why it fired,** paste the `expr` without its comparison (`enrollment_outbox_oldest_undelivered_age_seconds`) into http://localhost:9090/graph and look at it over time.
- **Most alerts are about the data, not the servers.** The database-backed ones (ETL, uploads, outbox, LMS, forecast, sign-ins) also show on the Operations and Integrations pages. Those pages show the underlying rows, which is usually the quickest way to the cause.

**The 21 rules, by group:**

| Group | Alerts |
|---|---|
| availability | `EnrollmentApiDown`, `EnrollmentDatabaseUnreachable`, `EnrollmentApiHighErrorRate`, `EnrollmentApiSlow` |
| data-pipeline | `EtlLastLoadFailed`, `EtlStale`, `EtlNeverSucceeded`, `EtlRowsRejected` |
| integration | `SisDeliveryBacklogOld`, `SisDeliveriesFailed`, `SisRetriesElevated`, `LmsSyncStale`, `LmsSyncFailing`, `LmsRejectsHigh` |
| landing-zone-and-assistant | `IngestionFailed`, `IngestionStuck`, `AssistantFailing` |
| forecast | `ForecastStale`, `ForecastAccuracyDegraded` |
| security | `FailedSignInsSpike`, `AccountsLocked` |

**`for:` is short** (0–10 minutes) so alerts can be shown live; production would lengthen them. `EtlRowsRejected` fires on the supplied workbook, because it has rejected rows: that's expected, and it's an `info` alert.

**Make one fire on purpose:**

| To see | Run |
|---|---|
| SIS alerts | `make sis-failures RATE=1`, then publish a forecast; `make sis-healthy` to recover |
| LMS alerts | `make lms-failures RATE=1`; `make lms-healthy` to recover |
| API down | `docker compose stop api`; `docker compose start api` to recover |
| A failed load | `make etl FILE=data/<a broken file> TYPE=enrollment` |

### 5.4 Changing an existing alert

1. **Edit the rule** in `ops/prometheus/alerts.yml`: the threshold in `expr`, the `for:` duration, the severity or the summary.
2. **Reload Prometheus:** `make monitoring-reload`. Prometheus re-reads the files without a restart.
3. **Check it** at http://localhost:9090/alerts.
4. **Run `make lint`.** It runs `ops/check_metrics.py`, which fails if the rule uses a metric the API doesn't export. CI also runs `promtool` on the config and rules; you can run that yourself:
   ```bash
   docker run --rm -v "$PWD/ops/prometheus:/etc/prometheus:ro" --entrypoint promtool \
     prom/prometheus:v2.53.1 check config /etc/prometheus/prometheus.yml
   ```
5. **Update the runbook** row in `docs/RUNBOOK.md` if the meaning or the first action changed.

### 5.5 Adding an alert

**If the metric already exists,** add a rule to the right group in `alerts.yml`, with all five parts (name, expr, for, severity, summary) plus `runbook` where there's a first action. Then reload, lint, and add a RUNBOOK row.

**If it needs a new metric:**

1. **Request-level** (counted as requests happen): add a `Counter` or `Histogram` at the top of `backend/app/metrics.py`, and increment it where the event happens.
2. **State-level** (read from the database), which most of these are:
   - add the query to `ops.snapshot()` in `backend/app/ops.py`, so the Operations page can show it too;
   - in `DatabaseStateCollector.collect()`, yield a `GaugeMetricFamily` named `enrollment_<something>` with its help text and labels;
   - keep the query small, because it runs on every scrape (every 15 s).
3. **Name it** with the `enrollment_` prefix and a unit suffix (`_seconds`, `_total` for counters). Keep labels few and bounded, such as `status` or `rule`; never user ids or emails.
4. **Test it** in `tests/unit/test_metrics.py`: the metric appears with the expected labels.
5. **Write the rule** (above), `make up` to rebuild the API, then `make monitoring-reload`.
6. **Add a panel** if it's worth watching over time (5.6).

**A worked example:** alert when the newest load has more `for review` findings than usual.

- **Metric.** `enrollment_data_quality_findings{rule, action}` already exists. Add a severity label, or a new gauge `enrollment_data_quality_review_findings`, from `count(*) … WHERE severity = 'info'` in `ops.snapshot()`.
- **Rule:**
  ```yaml
  - alert: ReviewFindingsHigh
    expr: enrollment_data_quality_review_findings > 2000
    for: 0m
    labels: {severity: info}
    annotations:
      summary: "{{ $value }} findings for review in the latest load; see Operations → Data-quality rules."
      runbook: docs/RUNBOOK.md#when-an-alert-fires
  ```

### 5.6 Changing the dashboard

The dashboard JSON (`ops/grafana/dashboards/enrollment.json`) is generated; don't edit it by hand. Grafana loads it read-only, so the dashboard always matches the repository.

1. **Edit `ops/grafana/make_dashboard.py`.** Use the helpers: `row(title, y)`, `stat(title, expr, x, w, …)`, `series(title, [target(expr, legend)], x, y, w, h, …)`. Grafana's grid is 24 columns wide; `y` counts rows of about 30 px.
2. **Regenerate:** `make dashboard`. Grafana picks the new JSON up within seconds.
3. **Run `make lint`.** It fails if the JSON is out of date or a panel uses an unknown metric.

To prototype a panel interactively, use "Save as" in Grafana to get an editable copy, then copy the query into the generator.

---

## 6. Before you commit

- **Run the checks.** `make lint`, `make test`, `make test-db` and `make web-test` all pass. Also run `make e2e` for a change to a main path.
- **Types are current.** `make api-types` after any schema change; `make dashboard` after any dashboard change.
- **Migrations.** A new one for every schema change, with a working `downgrade()`.
- **No secrets.** `.env` is ignored by git and must never be committed or packaged. Only `.env.example` is, and it holds defaults, never real keys.
- **Docs.** Update what the change affects:
  - [OVERVIEW.md](OVERVIEW.md) for design, rules and counts;
  - [ARCHITECTURE.md](ARCHITECTURE.md) for structure;
  - [DECISIONS.md](DECISIONS.md) for a choice with trade-offs;
  - [RUNBOOK.md](RUNBOOK.md) for alerts and operations;
  - [TESTING.md](TESTING.md) for test counts;
  - the README for anything a first-time user sees.
- **Mind the start-up load.** `make up` runs the `etl` service, which reloads the workbook in `data/` on every start. Data you uploaded through the app that edits existing rows is overwritten by the workbook's values on the next `make up`; new rows stay. When testing an upload, check the result before restarting, or re-upload afterwards.
