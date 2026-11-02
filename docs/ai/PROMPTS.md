# Important prompts and instructions

These are my prompts to Claude, verbatim and in order. Routine back-and-forth (confirmations, pasted logs) is summarized in brackets. After each prompt is a short note on what it produced.

---

## Standing instructions (applied to every response)

> When asked to write code, you will be an expert in whatever architecture or language you're being asked to write in. Think carefully about the given requirements and assess whether you're meeting them, and output efficient and robust code that meet the requirements. Give instructions on how to run the code only if asked, do not create readme files and such unless asked specifically.

**Effect:** the AI checked its work against the requirements before delivering it, and added no README or extra documentation that I hadn't asked for. This file exists because I asked for it.

---

## 1. Analysis and planning

**Prompt 1: understand the assignment**
> The assignment.docx file contains the instructions for creating a full stack dashboard using the data in the University_Student_Synthetic_Dataset.xlsx file. Go through assignment.docx and give me the following:
> 1. Identify what modules need to be created for the project
> 2. Determine the best tech stack to implement the modules
> 3. Determine the steps needed to create each module
> 4. Outline how to integrate the different modules

*Result:* the AI read the brief and profiled all 10 sheets of the dataset before answering. It proposed 10 modules (M1–M10), a Python, PostgreSQL and React stack with reasons for each choice, the steps for each module, and an integration design (shared schema, outbox, request ID).

**Prompt 2: fit it to the time available**
> I need to build this in 3 days. Give me an appropriate build order

*Result:* a 3-day plan built around getting a thin version working end to end on Day 1, with an explicit list of what to cut and a rule for what to cut first if time slips.

**Prompt 3: start building, and document the plan**
> Go ahead. Also create a doc with the module and tech stack information

*Result:* a planning document (modules, stack, architecture diagram, build order) and the Day 1 morning code: repo skeleton, Compose, migration 0001, the ETL and its tests.

---

## 2. Running it locally

**Prompt 4**
> How do I build and run this on my machine? And should I make it a git repo at the end or right now?

*Result:* setup and run steps; advice to start git immediately so the history shows how the work progressed.

**Prompts 5–7: debugging from my machine** *[pasted terminal output]*
> I ran make up, getting this error … service "migrate" didn't complete successfully: exit 1

> … now the migrate-1 exited successfully and etl-1 started … But now the cursor seems to be stuck and I cannot write anything in the command line

> make test got a warning but no errors … PytestCacheWarning: could not create cache path … Permission denied

*Result:* three fixes, recorded in [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md) (items 1–3).

**Prompt 8**
> how to set up a git for this?

*Result:* git and GitHub setup steps (private repo, authentication, keeping `.env` out).

---

## 3. Day 1 afternoon build

**Prompt 9**
> Okay, I've created the github repo and pushed everything. What's next

*Result:* migration 0002 (analytics views), the FastAPI service (search, course and program history, sections, health and readiness), and the React app (search, course and program pages).

**Prompt 10: review of what was delivered**
> The new .zip does include .env, which I have skipped before unzipping. Ensure that future .zips don't contain .env. *[plus `git status` output showing `:Zone.Identifier` files]*

*Result:* the root cause was found and fixed, a packaging guard was added, and Zone.Identifier files were cleaned up and ignored. See [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md) items 4–5.

---

## 4. Documentation

**Prompt 11**
> make up worked, the app is running fine. give me a .md summary of what has been done till now and the purpose behind everything that has been done. Give some information of the different analytics that have been done also

*Result:* `docs/PROGRESS.md`. All of its figures were computed from the data with code.

**Prompt 12**
> Create one or more .md files as mentioned in the AI-assisted development section of assignment.docx

*Result:* `AI_USAGE.md` and the files in `docs/ai/`.

---

## 5. Day 2

**Prompt 13**
> So what's the next step

*Result:* the AI first measured what drives demand (number of sections, correlation 0.90; capacity, 0.04; a course's own history, −0.11). It then built the section drill-down, the trends page, and a forecast in which a backtest chooses between five candidate models (see [`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 3).

**Prompt 14** *[pasted output]*
> I ran make up and got this warning: make: warning: Clock skew detected.

*Result:* the cause was diagnosed (zip times from a UTC sandbox) and the packaging fixed. See [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md) item 6.

**Prompt 15**
> Go ahead *(confirming the plan for the external-system integration)*

*Result:* mock SIS, transactional outbox, retrying worker, publish button and Integrations page (phase 4).

**Prompt 16** *[pasted test output]*
> Got this warning … StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated

*Result:* the dev dependency was switched to `httpx2` ([`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md) item 7).

---

## 6. Day 3

**Prompt 17**
> Go ahead. Make the login and authentication be an actual webpage with database and passwords and user creation. Not just jwt.

*Result:* database-backed users and server-side sessions, a sign-in page, user administration, roles, masking of student data, and an audit log ([`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 5). This changed the original plan, which was a JWT with two seeded users: a material change I asked for.

**Prompt 18**
> Go ahead *(confirming the remaining Day 3 work: metrics and Ops page, CI, final documentation)*

*Result:* phase 6 of [`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md).

---

## 7. After the 3-day build

**Prompt 19**
> If I want to add the things you dropped from the scope after going from a 7 day build to a 3 day build, what would need to be done? Give me an overview of the changes required and how to do it.

*Result:* an overview of 7 items (monitoring stack, Playwright end-to-end test, generated API types, blocking mypy, LMS sync, frontend unit tests, load test) with the changes, steps and effort for each.

**Prompt 20**
> Implement item 1.

*Result:* Prometheus, 15 alert rules and a provisioned Grafana dashboard ([`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 7).

**Prompt 21**
> Implement item 2 from the list

*Result:* a Playwright browser smoke test of the demo path, run in Docker by `make e2e` and in CI ([`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 8).

**Prompt 22**
> Implement items 3 and 4

*Result:* frontend API types generated from the backend models with a CI drift check, and mypy made blocking with strict settings ([`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 9).

**Prompt 23**
> Implement items 5-7

*Result:* an inbound LMS activity sync with a second mock external system, frontend unit and component tests, and a k6 load test, all wired into Compose, the Makefile and CI ([`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 10).

**Prompt 24**
> make lint, test, test-db, web-test, e2e, load all ran without any errors. Now give me a .md document on the features of the app, and overview and information on the tests and lint and e2e and load and everything. Also detail the following as mentioned in the assignment.docx file: the architecture, technology stack, database design, application structure, data-processing approach, analytical or forecasting approach, integration design, deployment approach, monitoring and logging strategy, testing approach, security considerations, scalability strategy

*Result:* [`docs/OVERVIEW.md`](../OVERVIEW.md), linked from the README.

**Prompt 25**
> If I wanted to integrate an actual web service (e.g. an azure or aws service), which services would be relevant or interesting?

*Result:* a ranked list (object storage as an ingestion landing zone, a managed queue behind the outbox, SSO through Entra ID or Cognito, secrets management, managed Postgres, notifications, managed monitoring, an LLM service), with emulators (LocalStack, Azurite) to keep the project reproducible. Deferred for later.

**Prompt 26**
> I also want to implement some other features, e.g. an API that allows requests for data from the database instead of the GUI

*Clarified by the AI's questions:* the REST API already existed but only accepted browser sessions; I chose **API keys** for it, with personal data handled **the same as in the GUI** (masked unless the key belongs to an admin, admin reads audited).

*Result:* hashed, scoped, expiring API keys usable on every `/api/v1` endpoint ([`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 11).

**Prompt 27**
> Add some more information about the mock sis and mock lms (what it is, what it's used for, how it's used here) in the overview

*Result:* a *The mock external systems* subsection in [`OVERVIEW.md`](../OVERVIEW.md) §8.

**Prompt 28**
> Explain what promethus and grafana are for here, how they're integrated, what they're used for, how can more things be added to them if needed.

*Result:* an explanation in the conversation. The AI pointed out two gaps it found while answering: the dashboard generator was not in the repository, and the overview claimed a CI check that didn't exist.

**Prompt 29**
> Go ahead *(fix both gaps)*

*Result:* `ops/grafana/make_dashboard.py` and `ops/check_metrics.py`, run by `make lint` and CI ([`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 12).

**Prompt 30**
> Now check if there are any other claims made in the .md files that are overstated/not in line with the actual code.

*Result:* every factual claim in the README, OVERVIEW, ARCHITECTURE, DECISIONS, RUNBOOK and AI_USAGE checked against the code, the configuration and the data; one code fix and a set of corrections ([`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md), items 35–42).

**Prompt 31**
> All tests passed. Now I want to do the azure integrations, #1 (object storage as data landing zone) and #8 (plain language questions/summary) from your suggestions.

*Answers to the AI's questions:* no Azure access yet (build it to work once configured; Azurite and a scripted model meanwhile); event message queue, plus a periodic scan; an upload page for admins; all three AI features (ask a question, forecast summary, load summary).

*Result:* the landing zone and the assistant ([`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 14).

**Prompt 32**
> For the file uploads, how does it work? Does it expect all the individual sheets? What if the sheets are not named properly?

*Result:* an explanation in the conversation (all ten sheets, exact names, the whole file rejected with the reason; links checked only within the file), with suggested improvements.

**Prompt 33**
> Give options to the user. When uploading, allow the user to select the type of data being uploaded, and allow them to upload a csv or xlsx for that type of data only. Make sure versioning stays correct. Also explain here and in the md files what would need to be done to sync first time or incoming data via API or any other way for a production scale amount of data.

*Result:* uploads of one data type, versioning rules, and the production-scale data-sync section ([`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 15).

**Prompt 34**
> Why does the Ops page show this many flagged records?

*Result:* an explanation in the conversation: the 13,473 findings broken down by rule (mostly the synthetic data's activity timestamps outside their term), counted per finding, not per row.

**Prompt 35**
> No, just add a little explanation below the header for Data-quality rules. Also give a clickable expander beside the rule, so that it's easier for the user to know that it can be expanded. Also give an option to export an xlsx sheet for the records identified in each rule.

*Result:* [`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 16.

**Prompt 36**
> Make the following changes: In the header, change the Ops to Operations. In Trends, implement to drill down into each department and give course-wise trends. Also, comparison is done currently against the same season a year earlier. Also add a comparison for same term on a 2 year average. When uploading a file, recent loads show succeeded. It should show completed. Also is there a way to drill down into a load and view which records were rejected and why? For the DUPLICATE_COURSE_IN_TERM flagged records, some students were initially waitlisted and then enrolled. They should not be flagged. Check for similar logical issues with other flags and fix them.

*Result:* [`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 17.

**Prompt 37**
> Indicate for clickable links for sections, department, etc so that it is obvious to the user. Also show the clickable links during nested navigation while doing drill down. Some of the logs in the integrations page are getting too long. Show 15-20 by default and give the option to load more and load all. The Azure openAI api is not an option for me. What would be the best alternative to achieve the same result in a similar manner?

*Result:* [`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 18; the language-model alternatives were answered in the conversation.

**Prompt 38**
> Go ahead and use ollama

*Result:* [`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 19.

**Prompt 39**
> where do I set the LLM_PROVIDER, LLM_MODEL and other seetings? Also, give me a few examples of what queries can be written using the LLM.

*Result:* an answer in the conversation (`.env`, how to apply changes, example questions).

**Prompt 40**
> The ask page still says azure and azure openai, it should say LLM. Check in the code and documentation and update accordingly.

*Result:* [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md), item 8o.

**Prompt 41**
> I ran the generate summary in the In plain english section in the forecast page. It gave me a 504 error and said Could not write the summary Request failed (504). Asking How has enrollment in Computer Science changed over the last year? in the ask page also gave me the same error. I did run make ai then make up

*Result:* [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md), item 8p.

**Prompt 42**
> How does asking the LLM work? Give me the full workflow in brief. Also update all .md files and share them with me.

*Result:* the workflow in the conversation, and in [`OVERVIEW.md`](../OVERVIEW.md) §7 (steps) and [`ARCHITECTURE.md`](../ARCHITECTURE.md) (*A question to the assistant*, now with the readiness check, nginx and the time budget).

**Prompt 43**
> In the quick start section of readme.md, add how to start the optional services as well (monitoring, ai, etc.)

*Result:* README › Quick start › *Optional services* (the LLM, monitoring, the browser test and the load test: how to start and stop each, and what it gives).

**Prompt 44**
> Give me the steps I should share with a reviewer for them to be able to run this code? They want a private git repository link, which I have.

*Result:* a reviewer setup guide (a shared document) and short steps to paste: accept the invitation, clone, `cp .env.example .env`, `make up`, sign in, the optional services and the checks.

**Prompt 45**
> The ollama model is not loading. It gets stuck when I do make ai. I tried it with both 3b and 7b. Before I made the last changes after fixing the timeout issue, the 7b one loaded fine, didn't get stuck.

*Result:* [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md), item 8q.

**Prompt 46**
> Now it worked. Where does the LLM fetch the data from? The ask a question page says This app's own figures, which is vague. Update that wording in the app.

*Result:* the answer in the conversation; item 8r.

**Prompt 47**
> I'm getting this error in make test, I'm using LLM_PROVIDER=ollama LLM_MODEL=qwen2.5:3b [test_readiness_checks_the_server_and_the_model; test_api_ask_and_history]

*Result:* item 8s.

**Prompt 48**
> do these tests need the llm container to be running?

*Result:* no; the check found landing-zone tests that would have called a running Ollama for load summaries, now fixed (item 8s).

**Prompt 49**
> make test and test-db ran fine. Got this error in web-test [keeps a generic message when the error body is not JSON]

*Result:* item 8t.

**Prompt 50**
> Give me a few points to write in the review notes section.

*Result:* suggested points for section C of [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md), for me to edit.

**Prompt 51**
> yes, give me a line for the SQL too

*Result:* a line with placeholders, and queries to check the Operations figures by hand.

**Prompt 52**
> Give me a few course or program wise sqls that I can check from postgres

*Result:* six queries (a course by term, its sections, its forecast; a program's students and its enrollments by term; a department's courses), run against the local database and matched with the course page's view.

**Prompt 53**
> The courses and programs pages in the search page does not show the total number of courses or programs. Add them.

*Result:* item 8u.

**Prompt 54**
> Some courses have students from colleges different from the college that offers the program the course is a part of e.g. a student from a department in health sciences is taking a computer science course. Flag those, have a way to export. Also flag undergrad students in grad courses, and vice versa.

*Result:* item 8v.

**Prompt 55**
> are there any other logical fallacies in the data that you can identify which are not already found in the existing quality rules?

*Result:* about 40 checks run in SQL; the inconsistencies that occur, with counts, and which could be legitimate.

**Prompt 56**
> Do all of them except the Missing delivery attempts. Also, I still don't see the counts of courses or programs in the search page. Add those too, and also do the following: On clicking a program in the search page, after drilling down, list the courses associated to the page. Clicking a course from the list should drill down on the course as usual. Make sure all .md files are updated accordingly.

*Result:* items 8w, 8x and 8y; every `.md` file updated.

**Prompt 57**
> does make etl need to be executed for the first run for the reviewer?

*Result:* no: `make up` migrates, loads and forecasts; `make etl` is only for a database loaded by an older version.

**Prompt 58**
> create an md file detailing the tests and put it in the docs

*Result:* [`TESTING.md`](../TESTING.md): every suite file by file, how to run it, what it needs and does to the database, CI, test doubles, manual checks and troubleshooting; linked from the README, OVERVIEW and DECISIONS.

**Prompt 59**
> when i drill down into a section, I see the different flagged data in data quality, but there's no way to download the relevant records

*Result:* item 8z.

**Prompt 60**
> update all .md files so that all information is in line and updated

*Result:* an audit of every `.md` file against the code ([`DEVELOPMENT_LOG.md`](DEVELOPMENT_LOG.md), phase 23; corrections in [`CHANGES_AFTER_REVIEW.md`](CHANGES_AFTER_REVIEW.md), items 51–53).

**Prompt 61**
> Create a thorough interview question set that a seasoned, expert reviewer would ask about the project, and provide the answers as well. Focus on the basics, then scalability and extensibility.

*Result:* a document of 113 questions with answers.

**Prompt 62**
> [14 follow-up questions on the endpoints, findings storage, ORMs, Pydantic, materialized views, upserts, schemas, data types, migrations, idempotency, testing, and each module]

*Result:* a study guide answering each in depth.

**Prompt 63**
> What is ETL lock?

*Result:* the PostgreSQL advisory lock that makes loads run one at a time, explained in the conversation.

**Prompt 64**
> what do I do if I don't want to do the etl every time i do make up?

*Result:* answered in the conversation: what the current start-up does, and what would need to change. (A code change made at first was reverted: the question asked for an explanation, not a change.)

**Prompt 65**
> why does it revert uploads? explain

*Result:* answered in the conversation (the start-up ETL re-applies the workbook; see study guide section 17). No code changed.

**Prompt 66**
> Also give me a step by step guide on how to run queries on the docker postgres instance from the command line in there. Also give me the logic behind each of the worksheet to table conversion (columns, keys, etc.). Also go through some join queries … Add these explanations and the ones from the last few messages to the study guide. Give me some queries to view and verify the raw data, the data after etl, flagged data, etc from the command line. Make it a separate .sql file with comments.

*Result:* study guide sections 15–20 (ETL lock, start-up ETL, why restarts revert uploads, psql guide, worksheet → table logic, join queries). New `docs/sql/verify_data.sql`: read-only, commented queries for loads, raw rows, core tables, views (recomputed and compared), findings, forecast, integrations and uploads; run against a local Postgres with no errors, and its checks return 0 rows. No application code changed.

**Prompt 67**
> update the guide to explain how the program, course, forecast, llm data is retrieved and shown in the pages

*Result:* study guide section 21: the request path every page uses (React Query → `api/client.ts` → route → `repository.py` SQL → Pydantic → generated types), then the course, program, forecast and Ask pages request by request, how a forecast run is made and stored, the LLM's tool loop and its nine read-only tools, how summaries are generated and stored, and where to change each. No code changed.

**Prompt 68**
> update the .sql file you shared with comments in the beginning on how to run queries on the postgres docker

*Result:* `docs/sql/verify_data.sql` now opens with a how-to: starting the stack, the psql shell (`make psql`), common psql commands, running the file or one query without a shell, and connecting from the host. Queries unchanged.

**Prompt 69**
> How does the row batch id work?

*Result:* answered in the conversation (how `load_batch_id` is created, stamped on raw rows and findings, and used). No code changed.

**Prompt 70**
> Add this explanation to the study guide as well

*Result:* study guide section 22, "The load batch id". No code changed.

**Prompt 71**
> Add a new .md file for a developer guide. Have step by step instructions on how to add a new anything (API, page, model, forecast, table, column in table, etc.) or modify an existing anything, add information on how to run the queries on postgres directly, how to view and make sense of the alerts and add new ones or modify existing ones. Make sure the code does not include the etl on make up fix that I asked to be reverted.

*Result:* new `docs/DEVELOPER_GUIDE.md`: a map of the code; the development loop; recipes for endpoints, pages, migrations, columns, tables, views, data-quality rules, forecast models and logic, assistant tools, settings and tests; querying Postgres; alerts, metrics and the dashboard (viewing, interpreting, changing, adding); a pre-commit checklist. Linked from the README and OVERVIEW document tables. Checked that the reverted start-up ETL change is absent (`make up` still runs the `etl` service on every start). No application code changed.
