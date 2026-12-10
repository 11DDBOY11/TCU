.PHONY: install lint typecheck test test-cov build run check

install:
	cd backend && pip install -r requirements.txt
	cd frontend && npm ci

lint:
	cd backend && python -m ruff check app tests && python -m ruff format --check app tests
	cd frontend && npm run lint

typecheck:
	cd backend && python -m mypy app
	cd frontend && npm run typecheck

test:
	cd backend && python -m pytest -v
	cd frontend && npm test

test-cov:
	cd backend && python -m pytest --cov=app --cov-report=term-missing --cov-fail-under=90
	cd frontend && npm run test:cov

build:
	cd frontend && npm run build

run:
	cd backend && uvicorn app.main:asgi_app --reload --port 8000

check: lint typecheck test-cov build
