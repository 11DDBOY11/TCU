# Last-Mile Pharmacy Operations Decision-Support MVP

A simulated multi-facility pharmacy operations decision-support tool for predicting medicine shortages, identifying at-risk expiring batches (FEFO), proposing constrained cross-facility transfers, and escalating unsafe/uncovered shortages to procurement.

## Architecture
- **`backend/`**: FastAPI + SQLAlchemy (PostgreSQL via `DATABASE_URL` or local SQLite default) + separate `forecasting.py`, `simulator.py`, and `rules.py` engines.
- **`frontend/`**: React + Vite + TypeScript UI with 4 operational screens, role/facility switching, and scenario replay (Ending 1: Safe 6-unit transfer vs Ending 2: Unsafe transfer refused & escalated).

## Quick Start

### 1. Backend
```powershell
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

### 3. Run Automated Tests
```powershell
cd backend
python -m pytest -v tests/test_scenarios.py
```
