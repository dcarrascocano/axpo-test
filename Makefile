.DEFAULT_GOAL := help
UV ?= uv

.PHONY: help sync run lint typecheck test test-unit test-acceptance test-integration migrate migration docker-build docker-up docker-down docker-logs docker-ps frontend-build clean

help: ## Show available commands
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-20s %s\n", $$1, $$2}'

sync: ## Install/sync dependencies with uv
	$(UV) sync

run: migrate ## Apply migrations and run the API locally with auto-reload
	$(UV) run uvicorn app.main:app --reload

lint: ## Run ruff checks
	$(UV) run ruff check app tests alembic

typecheck: ## Run mypy strict checks on app code
	$(UV) run mypy app

test: ## Run unit, acceptance and skipped integration tests
	$(UV) run pytest -q

test-unit: ## Run unit tests
	$(UV) run pytest tests/unit -q

test-acceptance: ## Run acceptance tests
	$(UV) run pytest tests/acceptance -q

test-integration: ## Run real AEMET tests (requires AEMET_API_KEY and network)
	RUN_INTEGRATION_TESTS=1 $(UV) run pytest tests/integration -q

migrate: ## Apply Alembic migrations using .env DATABASE_URL (fallback sqlite)
	@set -a; if [ -f .env ]; then . ./.env; fi; set +a; $(UV) run alembic upgrade head

migration: ## Create an autogenerate migration: make migration NAME="description"
	@test -n "$(NAME)" || (echo "Usage: make migration NAME=\"description\"" && exit 1)
	@set -a; if [ -f .env ]; then . ./.env; fi; set +a; $(UV) run alembic revision --autogenerate -m "$(NAME)"

docker-build: ## Build API and frontend Docker images with Compose
	docker compose build

frontend-build: ## Build the frontend image standalone
	docker build -t axpo-weather-frontend ./frontend

docker-up: ## Start API + PostgreSQL in background and rebuild
	docker compose up -d --build

docker-down: ## Stop and remove Compose containers
	docker compose down

docker-logs: ## Follow API container logs
	docker compose logs -f api

docker-ps: ## Show Compose service status
	docker compose ps

clean: ## Remove Python test/lint caches and __pycache__ directories
	@find . -type d -name "__pycache__" -prune -exec rm -rf {} +
	@rm -rf .pytest_cache .ruff_cache .mypy_cache
	@echo "Caches cleaned"
