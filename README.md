# Last-Mile Pharmacy Operations Decision-Support Platform

An AI-powered medicine supply intelligence platform that predicts essential medicine shortages early, flags batches at risk of expiring unused (FEFO), recommends safe cross-facility stock redistribution, and escalates uncovered gaps to procurement with full auditability.

**Live Demo**: https://tcu-pharmacy-ops.onrender.com/

---

## Problem Statement Alignment

Healthcare networks frequently experience stockouts at one facility while nearby facilities hold surplus or soon-to-expire stock. This platform acts as a **decision-support layer** over a simulated 3-facility network (`FAC-A`, `FAC-B`, `FAC-C`), 12 medicine SKUs, and 180 days of synthetic daily consumption data.

### Five Core Intelligence Features
1. **Predictive Stockout Intelligence** (`backend/app/engines/forecasting.py`):
   - Compares Trailing Average, Weekday Baseline, and a pooled `HistGradientBoostingRegressor` across all `(facility, medicine)` series.
   - Treats missing reports as unknown and stockout-day zero dispensing as censored demand (never leaking simulator `actual_demand` into model inputs).
2. **Medicine Expiry Intelligence** (`backend/app/engines/simulator.py`):
   - Simulates day-by-day consumption in First-Expiry-First-Out (FEFO) order (`Receipts → Expiry → Reservations → Dispensing`) and surfaces specific batches projected to expire unused (e.g., `Batch B-17` at `FAC-B`).
3. **Smart Resource Redistribution** (`backend/app/engines/rules.py`):
   - Matches canonical SKUs (`medicine_identity, strength, dosage_form, normalized_unit`), enforces batch quality/storage exclusions (excluding cold-chain in MVP), checks route ETA `< first_shortage_day`, minimum remaining shelf-life, pack rounding, and donor reserve protection.
4. **Intelligent Procurement Planning** (`backend/app/engines/rules.py`):
   - Accounts for confirmed inbound POs, safety stock, and lead times; escalates to `Escalated/Procurement` without falsely claiming a late order prevents an immediate shortage.
5. **AI Decision Intelligence** (`backend/app/engines/rules.py`):
   - Generates structured reason codes, rejected alternatives, and *"What would change this recommendation"* explanations directly from stored facts.

### Canonical Worked Scenario (Two Endings)
- **Ending 1 (Safe Transfer Closes Gap)**: `FAC-A` has 5 units of `Medicine X` (shortage on Day 4, 5-unit gap before Day-7 PO). `FAC-B` has 100 units (projected min 84 vs 60 reserve) with `Batch B-17` (20 units expiring unused). `FAC-C` has 20 units but cannot spare a 2-unit pack without breaching its reserve. System recommends **6 units from B→A (ETA Day 1)**, reducing unmet demand from **5 → 0**.
- **Ending 2 (Unsafe Transfer Refused & Escalated)**: When route `B→A` is delayed past Day 4 (ETA Day 5), the rules engine refuses the transfer (`ROUTE_DELAYED_PAST_SHORTAGE`) and escalates to `Escalated/Procurement`.

---

## Architecture

- **`backend/app/`**:
  - `engines/forecasting.py`, `engines/simulator.py`, `engines/rules.py`: Strictly separated Forecasting, Simulation, and Rules engines.
  - `models.py` & `db.py`: 11-table SQLAlchemy schema (`medicines`, `facilities`, `batches`, `inventory_events`, `daily_consumption`, `purchase_orders`, `routes`, `forecast_runs`, `transfer_proposals`, `stock_reservations`, `audit_events`) supporting PostgreSQL (`DATABASE_URL`) and SQLite WAL.
  - `services/workflow_service.py`: Atomic stock reservation (`Proposed → Approved/Reserved → In Transit → Received`), idempotency keys, stale-snapshot revalidation, and RBAC.
  - `services/csv_importer.py`: CSV template validation with canonical SKU matching, duplicate detection, and formula-injection sanitization.
  - `services/serializers.py` & `main.py`: FastAPI REST API + unified SPA serving (`asgi_app`), strict security headers (CSP, COOP, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`), and pre-warmed backtest caching.
- **`frontend/src/`**:
  - Modular, strongly-typed React + TypeScript + Vite UI (`DashboardTab`, `TimelineTab`, `ReviewTab`, `EvaluationTab`) with full WCAG keyboard/screen-reader accessibility and role views (`Central Coordinator`, `Site Pharmacist`, `Doctor / Clinical Lead`, `Procurement Manager`, `Viewer`).

---

## Local Setup & Testing

```powershell
# 1. Backend
cd backend
pip install -r requirements.txt
uvicorn app.main:asgi_app --reload --port 8000

# 2. Frontend (separate terminal)
cd frontend
npm install
npm run dev

# 3. Automated Tests
cd backend
python -m pytest -v tests/
```
