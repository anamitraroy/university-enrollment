-- =====================================================================================================
-- verify_data.sql: queries to look at and check the data, from raw rows to findings.
-- Everything here only reads (SELECT), so it is safe to run at any time, as often as you like.
--
-- -----------------------------------------------------------------------------------------------------
-- HOW TO RUN QUERIES ON THE POSTGRES CONTAINER
-- -----------------------------------------------------------------------------------------------------
-- The database runs in the `db` container (postgres:16). The user, password and database name come from
-- .env: POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB (both `enrollment` by default). If you changed them,
-- use your values below instead of `enrollment`.
--
-- 1. Start the stack and wait for the first load, from the project folder:
--        make up
--        docker compose ps db            -- STATUS should say "healthy"
--
-- 2. Open an interactive psql shell inside the container (no password needed there):
--        make psql
--    which is the same as
--        docker compose exec db psql -U enrollment -d enrollment
--    The prompt changes to `enrollment=#`. End each query with a semicolon and press Enter.
--
-- 3. Useful psql commands inside the shell (these start with a backslash and need no semicolon):
--        \dn                    list the schemas (raw, etl, core, analytics, integration, auth, ai)
--        \dt core.*             list the tables in one schema
--        \dm analytics.*        list the materialized views
--        \d core.enrollments    a table's columns, keys, indexes and constraints
--        \x auto                show wide rows one column per line when they don't fit
--        \pset pager off        print long results straight out instead of paging them
--        \i /path/file.sql      run a file that is inside the container
--        \q                     quit
--
-- 4. Run this whole file without opening a shell (-T: no terminal, so the file can be piped in):
--        docker compose exec -T db psql -U enrollment -d enrollment < docs/sql/verify_data.sql
--    Save the output to read later:
--        docker compose exec -T db psql -U enrollment -d enrollment < docs/sql/verify_data.sql > verify.txt
--    Or run one query on its own:
--        docker compose exec db psql -U enrollment -d enrollment -c "SELECT count(*) FROM core.enrollments;"
--
-- 5. Or connect from your own machine: the container publishes port POSTGRES_PORT (5432) on the host, so
--    any client (psql, DBeaver, pgAdmin, VS Code) works with host localhost, port 5432, database and user
--    `enrollment`, and the password from .env:
--        psql -h localhost -p 5432 -U enrollment -d enrollment -f docs/sql/verify_data.sql
--    If 5432 is already taken by a local Postgres, set POSTGRES_PORT to another port in .env and run
--    `make up` again.
--
-- To try one query from this file, copy it into the psql shell (step 2). Sample values to change are
-- noted next to the query (a rule code, a section id, a course).
-- -----------------------------------------------------------------------------------------------------
-- "Latest load" means the latest successful load batch, which is
-- what the pages show. Queries marked "expect 0 rows" are checks: any row they return is a problem.
-- =====================================================================================================

\pset pager off
\pset null '(null)'

-- -----------------------------------------------------------------------------------------------------
-- 1. LOADS: what was loaded, when, and what each load did
-- -----------------------------------------------------------------------------------------------------

\echo '\n== 1a. The 10 most recent loads (scope = workbook, or one data type) =='
SELECT load_batch_id, source_file, scope, status,
       started_at::timestamp(0) AS started, finished_at - started_at AS took, error
FROM etl.load_batch
ORDER BY load_batch_id DESC
LIMIT 10;

\echo '\n== 1b. The latest load, table by table: rows read, accepted, rejected and written =='
SELECT t.key AS table_name,
       (t.value ->> 'read')::int     AS read,
       (t.value ->> 'accepted')::int AS accepted,
       (t.value ->> 'rejected')::int AS rejected,
       (t.value ->> 'inserted')::int AS inserted,
       (t.value ->> 'updated')::int  AS updated,
       (t.value ->> 'unchanged')::int AS unchanged,
       (t.value ->> 'missing_from_source')::int AS missing_from_source
FROM etl.load_batch b, jsonb_each(b.stats -> 'tables') t
WHERE b.load_batch_id = (SELECT max(load_batch_id) FROM etl.load_batch WHERE status = 'succeeded')
ORDER BY t.key;

-- -----------------------------------------------------------------------------------------------------
-- 2. RAW DATA: every row exactly as it was in the file, kept per load (raw.source_row)
-- -----------------------------------------------------------------------------------------------------

\echo '\n== 2a. Raw rows per sheet in the latest load =='
SELECT sheet, count(*) AS rows_in_file
FROM raw.source_row
WHERE load_batch_id = (SELECT max(load_batch_id) FROM etl.load_batch WHERE status = 'succeeded')
GROUP BY sheet ORDER BY sheet;

\echo '\n== 2b. One raw row: enrollment 1, as it was in the file (row_num = its row in the sheet) =='
SELECT load_batch_id, sheet, row_num, jsonb_pretty(data) AS row_as_received
FROM raw.source_row
WHERE sheet = 'Enrollments' AND data ->> 'enrollment_id' = '1'
ORDER BY load_batch_id DESC
LIMIT 1;

\echo '\n== 2c. Raw values next to stored values: grades the ETL cleared on unfinished terms =='
-- GRADE_IN_OPEN_TERM corrects these: the file had a grade, the stored row has none. The original stays in raw.
SELECT e.enrollment_id, t.term_name, t.status AS term_status,
       r.data ->> 'final_grade' AS grade_in_file, e.final_grade AS grade_stored
FROM core.enrollments e
JOIN core.terms t ON t.term_id = e.term_id
JOIN raw.source_row r
  ON r.sheet = 'Enrollments' AND r.data ->> 'enrollment_id' = e.enrollment_id::text
 AND r.load_batch_id = (SELECT max(load_batch_id) FROM etl.load_batch WHERE status = 'succeeded' AND scope = 'workbook')
WHERE r.data ->> 'final_grade' IS NOT NULL AND e.final_grade IS NULL
LIMIT 10;

-- -----------------------------------------------------------------------------------------------------
-- 3. THE DATA AFTER THE ETL: the validated tables in core
-- -----------------------------------------------------------------------------------------------------

\echo '\n== 3a. Rows per core table (the workbook has 8 / 16 / 6 / 1000 / 80 / 80 / 240 / 5000 / 8000 / 1500) =='
SELECT 'departments' AS table_name, count(*) FROM core.departments
UNION ALL SELECT 'programs',           count(*) FROM core.programs
UNION ALL SELECT 'terms',              count(*) FROM core.terms
UNION ALL SELECT 'students',           count(*) FROM core.students
UNION ALL SELECT 'instructors',        count(*) FROM core.instructors
UNION ALL SELECT 'courses',            count(*) FROM core.courses
UNION ALL SELECT 'sections',           count(*) FROM core.sections
UNION ALL SELECT 'enrollments',        count(*) FROM core.enrollments
UNION ALL SELECT 'student_activity',   count(*) FROM core.student_activity
UNION ALL SELECT 'integration_events', count(*) FROM integration.events WHERE source = 'dataset';

\echo '\n== 3b. Activity by source: the workbook rows and the rows synced from the LMS since =='
SELECT source, count(*), min(activity_id) AS lowest_id, max(event_at)::timestamp(0) AS latest_event
FROM core.student_activity GROUP BY source;

\echo '\n== 3c. Terms in order, with the derived season and sequence =='
SELECT term_id, term_name, season, term_seq, start_date, end_date, status
FROM core.terms ORDER BY term_seq;

\echo '\n== 3d. One course end to end: CS 110, its sections and their seats =='
SELECT c.subject_code || ' ' || c.course_number AS course, c.course_title, t.term_name, s.section_code,
       s.capacity,
       count(e.enrollment_id) FILTER (WHERE e.enrollment_status IN ('Enrolled', 'Completed')) AS seats_taken,
       count(e.enrollment_id) FILTER (WHERE e.enrollment_status = 'Waitlisted')              AS waitlisted
FROM core.courses c
JOIN core.sections s ON s.course_id = c.course_id
JOIN core.terms t    ON t.term_id = s.term_id
LEFT JOIN core.enrollments e ON e.section_id = s.section_id
WHERE c.subject_code = 'CS' AND c.course_number = 110
GROUP BY c.course_id, t.term_name, t.term_seq, s.section_id
ORDER BY t.term_seq, s.section_code;

\echo '\n== 3e. Check: enrollments whose student or section is missing (expect 0 rows) =='
SELECT e.enrollment_id FROM core.enrollments e
LEFT JOIN core.students st ON st.student_id = e.student_id
LEFT JOIN core.sections s  ON s.section_id = e.section_id
WHERE st.student_id IS NULL OR s.section_id IS NULL;

\echo '\n== 3f. Check: a student enrolled twice in the same section (expect 0 rows) =='
SELECT student_id, section_id, count(*) FROM core.enrollments
GROUP BY student_id, section_id HAVING count(*) > 1;

-- -----------------------------------------------------------------------------------------------------
-- 4. THE VIEWS: the pre-computed metrics, checked against the core tables
-- -----------------------------------------------------------------------------------------------------

\echo '\n== 4a. Course x term figures behind the course pages (first 10 rows) =='
SELECT c.subject_code || ' ' || c.course_number AS course, t.term_name, x.sections, x.capacity,
       x.seats_taken, x.waitlisted, x.demand, round(100 * x.fill_rate, 1) AS fill_pct
FROM analytics.mv_course_term_enrollment x
JOIN core.courses c ON c.course_id = x.course_id
JOIN core.terms t   ON t.term_id = x.term_id
ORDER BY course, t.term_seq
LIMIT 10;

\echo '\n== 4b. Check: the view matches a fresh count from core (expect 0 rows) =='
-- Count per section first, then add up: joining sections to enrollments and summing capacity directly would
-- count each section's capacity once per enrollment.
WITH per_section AS (
    SELECT s.section_id, s.course_id, s.term_id, s.capacity,
           count(e.enrollment_id) FILTER (WHERE e.enrollment_status IN ('Enrolled', 'Completed')) AS seats,
           count(e.enrollment_id) FILTER (WHERE e.enrollment_status = 'Waitlisted')              AS waitlisted
    FROM core.sections s LEFT JOIN core.enrollments e ON e.section_id = s.section_id
    GROUP BY s.section_id),
fresh AS (
    SELECT course_id, term_id, sum(capacity)::int AS capacity, sum(seats)::int AS seats_taken,
           sum(seats + waitlisted)::int AS demand
    FROM per_section GROUP BY course_id, term_id)
(SELECT course_id, term_id, capacity, seats_taken, demand FROM fresh
 EXCEPT
 SELECT course_id, term_id, capacity, seats_taken, demand FROM analytics.mv_course_term_enrollment)
UNION ALL
(SELECT course_id, term_id, capacity, seats_taken, demand FROM analytics.mv_course_term_enrollment
 EXCEPT
 SELECT course_id, term_id, capacity, seats_taken, demand FROM fresh);

-- -----------------------------------------------------------------------------------------------------
-- 5. FINDINGS: flagged, for review, corrected and rejected records (etl.dq_issue)
-- -----------------------------------------------------------------------------------------------------

\echo '\n== 5a. Findings in the latest load, by action and severity (info = for review) =='
SELECT action, severity, count(*) AS findings
FROM etl.dq_issue
WHERE load_batch_id = (SELECT max(load_batch_id) FROM etl.load_batch WHERE status = 'succeeded')
GROUP BY action, severity ORDER BY findings DESC;

\echo '\n== 5b. Findings per rule in the latest load (the Operations page''s rules table) =='
SELECT rule_code, action, severity, entity, count(*) AS findings
FROM etl.dq_issue
WHERE load_batch_id = (SELECT max(load_batch_id) FROM etl.load_batch WHERE status = 'succeeded')
GROUP BY rule_code, action, severity, entity
ORDER BY severity = 'info', findings DESC;

\echo '\n== 5c. Five findings of one rule, with what the rule saw (change the rule code to see another) =='
SELECT entity, entity_id, jsonb_pretty(details) AS what_the_rule_saw
FROM etl.dq_issue
WHERE rule_code = 'SECTION_OVER_CAPACITY'
  AND load_batch_id = (SELECT max(load_batch_id) FROM etl.load_batch WHERE status = 'succeeded')
ORDER BY entity_id
LIMIT 5;

\echo '\n== 5d. A flagged record next to its finding: sections over capacity, with their seats =='
SELECT q.entity_id AS section_id, s.section_code, t.term_name, s.capacity, v.seats_taken, s.status
FROM etl.dq_issue q
JOIN core.sections s ON s.section_id = q.entity_id
JOIN core.terms t    ON t.term_id = s.term_id
JOIN analytics.mv_section_enrollment v ON v.section_id = s.section_id
WHERE q.rule_code = 'SECTION_OVER_CAPACITY'
  AND q.load_batch_id = (SELECT max(load_batch_id) FROM etl.load_batch WHERE status = 'succeeded')
ORDER BY v.seats_taken - s.capacity DESC;

\echo '\n== 5e. Every finding on one section, its enrollments and its activity (as on the section page) =='
-- Change 30 to any section id.
SELECT q.rule_code, q.entity, q.action, q.severity, count(*) AS n
FROM etl.dq_issue q
WHERE q.load_batch_id = (SELECT max(load_batch_id) FROM etl.load_batch WHERE status = 'succeeded')
  AND ((q.entity = 'section' AND q.entity_id = 30)
    OR (q.entity = 'enrollment' AND q.entity_id IN (SELECT enrollment_id FROM core.enrollments WHERE section_id = 30))
    OR (q.entity = 'student_activity' AND q.entity_id IN (SELECT activity_id FROM core.student_activity WHERE section_id = 30)))
GROUP BY 1, 2, 3, 4 ORDER BY n DESC;

\echo '\n== 5f. Rejected rows in recent loads, with the row as it was in the file =='
-- Rejected rows were never stored, so their values come from the load's raw copy, by row number.
SELECT q.load_batch_id, q.rule_code, q.message, (q.details ->> 'row')::int AS file_row, r.sheet,
       r.data AS row_in_file
FROM etl.dq_issue q
LEFT JOIN raw.source_row r
       ON r.load_batch_id = q.load_batch_id AND r.row_num = (q.details ->> 'row')::int
WHERE q.action = 'rejected'
ORDER BY q.load_batch_id DESC
LIMIT 20;

\echo '\n== 5g. How the findings changed from one load to the next (latest two workbook loads) =='
WITH recent AS (
    SELECT load_batch_id, row_number() OVER (ORDER BY load_batch_id DESC) AS n
    FROM etl.load_batch WHERE status = 'succeeded' AND scope = 'workbook')
SELECT q.rule_code,
       count(*) FILTER (WHERE r.n = 1) AS latest,
       count(*) FILTER (WHERE r.n = 2) AS previous
FROM etl.dq_issue q JOIN recent r ON r.load_batch_id = q.load_batch_id AND r.n <= 2
GROUP BY q.rule_code
HAVING count(*) FILTER (WHERE r.n = 1) <> count(*) FILTER (WHERE r.n = 2)
ORDER BY q.rule_code;

-- -----------------------------------------------------------------------------------------------------
-- 6. FORECAST, INTEGRATIONS AND UPLOADS
-- -----------------------------------------------------------------------------------------------------

\echo '\n== 6a. The latest forecast: its model, target term and totals per flag =='
SELECT f.forecast_run_id, f.model_name, t.term_name AS target_term, r.risk_flag, count(*) AS courses,
       round(sum(r.predicted)) AS predicted_demand, sum(r.capacity) AS scheduled_seats,
       sum(r.recommended_sections) AS recommended_sections
FROM analytics.forecast_run f
JOIN core.terms t ON t.term_id = f.target_term_id
JOIN analytics.forecast_result r ON r.forecast_run_id = f.forecast_run_id AND r.entity_type = 'course'
WHERE f.forecast_run_id = (SELECT max(forecast_run_id) FROM analytics.forecast_run WHERE status = 'succeeded')
GROUP BY f.forecast_run_id, f.model_name, t.term_name, r.risk_flag;

\echo '\n== 6b. The latest backtest: every candidate model and its error (WAPE) =='
SELECT c ->> 'model' AS model, round(100 * (c ->> 'wape')::numeric, 1) AS wape_pct,
       c ->> 'model' = f.backtest ->> 'selected' AS selected
FROM analytics.forecast_run f, jsonb_array_elements(f.backtest -> 'candidates') c
WHERE f.forecast_run_id = (SELECT max(forecast_run_id) FROM analytics.forecast_run WHERE status = 'succeeded')
ORDER BY wape_pct;

\echo '\n== 6c. SIS deliveries: the outbox, and every attempt of the latest one =='
SELECT outbox_id, event_type, status, attempts, next_attempt_at::timestamp(0), last_error
FROM integration.outbox ORDER BY outbox_id DESC LIMIT 5;
SELECT attempt_number, result, http_status, requested_at::timestamp(0), error_message
FROM integration.events
WHERE outbox_id = (SELECT max(outbox_id) FROM integration.outbox)
ORDER BY attempt_number;

\echo '\n== 6d. The LMS sync: its cursor and health, and the latest rejected events =='
SELECT cursor, last_success_at::timestamp(0), consecutive_failures, events_received, events_rejected
FROM integration.sync_state;
SELECT external_id, reason, received_at::timestamp(0)
FROM integration.inbound_rejects ORDER BY received_at DESC LIMIT 5;

\echo '\n== 6e. Uploaded files and what happened to each =='
SELECT ingestion_id, original_name, data_type, status, trigger, load_batch_id, received_at::timestamp(0), error
FROM etl.ingestions ORDER BY ingestion_id DESC LIMIT 10;
