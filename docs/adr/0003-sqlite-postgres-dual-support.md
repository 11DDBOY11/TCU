# ADR 0003: Dual SQLite WAL / PostgreSQL Persistence via SQLAlchemy 2.0

## Status
Accepted

## Context
The MVP must run zero-config locally and in Render free-tier deployments while supporting PostgreSQL in multi-instance hospital pilots.

## Decision
Use SQLAlchemy 2.0 typed `Mapped[...]` ORM models configured by `Settings.database_url` (`sqlite:///./tcu_mvp.db` with WAL + `busy_timeout=5000` by default; PostgreSQL 16 via `docker-compose.yml` or managed Postgres).

## Consequences
Full relational integrity and atomic conditional updates work identically in local dev, CI, and production Postgres.
