SHELL := /bin/bash
COMPOSE := docker compose
DATASET := /data/University_Student_Synthetic_Dataset.xlsx
-include .env

.PHONY: ai ai-down api-types dashboard env-file e2e ingest-once ingestions load web-test lms-sync lms-burst lms-failures lms-healthy monitoring monitoring-down monitoring-reload reset-password sis-failures sis-timeouts sis-healthy up down reset build migrate etl forecast etl-dry test test-db lint logs psql web-dev

# Creates .env from the example only if it is missing. Deliberately not a rule named .env:
# make would then try to (re)create it on every run because of the include above.
env-file:
	@test -f .env || cp .env.example .env

up: env-file  ## Build and start everything (db -> migrate -> etl -> api -> web), then print the load summary
	$(COMPOSE) up -d --build
	$(COMPOSE) wait etl forecast
	$(COMPOSE) logs --no-log-prefix migrate etl forecast
	@echo ""
	@echo "App:      http://localhost:$(or $(WEB_PORT),8080)"
	@echo "API docs: http://localhost:$(or $(API_PORT),8000)/api/docs"

web-test:  ## Frontend unit and component tests (Vitest, in Docker; no local Node needed)
	docker build --target test -t university-enrollment/web-test:local ./web
	docker run --rm university-enrollment/web-test:local

web-dev:  ## Frontend with hot reload on :5173 (API must be running: make up)
	cd web && npm install && npm run dev

down:  ## Stop everything, including monitoring and the local model if they are running
	$(COMPOSE) --profile monitoring --profile ai down

reset: env-file  ## Wipe all volumes (database, SIS, monitoring) and start from scratch
	$(COMPOSE) --profile monitoring down -v
	$(MAKE) up

build: env-file
	$(COMPOSE) build

migrate: env-file
	$(COMPOSE) run --rm migrate

etl: env-file  ## Re-run the load (idempotent); or one file in data/: make etl FILE=data/new.csv TYPE=enrollment
	$(if $(FILE),$(COMPOSE) run --rm etl python -m app.etl.run --file /data/$(notdir $(FILE)) --type $(or $(TYPE),workbook),$(COMPOSE) run --rm etl)

forecast: env-file  ## Run a new forecast for the next open term
	$(COMPOSE) run --rm forecast

etl-dry: env-file  ## Validate without loading; one data type (checked against the database): FILE=data/x.csv TYPE=enrollment
	$(COMPOSE) run --rm --no-deps etl python -m app.etl.run --file $(if $(FILE),/data/$(notdir $(FILE)),$(DATASET)) --type $(or $(TYPE),workbook) --dry-run

test: env-file  ## Unit tests (no database)
	$(COMPOSE) run --rm --no-deps --build -v $(PWD)/data:/data:ro migrate pytest -q tests/unit

test-db: env-file  ## Integration tests against the compose database
	$(COMPOSE) run --rm --build -v $(PWD)/data:/data:ro -e DATASET_PATH=$(DATASET) migrate pytest -q tests/integration

lint: env-file  ## ruff, mypy, API-types drift, and the monitoring checks (all blocking in CI)
	$(COMPOSE) run --rm --no-deps --build -e MYPY_CACHE_DIR=/tmp/mypy -e RUFF_CACHE_DIR=/tmp/ruff \
		-v $(PWD)/web/src/api:/web-api:ro -v $(PWD)/ops:/ops:ro migrate \
		sh -c "ruff check . && mypy && python -m app.api.typescript --check /web-api/schema.gen.ts \
		&& python /ops/check_metrics.py --metrics app/metrics.py --ops /ops && python /ops/grafana/make_dashboard.py --check"

dashboard: env-file  ## Regenerate ops/grafana/dashboards/enrollment.json from ops/grafana/make_dashboard.py
	$(COMPOSE) run --rm --no-deps -T -v $(PWD)/ops:/ops:ro migrate python /ops/grafana/make_dashboard.py --stdout \
		> ops/grafana/dashboards/.enrollment.tmp && mv ops/grafana/dashboards/.enrollment.tmp ops/grafana/dashboards/enrollment.json \
		|| { rm -f ops/grafana/dashboards/.enrollment.tmp; exit 1; }
	@echo "wrote ops/grafana/dashboards/enrollment.json (Grafana picks it up within seconds)"

api-types: env-file  ## Regenerate web/src/api/schema.gen.ts from the API's Pydantic models
	$(COMPOSE) run --rm --no-deps --build -T migrate python -m app.api.typescript > web/src/api/.schema.tmp.ts \
		&& mv web/src/api/.schema.tmp.ts web/src/api/schema.gen.ts || { rm -f web/src/api/.schema.tmp.ts; exit 1; }
	@echo "wrote web/src/api/schema.gen.ts"

reset-password: env-file  ## Recovery: temporary password for EMAIL=someone@example.edu (prompts for it)
	$(COMPOSE) run --rm migrate python -m app.auth.cli reset-password --email $(EMAIL)

logs:
	$(COMPOSE) logs -f

psql: env-file
	$(COMPOSE) exec db sh -c 'psql -U $$POSTGRES_USER -d $$POSTGRES_DB'

# ---- integration demo: change the mock SIS's behaviour at runtime ----
SIS_ADMIN = curl -s -X POST http://localhost:$(or $(SIS_PORT),9000)/admin/failure-mode \
	-H "Authorization: Bearer $(SIS_API_TOKEN)" -H "Content-Type: application/json"

sis-failures: env-file  ## Make the SIS fail a share of requests, e.g. make sis-failures RATE=0.7
	@$(SIS_ADMIN) -d '{"failure_rate": $(or $(RATE),0.7)}'; echo

sis-timeouts: env-file  ## SIS stores the plan but answers too late (tests idempotent replay)
	@$(SIS_ADMIN) -d '{"timeout_rate": $(or $(RATE),1.0), "failure_rate": 0}'; echo

sis-healthy: env-file  ## Back to the dataset's normal failure rate
	@$(SIS_ADMIN) -d '{"failure_rate": 0.05, "timeout_rate": 0}'; echo

# ---- LMS sync demo: the sync runs every 30 s on its own; these drive the mock LMS ----
LMS_URL = http://localhost:$(or $(LMS_PORT),9100)/admin
LMS_ADMIN = curl -s -X POST -H "Authorization: Bearer $(LMS_API_TOKEN)" -H "Content-Type: application/json"

lms-sync: env-file  ## Pull from the LMS now and print what was stored
	$(COMPOSE) exec -T lms-sync python -m app.integration.lms_sync

ingest-once: env-file  ## Landing zone: handle queued events and scan for unprocessed workbooks now
	$(COMPOSE) exec -T ingest python -m app.ingest.service --once

ingestions: env-file  ## Landing zone: the most recent workbooks and what happened to them
	@$(COMPOSE) exec -T db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c "SELECT ingestion_id, original_name, data_type, status, trigger, attempts, load_batch_id, left(error, 60) AS error, received_at FROM etl.ingestions ORDER BY ingestion_id DESC LIMIT 15"'

lms-burst: env-file  ## Add a backlog of activity to the LMS, e.g. make lms-burst COUNT=2000
	@$(LMS_ADMIN) $(LMS_URL)/burst -d '{"count": $(or $(COUNT),1000)}'; echo

lms-failures: env-file  ## Make the LMS fail a share of requests, e.g. make lms-failures RATE=0.8
	@$(LMS_ADMIN) $(LMS_URL)/failure-mode -d '{"failure_rate": $(or $(RATE),0.8)}'; echo

lms-healthy: env-file  ## Back to the default failure and rate-limit rates
	@$(LMS_ADMIN) $(LMS_URL)/failure-mode -d '{"failure_rate": 0.05, "rate_limit_rate": 0.03}'; echo

# ---- local LLM (Ollama, opt-in) ----
# The warm-up reads from /dev/null: with no terminal, `ollama run` reads its input to the end before sending the
# prompt, so it would otherwise wait on the keyboard. A failed warm-up is not fatal: the first question loads it.
ai: env-file  ## Start the local LLM (Ollama) and download LLM_MODEL once (a few GB); GPU=1 for NVIDIA
	$(COMPOSE) $(if $(GPU),-f docker-compose.yml -f docker-compose.gpu.yml) --profile ai up -d ollama
	$(COMPOSE) --profile ai run --rm ollama-pull
	@echo "Loading the model into memory (a minute or two on a CPU; the first question would otherwise wait)..."
	@$(COMPOSE) --profile ai exec -T ollama ollama run $(or $(LLM_MODEL),qwen2.5:7b) "Reply with OK." \
		< /dev/null > /dev/null 2>&1 \
		&& echo "Model ready: $(or $(LLM_MODEL),qwen2.5:7b). The Ask page and the summaries are on (refresh the page)." \
		|| echo "Could not preload the model; it loads on the first question. See: docker compose logs ollama"

# ---- monitoring (Prometheus + Grafana, opt-in) ----

ai-down:  ## Stop the local LLM (keeps the downloaded model)
	$(COMPOSE) --profile ai stop ollama

monitoring: env-file  ## Start Prometheus and Grafana next to a running stack (make up first)
	@test -n "$(GRAFANA_ADMIN_PASSWORD)" || { echo "Set GRAFANA_ADMIN_PASSWORD in .env first"; exit 1; }
	$(COMPOSE) --profile monitoring up -d --no-deps prometheus grafana
	@echo ""
	@echo "Grafana:    http://localhost:$(or $(GRAFANA_PORT),3000)  (user admin, password from .env)"
	@echo "Prometheus: http://localhost:$(or $(PROMETHEUS_PORT),9090)/alerts"

monitoring-down:  ## Stop Prometheus and Grafana (keeps their data)
	$(COMPOSE) --profile monitoring stop prometheus grafana

monitoring-reload: env-file  ## Reload Prometheus after editing ops/prometheus/*.yml
	curl -s -X POST http://localhost:$(or $(PROMETHEUS_PORT),9090)/-/reload && echo "reloaded"

# ---- end-to-end smoke test (Playwright in Docker; needs the stack running: make up) ----
E2E_USER = $(COMPOSE) exec -T -e NEW_PASSWORD api python -m app.auth.cli ensure-user --ready

e2e: env-file  ## Browser test of the demo path against the running stack; report in e2e/results/report
	@mkdir -p e2e/results && chmod a+rwx e2e/results   # the container's user is not the host's
	@export NEW_PASSWORD=$$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 24); \
	$(E2E_USER) --email e2e-admin@example.edu --name "E2E Admin" --role admin && \
	$(E2E_USER) --email e2e-analyst@example.edu --name "E2E Analyst" --role analyst && \
	E2E_PASSWORD=$$NEW_PASSWORD $(COMPOSE) --profile e2e run --rm --build e2e

# ---- load test (k6 in Docker; needs the stack running: make up) ----
load: env-file  ## Load test of the read path, e.g. make load VUS=50 DURATION=3m; summary in load/results
	@mkdir -p load/results && chmod a+rwx load/results
	@export NEW_PASSWORD=$$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 24); \
	$(E2E_USER) --email load-analyst@example.edu --name "Load Test" --role analyst && \
	LOAD_EMAIL=load-analyst@example.edu LOAD_PASSWORD=$$NEW_PASSWORD VUS=$(or $(VUS),20) DURATION=$(or $(DURATION),1m) \
		$(COMPOSE) --profile load run --rm k6
