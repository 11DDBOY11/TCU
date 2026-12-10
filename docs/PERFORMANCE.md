# Performance & Efficiency Engineering

## Measured Bottlenecks & Fixes
1. **Backtest Cold-Start Latency**:
   - *Before*: `GET /evaluation/backtest?horizon_days=7` re-trained pooled `HistGradientBoostingRegressor` across 4 rolling-origin cutoffs on every request (**8,589 ms** locally; ~30s on Render free CPU), and was triggered on every dashboard load.
   - *After*:
     - Frontend lazy-loads Evaluation endpoints only when the **Policy Replay, Backtest & Audit** tab is opened.
     - Backend pre-warms `_BACKTEST_CACHE[(7, row_count)]` during `lifespan` startup and invalidates on CSV import/reset.
2. **N+1 Query Elimination**:
   - Added `joinedload` on `Route`, `TransferProposal.medicine`, `from_facility`, `to_facility`, `batch`.
   - Verified by `test_query_count_bounded_no_n_plus_one`: `/network/overview` and `/alerts` each execute `<= 8` SQL queries regardless of proposal count.
3. **Database Indexing**:
   - Composite indexes on `batches(facility_id, medicine_id, status, expiry_day)`, `daily_consumption(facility_id, medicine_id, day_index)`, `transfer_proposals(scenario_name, status)`, and `audit_events(created_at)`.
4. **Transport & Frontend Bundle Optimization**:
   - `GZipMiddleware(minimum_size=500)` on FastAPI responses.
   - `Cache-Control: public, max-age=31536000, immutable` on hashed `/assets/*`.
   - `React.lazy` + `Suspense` code-splitting for all 4 tab views + `React.memo` on `DashboardTab`.
