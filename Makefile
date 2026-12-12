# Developer entry points. Run `make help` for the list.
SHELL := /bin/bash
.DEFAULT_GOAL := help

COMPOSE      := docker compose
DBT          := dbt --no-use-colors
DBT_ARGS     := --project-dir dbt --profiles-dir dbt
# Throwaway database used only by the test suite (see `make test-db`).
TEST_DB_PORT ?= 5433
TEST_DB_URL  ?= postgresql://pdip@localhost:$(TEST_DB_PORT)/pdip_test

.PHONY: help
help: ## Show this help
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

# ----------------------------------------------------------------------------- platform
.env:
	@cp .env.example .env
	@python3 -c "import secrets,re,pathlib; p=pathlib.Path('.env'); p.write_text(re.sub(r'^PDIP_DB_PASSWORD=.*$$', 'PDIP_DB_PASSWORD=' + secrets.token_urlsafe(24), p.read_text(), flags=re.M))"
	@echo "Created .env with a random database password."

.PHONY: env
env: .env ## Create .env from .env.example (random password)

.PHONY: up
up: .env ## Build images and start the whole platform
	$(COMPOSE) up -d --build --wait
	@echo ""
	@echo "  Dagster UI : http://localhost:3000"
	@echo "  REST API   : http://localhost:8000/docs"
	@echo "  Dashboard  : http://localhost:8501"

.PHONY: down
down: ## Stop the platform (data is kept)
	$(COMPOSE) down

.PHONY: destroy
destroy: ## Stop the platform and DELETE the database volume
	$(COMPOSE) down -v

.PHONY: ps
ps: ## Show service status
	$(COMPOSE) ps

.PHONY: logs
logs: ## Follow logs of all services
	$(COMPOSE) logs -f --tail=100

.PHONY: run-pipeline
run-pipeline: ## Queue the full pipeline (ingest all sources + dbt build) in Dagster
	$(COMPOSE) exec dagster-webserver dagster job launch -j full_platform_job -w /opt/dagster/workspace.yaml

.PHONY: ingest
ingest: ## Run ingestion for all sources directly (without Dagster)
	$(COMPOSE) exec api pdip ingest all

.PHONY: dbt-build
dbt-build: ## Run dbt build (models + tests) inside the stack
	$(COMPOSE) exec api $(DBT) build $(DBT_ARGS)

# ----------------------------------------------------------------------------- development
.PHONY: install
install: ## Install dependencies and git hooks
	uv sync
	uv run pre-commit install

.PHONY: format
format: ## Auto-format code
	uv run ruff format .
	uv run ruff check --fix .

.PHONY: lint
lint: ## Lint, check formatting and type-check
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

.PHONY: test-db
test-db: ## Start a throwaway PostgreSQL container for the test suite
	@# Disposable, bound to 127.0.0.1 only: password-less (trust) authentication.
	docker run -d --rm --name pdip-test-db \
		-e POSTGRES_USER=pdip -e POSTGRES_DB=pdip_test -e POSTGRES_HOST_AUTH_METHOD=trust \
		-p 127.0.0.1:$(TEST_DB_PORT):5432 postgres:16-alpine
	@until docker exec pdip-test-db pg_isready -U pdip -d pdip_test >/dev/null 2>&1; do sleep 1; done
	@echo "Test database ready on port $(TEST_DB_PORT)."

.PHONY: test-db-stop
test-db-stop: ## Stop the test database container
	docker stop pdip-test-db

.PHONY: test-unit
test-unit: ## Run unit tests (no database needed)
	uv run pytest tests/unit

.PHONY: test
test: ## Run the full test suite (needs `make test-db`)
	PDIP_TEST_DATABASE_URL=$(TEST_DB_URL) uv run pytest --cov --cov-report=term-missing

.PHONY: dbt-docs
dbt-docs: ## Generate and serve dbt docs (needs a reachable database)
	cd dbt && uv run $(DBT) docs generate --profiles-dir . && uv run $(DBT) docs serve --profiles-dir . --port 8080

.PHONY: clean
clean: ## Remove caches and build artefacts
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage coverage.xml htmlcov dbt/target dbt/logs
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
