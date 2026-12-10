# Phase 0 Baseline Audit

Date: 2026-12-10

## Baseline Findings

| Check | Baseline Result | Root Cause | Planned Fix |
|---|---|---|---|
| `pytest --cov=app` | 12 passed, **87% coverage** (`1360` stmts, `177` miss) | Missing tests for `csv_importer.py` (61%), `main.py` (75%), `db.py` (64%), `workflow_service.py` (83%), and property-based FEFO invariants | Add unit, property-based (`hypothesis`), auth/rate-limit, and lifecycle tests to reach **>=95%** |
| `ruff check` | **198 errors** | Legacy `typing.Dict/List/Tuple/Optional`, unsorted imports, `datetime.utcnow()`, missing docstrings | Configure `pyproject.toml` (`E,F,I,B,UP,SIM,C90,N,D`), use Python 3.11+ type syntax & `datetime.now(UTC)`, add Google-style docstrings |
| `mypy app` | **93 errors in 6 files** | SQLAlchemy 1.x `Column(...)` style instead of 2.0 `Mapped[...]` + `mapped_column(...)` | Migrate `models.py` to `Mapped[]`/`mapped_column()`, add `mypy` strict config |
| `bandit -r app` | 0 high/medium findings | — | Add `bandit` to CI and pre-commit |
| `pip-audit` | Checked in Phase 0 | — | Pin dependencies and run `pip-audit` in CI |
| `npm audit --audit-level=high` | **2 vulnerabilities** (1 moderate, 1 high: `esbuild <=0.24.2` via `vite 5.4.21`) | Outdated `vite` 5.x | Upgrade `vite` to `>=6.4.3` / `^7.0.0` |
| `frontend` tooling | `tsc --noEmit` passes, **no ESLint, Prettier, Vitest, or Playwright/axe** | Missing frontend lint, test, and E2E a11y setup | Add ESLint (`typescript-eslint`, `react-hooks`, `jsx-a11y`), Prettier, Vitest + RTL (>=85% cov), Playwright + `@axe-core/playwright` |
| Auth & Rate Limiting | Demo `X-Demo-Role` header trusted directly; no rate limiting | MVP header-based role switcher | Add `/auth/demo-login` issuing HMAC-signed JWTs (`PyJWT`), central RBAC dependency, in-memory rate limiter, and strict CSP without `unsafe-inline` scripts |
| Config & Observability | Magic numbers in engines/main; no structured JSON logging or request-id | Inline constants | Add `pydantic-settings` `Settings` (`config.py`), structured JSON logger, `RequestIdMiddleware`, and standardized `{error: {code, message, details, request_id}}` envelope |
