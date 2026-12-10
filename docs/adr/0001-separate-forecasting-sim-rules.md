# ADR 0001: Strict Separation of Forecasting, Simulation, and Rules Engines

## Status
Accepted

## Context
Coupling demand forecasting directly into inventory approval rules makes recommendations opaque and risks silently moving unsafe stock when a model over- or under-predicts.

## Decision
Keep three independent modules under `backend/app/engines/`:
1. `forecasting.py` estimates demand from censored observed dispensing (never reading simulator `actual_demand`).
2. `simulator.py` projects batch-level FEFO stock day by day (`Receipts -> Expiry -> Reservations -> Dispensing`).
3. `rules.py` applies deterministic hard safety, reserve, expiry, storage, and route ETA filters before ranking.

## Consequences
Every recommendation is reproducible from its input snapshot, rule version, and forecast version, and unit/property tests can verify invariants independently.
