# Testing Strategy

## Multi-Layer Test Pyramid
1. **Unit & Engine Tests** (`backend/tests/test_engines.py`):
   - Censored stockout demand & missing report handling in `forecasting.py`.
   - Rolling-origin backtest across all 3 models (`trailing_average_14d`, `weekday_baseline`, `pooled_gbm`).
   - FEFO expiry-before-dispensing ordering in `simulator.py`.
   - Cold-chain & quarantined batch exclusions in `rules.py`.
   - Medicines & routes CSV ingestion in `csv_importer.py`.
2. **Property-Based Tests** (`backend/tests/test_security_and_properties.py` via `hypothesis`):
   - FEFO conservation of units (`opening + receipts - dispensed - expired == ending`) and non-negative stock across arbitrary demands and receipts.
   - CSV formula-injection sanitizer invariant (`=`, `+`, `-`, `@`, `\t`, `\r` never unescaped).
3. **Integration, Concurrency, & Security Tests** (`backend/tests/test_scenarios.py`, `test_security_and_properties.py`):
   - Canonical Medicine X scenario (Ending 1 safe 6u transfer & Ending 2 `ROUTE_DELAYED_PAST_SHORTAGE` escalation).
   - Multi-threaded concurrent approval race condition (`200` + `409`).
   - Stale snapshot rejection, idempotency keys, full `Proposed -> Approved/Reserved -> In Transit -> Received` lifecycle, and `cancel` reservation release.
   - Signed JWT `/auth/demo-login`, invalid token rejection, rate limiting, security headers, and bounded SQL query counts.
4. **Frontend Component & Accessibility Tests** (`frontend/src/test/App.test.tsx` via Vitest + Testing Library):
   - Dashboard, Guided Demo, Doctor view, Timeline, Review (modal reject flow), and Evaluation tab rendering & interactions.
