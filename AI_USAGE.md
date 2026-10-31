# AI-assisted development

This file covers the assignment's "AI-Assisted Development" requirement: which tools were used, the important prompts, what the AI produced, the architecture and debugging help it gave, and what changed after review.

Detailed records:

| File | Contents |
|---|---|
| [`docs/ai/PROMPTS.md`](docs/ai/PROMPTS.md) | The important prompts and standing instructions, verbatim, in order |
| [`docs/ai/DEVELOPMENT_LOG.md`](docs/ai/DEVELOPMENT_LOG.md) | What the AI generated in each phase, plus the architecture and debugging help it gave |
| [`docs/ai/CHANGES_AFTER_REVIEW.md`](docs/ai/CHANGES_AFTER_REVIEW.md) | Material changes made after reviewing or running AI-generated output |

---

## Tools used

| Tool | Used for |
|---|---|
| **Claude (Anthropic)**, Opus model, through claude.ai with an agentic workspace (file editing, shell, a local PostgreSQL 16) | Reading the brief, profiling the data, architecture and planning, writing code, tests and docs, and checking SQL against a real Postgres |
| **Claude Docs** (inside claude.ai) | The planning document: modules, tech stack, integration diagram, 3-day build order |
| **Python validator script from Claude's data-visualization guidance** | Checking that the chart colors are distinguishable under color-vision deficiency, in light and dark mode |

No other AI tools (Copilot, ChatGPT, etc.) were used.

## How AI was used

The work ran as a pair-programming loop:

1. **I set direction:** what to build, scope, time budget (3 days), and when to move on.
2. **The AI proposed a plan** (modules, stack, build order) and then implemented each stage.
3. **The AI checked what it could in its own sandbox.** The sandbox had no Docker and no package downloads, so it:
   - ran the SQL migrations, the loader, the outbox and the LMS sync against a local PostgreSQL 16, using a small stand-in for the database driver
   - ran the two mock external systems locally and drove the integrations against them
   - ran the landing-zone ingest against the local PostgreSQL with an in-memory blob store, and the assistant against a small local server standing in for the model server (Ollama, OpenAI-compatible, Azure)
   - ran the unit tests that need no missing library, and some frontend tests with a small stand-in runner
   - type-checked the TypeScript with stand-in declarations for the libraries it couldn't install

   What it checked, and what it couldn't, is listed for each phase in [`DEVELOPMENT_LOG.md`](docs/ai/DEVELOPMENT_LOG.md).
4. **I ran everything for real on my machine** (WSL2, Docker): `make up`, `make lint`, `make test`, `make test-db`, `make web-test`, `make e2e` and `make load`. I reported failures back, and they were fixed (see [`CHANGES_AFTER_REVIEW.md`](docs/ai/CHANGES_AFTER_REVIEW.md), section A).
5. **I committed each milestone to git myself,** after reviewing the diff.

## What was AI-generated

Most of the code and SQL in this repository was first written by the AI:

- the database schema and migrations
- the ETL and its data-quality rules
- the FastAPI service
- the React app
- the two mock external systems
- the Azure landing zone (Blob Storage and Storage Queue), uploads of one data type, and the plain-language assistant (Ollama by default)
- the Docker and Makefile setup, CI, and the Prometheus and Grafana configuration
- the tests at every level (unit, database, frontend, browser, load)
- the documentation

The design decisions and the reasons for them are in [`docs/DECISIONS.md`](docs/DECISIONS.md); [`docs/PROGRESS.md`](docs/PROGRESS.md) is the Day-1 snapshot.

I take responsibility for all submitted work. I reviewed it, ran it, tested it, and can explain and modify every part of it.

## Where the AI's help mattered most

- **Data profiling before design.** The AI profiled every sheet first and found the dataset's quality problems: grades on unfinished terms, over-capacity sections, letter grades that contradict scores, and activity outside term dates. It also found how thin each course's history is: no course was offered in all 6 terms. These findings shaped the ETL (flag rather than drop), the metric definitions (demand includes the waitlist) and the forecasting approach (pool across courses).
- **Finding logical inconsistencies on request.** Asked whether the data held contradictions the rules missed, the AI tested about 40 candidates in SQL and reported the ones that occur (still *Enrolled* in closed terms, enrolled before the entry year, graduates short of their program's credits, double-booked rooms, instructors and students, and more), with counts and which could be legitimate; I chose which to add as rules (all but one: 17 new rules, 3 of them for review).
- **Architecture:**
  - a layered schema (`raw` / `etl` / `core` / `analytics` / `integration`)
  - an idempotent, transactional loader
  - an outbox pattern for the integration
  - a request ID that follows each request from the browser through every service
- **Debugging.** See the debugging section of [`DEVELOPMENT_LOG.md`](docs/ai/DEVELOPMENT_LOG.md).

## Limits I watched for

- **The AI could not run Docker, FastAPI, the frontend build, Playwright, k6, Azurite, Ollama or Azure services in its sandbox.** Their behavior was confirmed by me running the stack and the test suites locally; each such first run is recorded in [`CHANGES_AFTER_REVIEW.md`](docs/ai/CHANGES_AFTER_REVIEW.md), section A, when it needed a fix.
- **The AI's own sandbox caused one packaging mistake:** a `.env` file ended up in a delivered zip. I caught it before unzipping; the root cause was fixed and a guard added (see [`CHANGES_AFTER_REVIEW.md`](docs/ai/CHANGES_AFTER_REVIEW.md)).
- **Generated text in the product.** The assistant's answers and summaries come from an LLM. They are built only from read-only tool results and SQL-computed facts, list their sources, are labeled as generated, and are stored for review.
- **Analytical claims** (e.g. "fill rate runs at 40–49%") were computed from the data with code, not estimated. They can be reproduced with `make psql` and the queries in [`docs/DECISIONS.md`](docs/DECISIONS.md#3-analytics-and-forecasting) (*Reproducing the figures*).
