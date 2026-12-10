.PHONY: check backend-test backend-lint backend-typecheck frontend-lint frontend-typecheck frontend-e2e tests

check: backend-test backend-lint backend-typecheck frontend-lint frontend-typecheck frontend-e2e tests

backend-test:
	uv run --project backend --extra test pytest backend/tests -q

backend-lint:
	uv run --project backend --extra dev ruff check backend

backend-typecheck:
	uv run --project backend --extra dev mypy backend/app

frontend-lint:
	cd frontend && npm install --no-audit --no-fund && npm run lint

frontend-typecheck:
	cd frontend && npm run typecheck

frontend-e2e:
	cd frontend && E2E_PORT_BASE=$$((40000 + ($$$$ % 1000) * 2)) npx playwright install chromium >/dev/null 2>&1 && E2E_PORT_BASE=$$((40000 + ($$$$ % 1000) * 2)) npm run test:e2e

tests:
	uv run --project backend --extra test pytest tests -q
