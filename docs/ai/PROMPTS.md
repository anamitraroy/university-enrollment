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
