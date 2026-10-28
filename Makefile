SHELL := /bin/bash
COMPOSE := docker compose
DATASET := /data/University_Student_Synthetic_Dataset.xlsx

.PHONY: up down reset build migrate etl etl-dry test test-db lint logs psql

.env:
	cp .env.example .env

up: .env  ## Build and start everything (db -> migrate -> etl), then print the load summary
	$(COMPOSE) up -d --build
	$(COMPOSE) wait etl
	$(COMPOSE) logs --no-log-prefix migrate etl

down:
	$(COMPOSE) down

reset: .env  ## Wipe the database volume and start from scratch
	$(COMPOSE) down -v
	$(MAKE) up

build: .env
	$(COMPOSE) build

migrate: .env
	$(COMPOSE) run --rm migrate

etl: .env  ## Re-run the load (idempotent)
	$(COMPOSE) run --rm etl

etl-dry: .env  ## Validate the workbook without touching the database
	$(COMPOSE) run --rm --no-deps etl python -m app.etl.run --file $(DATASET) --dry-run

test: .env  ## Unit tests (no database)
	$(COMPOSE) run --rm --no-deps -v $(PWD)/data:/data:ro migrate pytest -q tests/unit

test-db: .env  ## Integration tests against the compose database
	$(COMPOSE) run --rm -v $(PWD)/data:/data:ro -e DATASET_PATH=$(DATASET) migrate pytest -q tests/integration

lint: .env
	$(COMPOSE) run --rm --no-deps migrate sh -c "ruff check . && mypy app"

logs:
	$(COMPOSE) logs -f

psql: .env
	$(COMPOSE) exec db sh -c 'psql -U $$POSTGRES_USER -d $$POSTGRES_DB'
