SHELL := /bin/bash
COMPOSE := docker compose
DATASET := /data/University_Student_Synthetic_Dataset.xlsx
-include .env

.PHONY: env-file up down reset build migrate etl etl-dry test test-db lint logs psql web-dev

# Creates .env from the example only if it is missing. Deliberately not a rule named .env:
# make would then try to (re)create it on every run because of the include above.
env-file:
	@test -f .env || cp .env.example .env

up: env-file  ## Build and start everything (db -> migrate -> etl -> api -> web), then print the load summary
	$(COMPOSE) up -d --build
	$(COMPOSE) wait etl
	$(COMPOSE) logs --no-log-prefix migrate etl
	@echo ""
	@echo "App:      http://localhost:$(or $(WEB_PORT),8080)"
	@echo "API docs: http://localhost:$(or $(API_PORT),8000)/api/docs"

web-dev:  ## Frontend with hot reload on :5173 (API must be running: make up)
	cd web && npm install && npm run dev

down:
	$(COMPOSE) down

reset: env-file  ## Wipe the database volume and start from scratch
	$(COMPOSE) down -v
	$(MAKE) up

build: env-file
	$(COMPOSE) build

migrate: env-file
	$(COMPOSE) run --rm migrate

etl: env-file  ## Re-run the load (idempotent)
	$(COMPOSE) run --rm etl

etl-dry: env-file  ## Validate the workbook without touching the database
	$(COMPOSE) run --rm --no-deps etl python -m app.etl.run --file $(DATASET) --dry-run

test: env-file  ## Unit tests (no database)
	$(COMPOSE) run --rm --no-deps -v $(PWD)/data:/data:ro migrate pytest -q tests/unit

test-db: env-file  ## Integration tests against the compose database
	$(COMPOSE) run --rm -v $(PWD)/data:/data:ro -e DATASET_PATH=$(DATASET) migrate pytest -q tests/integration

lint: env-file
	$(COMPOSE) run --rm --no-deps migrate sh -c "ruff check . && mypy app"

logs:
	$(COMPOSE) logs -f

psql: env-file
	$(COMPOSE) exec db sh -c 'psql -U $$POSTGRES_USER -d $$POSTGRES_DB'
