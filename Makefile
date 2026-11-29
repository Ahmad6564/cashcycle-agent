.DEFAULT_GOAL := help
COMPOSE := docker compose
SHELL := /bin/sh

.PHONY: help env up down logs ps restart build migrate revision test test-local lint fmt typecheck shell psql redis-cli seed demo reset clean

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
	 | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

env: ## Create .env from .env.example if it does not exist
	@test -f .env || (cp .env.example .env && echo "created .env - add ANTHROPIC_API_KEY")

up: env ## Build and start every service (api, worker, web, postgres, redis, mailpit)
	$(COMPOSE) up -d --build
	@echo "API      http://localhost:8000/health"
	@echo "Docs     http://localhost:8000/docs"
	@echo "Web      http://localhost:3000"
	@echo "Mailpit  http://localhost:8025"

down: ## Stop services (volumes kept)
	$(COMPOSE) down

ps: ## Show service status
	$(COMPOSE) ps

logs: ## Tail logs of all services
	$(COMPOSE) logs -f --tail=100

restart: ## Restart api and worker
	$(COMPOSE) restart api worker

build: ## Rebuild images
	$(COMPOSE) build

migrate: env ## Apply Alembic migrations
	$(COMPOSE) run --rm migrate

revision: ## Autogenerate a migration: make revision m="add x"
	$(COMPOSE) run --rm api alembic revision --autogenerate -m "$(m)"

test: env ## Run the backend test suite inside the api image
	$(COMPOSE) run --rm --no-deps api pytest

test-local: ## Run the backend test suite on the host (needs backend/.venv)
	cd backend && python -m pytest

lint: ## ruff check
	$(COMPOSE) run --rm --no-deps api ruff check app tests

fmt: ## ruff format
	$(COMPOSE) run --rm --no-deps api ruff format app tests

typecheck: ## mypy (strict on core/)
	$(COMPOSE) run --rm --no-deps api mypy app

shell: ## Shell inside the api container
	$(COMPOSE) run --rm api bash

psql: ## psql session against the dev database
	$(COMPOSE) exec postgres psql -U cashcycle -d cashcycle

redis-cli: ## redis-cli session
	$(COMPOSE) exec redis redis-cli

seed: ## Load the synthetic tenant (Phase 1 onwards)
	$(COMPOSE) run --rm api python -m app.seed.generate --seed 42

demo: ## Reset, seed and run demo scenarios 1-4 (Phase 6)
	$(COMPOSE) run --rm api python -m app.seed.scenarios --all

reset: ## Drop the database volume and re-migrate
	$(COMPOSE) down -v
	$(MAKE) up

clean: ## Remove containers, volumes and build caches
	$(COMPOSE) down -v --remove-orphans
