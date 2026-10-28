SHELL := /bin/bash
COMPOSE := docker compose
DATASET := /data/University_Student_Synthetic_Dataset.xlsx
-include .env

.PHONY: env-file monitoring monitoring-down monitoring-reload reset-password sis-failures sis-timeouts sis-healthy up down reset build migrate etl forecast etl-dry test test-db lint logs psql web-dev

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

web-dev:  ## Frontend with hot reload on :5173 (API must be running: make up)
	cd web && npm install && npm run dev

down:  ## Stop everything, including monitoring if it is running
	$(COMPOSE) --profile monitoring down

reset: env-file  ## Wipe all volumes (database, SIS, monitoring) and start from scratch
	$(COMPOSE) --profile monitoring down -v
	$(MAKE) up

build: env-file
	$(COMPOSE) build

migrate: env-file
	$(COMPOSE) run --rm migrate

etl: env-file  ## Re-run the load (idempotent)
	$(COMPOSE) run --rm etl

forecast: env-file  ## Run a new forecast for the next open term
	$(COMPOSE) run --rm forecast

etl-dry: env-file  ## Validate the workbook without touching the database
	$(COMPOSE) run --rm --no-deps etl python -m app.etl.run --file $(DATASET) --dry-run

test: env-file  ## Unit tests (no database)
	$(COMPOSE) run --rm --no-deps -v $(PWD)/data:/data:ro migrate pytest -q tests/unit

test-db: env-file  ## Integration tests against the compose database
	$(COMPOSE) run --rm -v $(PWD)/data:/data:ro -e DATASET_PATH=$(DATASET) migrate pytest -q tests/integration

lint: env-file
	$(COMPOSE) run --rm --no-deps migrate sh -c "ruff check . && mypy app"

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

# ---- monitoring (Prometheus + Grafana, opt-in) ----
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
