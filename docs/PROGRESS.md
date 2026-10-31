# Progress summary: University Enrollment Dashboard

*Snapshot written at the end of Day 1, kept as a record of the project's progress. For the finished system see the [README](../README.md), [ARCHITECTURE](ARCHITECTURE.md) and [DECISIONS](DECISIONS.md).*

*Since then, among other things: the data-quality rules grew from 12 to 37 (six of them "for review"), some were made stricter (`DUPLICATE_COURSE_IN_TERM` now counts only seats: 62 → 48; activity within 14 days of its term is no longer flagged: 7,218 → 7,013), and the API gained search totals and a program's course list (`GET /api/v1/programs/{id}/courses`). The current rules and their counts are in [OVERVIEW §6](OVERVIEW.md#6-data-processing-approach) and on the Operations page.*

---

## 1. The goal

The assignment asks for a working application in which a university user can:

> Search courses or programs → view current and historical enrollment → drill into details → identify trends → generate a forecast → see it all in a usable application.

It also asks for the full path to be visible: **Source data → Processing & storage → Application logic → Analytics → Integration → User experience → Deployment & operations**, with at least one external system integration, tests, security, monitoring and a scalability story.

Day 1 delivered the first five stages end to end, so the app already runs from the Excel file to the browser. Days 2 and 3 add depth: forecasting, the integration, security, observability and documentation.

---

## 2. What exists today

```
Excel file ─► ETL (validate, flag, load) ─► PostgreSQL ─► FastAPI ─► React app
                                              raw / etl / core / analytics / integration
```

| Area | Delivered | Status |
|---|---|---|
| Repo & tooling | Docker Compose, Makefile, `.env.example`, `.gitignore`, private GitHub repo | Running |
| Database | 2 Alembic migrations: 5 schemas, constraints, indexes, 4 analytics views | Running |
| ETL | Spec-driven validation, 17 data-quality rules, idempotent load | Running |
| API | Search, terms, course and program detail and history, sections, health and readiness | Running |
| Frontend | Search page, course page, program page with charts and tables | Running |
| Tests | 26 unit tests and 9 database tests | Passing |

**One command runs everything:** `make up` starts Postgres, then runs the migrations and the ETL, then the API, then the web app. The app is at `http://localhost:8080` and the interactive API docs at `http://localhost:8000/api/docs`.

---

## 3. What was built, and why

### 3.1 Repository and runtime

| Decision | Why |
|---|---|
| **Docker Compose** with ordered startup (`db` healthy → `migrate` → `etl` → `api` healthy → `web`) | The assignment requires the solution to be reproducible on another machine. Each step only starts when the previous one succeeded, so a reviewer never sees a half-loaded app. |
| **Makefile** (`up`, `reset`, `etl`, `test`, `test-db`, `psql`, `web-dev`) | One memorable command per task, and the same commands in CI later. |
| **`.env` git-ignored, `.env.example` committed** | No credentials in the repo, as the assignment requires. The example documents every setting. |
| **One backend image** for migrate, ETL and API | Less to build and keep in sync, and all three always run the same code version. |
| **Containers run as non-root** (backend `appuser`, unprivileged nginx) | Basic container hardening that costs nothing. |
| **Git from the first day**, with commits per milestone | The history shows how the work progressed and supports the required AI-usage documentation. |

### 3.2 Database design (PostgreSQL 16)

The database is split into **five schemas**, each with one job:

| Schema | Contents | Purpose |
|---|---|---|
| `raw` | Every source row exactly as received (JSONB), per load batch | Lineage: any value in the app can be traced back to the spreadsheet row it came from. Corrections never destroy the original. |
| `etl` | `load_batch` (one row per run: file hash, status, timings, stats) and `dq_issue` (every data-quality finding) | Auditability, plus the basis for the Ops page on Day 3. |
| `core` | Departments, programs, terms, students, instructors, courses, sections, enrollments, student activity | The cleaned, typed and constrained data the app trusts. Foreign keys, `CHECK` constraints and unique keys mean the database itself rejects bad data, not just the ETL. |
| `analytics` | Materialized views, plus forecast tables (filled on Day 2) | Pre-computed figures so pages load fast and every screen uses the same definitions. |
| `integration` | `outbox` and `events` (one row per delivery attempt) | Ready for the Day 2 integration with an external system. The dataset's own integration history is already loaded here. |

Other design choices:

- **Source IDs kept as primary keys.** Re-running the load updates the same rows instead of creating duplicates.
- **Derived term fields** (`season`, `term_seq`) let the app compare a term with the same season a year earlier, which the trend figures and the forecast depend on.
- **Trigram (`pg_trgm`) indexes** on generated `search_text` columns make search typo-tolerant and index-backed.
- **Timestamps stored as UTC** (`timestamptz`). The source has no time zone, so that assumption is written down in the code.
- **Migrations are hand-written SQL in Alembic.** Versioned and reviewable, and they can be rolled back; each was tested up, down and up again.

### 3.3 ETL: getting the data in safely

**Flow:** read the workbook → check sheets and columns → validate each table → derive fields → apply data-quality rules → load in one transaction → refresh the analytics views.

| Decision | Why |
|---|---|
| **One spec drives everything.** `spec.py` declares each table's columns, types, required fields, allowed values, ranges, keys and foreign keys. | Validation and loading can't drift apart. Adding a column is one edit. |
| **Two kinds of check:** *hard validation* rejects a row; *quality rules* load the row and record a finding. | A wrong type or a broken foreign key can't be stored safely. A late enrollment date is still real data, so it is kept and flagged. |
| **Rejections cascade.** Children are checked against the parents that were actually accepted. | A rejected course can never leave orphaned sections behind. |
| **Duplicate keys reject every copy** | With two conflicting rows there is no safe way to pick a winner. |
| **Corrections only where the right value is clear** (2 rules); everything else is flagged | Silent fixes hide problems. Every correction is logged, and the original stays in `raw`. |
| **Idempotent load:** bulk `COPY` into a temp table, then upsert on the primary key, and only rewrite rows that actually changed | Running it twice changes nothing (second run: 0 inserts, 0 updates). Safe to schedule and safe to retry. |
| **One transaction plus an advisory lock** | A failed run leaves the database exactly as it was. Two runs at once queue instead of colliding. |
| **The view refresh is in the same transaction** | Users never see new data next to stale figures. |
| **Missing rows are reported, not deleted** | Other rows may still reference them, and deletion should be a deliberate decision. |
| **`--dry-run` mode** | Check a new file without touching the database. |

**Verified:** in the second run, 15,930 rows were loaded with 0 rejected and 0 changed. Changing one value produced exactly 1 update. A failure forced in the middle of a load left nothing behind.

### 3.4 API (FastAPI)

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/search?q=&type=&limit=` | Search courses and programs. Typo-tolerant ("data scince", "secrity ops"); every word must match; an empty query browses the catalog. |
| `GET /api/v1/terms` | Term list in order |
| `GET /api/v1/courses/{id}` | Course detail with its department |
| `GET /api/v1/courses/{id}/enrollment` | Enrollment for **every** term. Terms the course wasn't offered in have `offered=false`, so charts keep an unbroken timeline. |
| `GET /api/v1/courses/{id}/sections?term_id=` | Section list with instructor, mode, seats and fill rate (the entry point for drilling down) |
| `GET /api/v1/programs/{id}` and `/enrollment` | Program detail, students by status, history per term |
| `GET /health`, `GET /ready` | Liveness (the process is up) and readiness (database reachable and data loaded) |

| Decision | Why |
|---|---|
| Plain SQL against the views, in a separate data layer | Fast queries that are easy to read, and the data layer has no dependency on the web framework. |
| **Request ID on every request.** nginx assigns it, the API logs it on every line and returns it in a header. The UI shows it as "Reference: …" on errors. | One ID traces a single click through every service. Useful in the troubleshooting part of the review. |
| **One error format:** `{"error": {code, message, request_id, details}}` | Clients and people handle every failure the same way. |
| **Same-origin `/api` behind nginx** | No CORS needed in production, and dev and production use the same paths. |
| User input in `LIKE` patterns is escaped; all queries use parameters | Closes off SQL injection and wildcard abuse. |

### 3.5 Frontend (React, TypeScript, Vite, TanStack Query, Recharts)

- **Search page:** results update as you type (with a short delay), with an All / Courses / Programs filter. The query lives in the URL, so it can be shared and "← Search" brings it back.
- **Course page:**
  - Figures for the current term: seats taken, fill rate, waitlist, and change against the same term last year.
  - Next term's registrations so far, against last year's final count.
  - Chart of seats taken and waitlist per term, with capacity as a line.
  - Term-by-term table, and a sections table with a term filter that marks over-capacity sections.
- **Program page:** students by status, students taking courses this term and last year, registrations so far, a chart and a table.
- **Behavior:** every request has loading, empty and error states. Only network and server errors are retried. Light and dark mode are both supported, and the layout works on a phone.
- **Charts:**
  - the two series colors pass every color-blindness check in light and dark mode, checked with a validator script rather than by eye
  - thin bars, recessive gridlines, a legend
  - a tooltip on each term
  - the same numbers are also in a table, so nothing depends on color or hovering alone

---

## 4. The analytics

### 4.1 Metric definitions

These are defined once, in migration `0002`, and every screen uses them.

| Metric | Definition | Why it matters |
|---|---|---|
| **Seats taken** | Enrolled + Completed enrollments | Actual seat use |
| **Demand** | Seats taken + Waitlisted | What students *wanted*. Counting the waitlist matters, otherwise demand is capped at capacity and the forecast under-predicts. |
| **Fill rate** | Seats taken ÷ capacity | Whether too many or too few sections were scheduled |
| **Drop rate** | Dropped ÷ (Seats taken + Dropped) | Retention inside a term |
| **Active students** (program) | Distinct program students holding a seat that term | The program's share of the teaching load |
| **Credit hours** (program) | Sum of course credits for seats taken | Workload and funding measure |

### 4.2 The analytics views

| View | Grain | Feeds |
|---|---|---|
| `mv_section_enrollment` | Section | Sections table, section drill-down (Day 2) |
| `mv_course_term_enrollment` | Course × term | Course page chart and figures; course-level forecast |
| `mv_department_term_enrollment` | Department × term | Trends page and department forecast (Day 2) |
| `mv_program_term_enrollment` | Program × term | Program page |

Each has a unique index, so it can also be refreshed without blocking readers (`analytics.refresh_all(true)`).

### 4.3 What the data shows

**Institution-wide, by term:**

| Term | Status | Sections | Capacity | Seats taken | Waitlisted | Demand | Fill rate | Drop rate |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Fall 2024 | Closed | 40 | 1,650 | 707 | 42 | 749 | 43% | 9.2% |
| Spring 2025 | Closed | 44 | 1,705 | 787 | 56 | 843 | 46% | 10.8% |
| Fall 2025 | Closed | 35 | 1,340 | 651 | 35 | 686 | 49% | 9.6% |
| Spring 2026 | Closed | 43 | 1,755 | 756 | 38 | 794 | 43% | 10.1% |
| Fall 2026 | Active | 33 | 1,470 | 586 | 42 | 628 | 40% | 9.8% |
| Spring 2027 | Planning | 45 | 1,745 | 782 | 39 | 821 | 45% | 10.7% |

**Findings:**

1. **The problem is how seats are spread, not how many there are.** Overall fill rate runs at 40–49%, yet 11 sections are over capacity and 44 of 240 sections are under 30% full. Seats are scheduled in the wrong places, not in too small a number. This is the strongest argument for a forecast at course level.
2. **Spring is consistently busier than Fall** (843 and 794 in Spring against 749 and 686 in Fall). Comparisons are made against the same season a year earlier for this reason, and the forecast will model season.
3. **Fall 2026 demand is 8% below Fall 2025** (628 against 686), mostly because fewer sections were offered (33 against 35).
4. **Spring 2027 registrations (821) already exceed Spring 2026's final count (794).** That is an early signal of higher demand, but see the data-quality caveat in 5.3.
5. **Drop rate is stable at 9–11%** and the waitlist is small (about 5% of demand). Neither moves much between terms, so both can be modeled as steady rates.
6. **Department mix is shifting.** Between Fall 2025 and Fall 2026, Data Science fill rose (48% to 60%) while Computer Science seats fell (140 to 91). Business was over capacity in Fall 2025 (108%) and fell to 33% in Fall 2026.
7. **Course history is thin.** No course was offered in all 6 terms; 16 were offered only once, 24 twice, and 4 have never been offered. A separate time-series model per course would have almost nothing to learn from. **This decides the forecasting approach** (section 6).

---

## 5. Data quality

### 5.1 Hard validation

Every one of the **15,930 source rows passed**: no type errors, no missing required values, no broken foreign keys, no duplicate keys. The rules still matter because they protect against future files.

### 5.2 Quality rules: 14,360 findings recorded

| Rule | Count | Action | What it means |
|---|---:|---|---|
| `ACTIVITY_OUTSIDE_TERM` | 7,218 | flagged | 90% of student activity falls outside its section's term dates. Engagement data can't be tied to terms. |
| `GRADE_SCORE_MISMATCH` | 2,268 | flagged | About 78% of letter grades disagree with the score band. `final_score` is unreliable and isn't used in analytics. |
| `ENROLLED_AFTER_TERM_END` | 1,631 | flagged | Enrollment date after the term ended. |
| `GRADE_ON_UNFINISHED_ENROLLMENT` | 1,186 | flagged | Grade recorded while the enrollment is still Enrolled or Waitlisted. |
| `GRADE_IN_OPEN_TERM` | 887 | **corrected** | Grades on terms that haven't finished are cleared (originals kept in `raw`). |
| `COMPLETED_IN_OPEN_TERM` | 887 | flagged | "Completed" in terms that are Active or Planning. |
| `WITHDRAWAL_GRADE_ON_COMPLETED` | 112 | flagged | Grade W (withdrawn) with status Completed. |
| `DUPLICATE_COURSE_IN_TERM` | 62 | flagged | Same student in the same course twice in one term. |
| `SECTION_STATUS_CONFLICT` | 59 | flagged | e.g. a section marked "Open" in a closed term. |
| `INACTIVE_COURSE_SCHEDULED` | 23 | flagged | Inactive catalog course scheduled in a current or upcoming term. |
| `DUPLICATE_SECTION_CODE` | 16 | flagged | Same section code used twice in one term. |
| `SECTION_OVER_CAPACITY` | 11 | flagged | Seats taken exceed capacity. |

### 5.3 How these findings affect the analytics

- **Seat counts include "Completed" in open terms.** They are counted as seats taken, because the student holds the seat either way. That keeps Fall 2026 and Spring 2027 demand comparable with past terms.
- **Grades and scores are not used for analytics.** Their quality is too low (5.2).
- **Engagement (activity) data is left out of the forecast** because it can't be aligned with terms.
- **Treat Spring 2027 with caution.** A term in Planning shouldn't contain completed enrollments. Its "registrations so far" figure is shown, but labeled as such.

---

## 6. What's next

**Day 2:**
- **Section drill-down and trends page:** department and program comparisons built from the views above.
- **Forecast for next-term demand,** shaped by the findings in section 4.3:
  - a same-season baseline
  - a pooled regression across courses (term index, season, department), so thin course history borrows strength from similar courses
  - Spring 2027 registrations so far as an input
  - backtested on held-out terms, with MAE (mean absolute error) shown against the baseline
  - output: predicted demand with a range, recommended number of sections, and an over- or under-capacity flag
- **Integration:** publish a forecast to a simulated SIS (student information system) through the outbox. Retries with backoff, idempotency keys, and every attempt logged in the same shape as the dataset's `Integration_Events`.

**Day 3:**
- **Security:** login with roles; student names and emails hidden for analysts.
- **Operations:** `/metrics`; an Ops page showing data-quality findings and integration events.
- **Delivery:** CI.
- **Documentation:** README, architecture and ER diagrams, a design-decisions document (including the scaling section), and the AI-usage .md files.

---

## 7. How to verify

```bash
make up          # build + start everything; prints app and API docs URLs
make test        # unit tests (no database)
make test-db     # ETL + API tests against the running database
make etl         # re-run the load: reports 0 inserted, 0 updated
make etl-dry     # validate the workbook without touching the database
make psql        # SQL shell, e.g. SELECT rule_code, count(*) FROM etl.dq_issue GROUP BY 1;
```
