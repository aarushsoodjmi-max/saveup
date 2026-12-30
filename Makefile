.PHONY: help dev down install migrate test lint typecheck check lock openapi audit smoke

BACKEND := cd backend &&

help:
	@echo "make dev        start API + MySQL + Redis in Docker (migrations run automatically)"
	@echo "make down       stop the stack (add 'docker compose down -v' to wipe data)"
	@echo "make install    install backend dev dependencies into the active virtualenv"
	@echo "make migrate    alembic upgrade head against DATABASE_URL"
	@echo "make test       backend tests (needs MySQL + Redis, e.g. 'docker compose up -d mysql redis')"
	@echo "make check      ruff + mypy + tests"
	@echo "make lock       regenerate requirements*.txt (needs uv)"
	@echo "make openapi    write backend/openapi.json"
	@echo "make smoke      end-to-end journey against a running API (see scripts/e2e_smoke.py for the env it needs)"
	@echo "make audit      pip-audit + npm audit"

dev:
	docker compose up --build

down:
	docker compose down

install:
	$(BACKEND) pip install --require-hashes -r requirements-dev.txt

migrate:
	$(BACKEND) alembic upgrade head

test:
	$(BACKEND) pytest

lint:
	$(BACKEND) ruff check .

typecheck:
	$(BACKEND) mypy

check: lint typecheck test

lock:
	$(BACKEND) uv pip compile --universal --python-version 3.11 --generate-hashes requirements.in -o requirements.txt
	$(BACKEND) uv pip compile --universal --python-version 3.11 --generate-hashes -c requirements.txt requirements-dev.in -o requirements-dev.txt

openapi:
	$(BACKEND) python -m scripts.export_openapi openapi.json

audit:
	$(BACKEND) pip-audit -r requirements-dev.txt
	cd web && npm audit

smoke:
	$(BACKEND) python -m scripts.e2e_smoke
