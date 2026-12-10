# Problem Statement Alignment Traceability Matrix

| Requirement | Implementation | Endpoint / UI | Test Proof |
|---|---|---|---|
| 3 facilities, 10–20 SKUs, 180d synthetic data | `backend/app/seed.py` (`FAC-A/B/C`, 12 SKUs, 180 days) | `GET /network/overview` | `test_scenarios.py` |
| Predictive Stockout Intelligence (censored demand, pooled GBM) | `backend/app/engines/forecasting.py` | `POST /simulation/runs`, `GET /evaluation/backtest` | `test_engines.py::test_forecasting_censored_stockout_and_missing_reports` |
| Medicine Expiry Intelligence (FEFO unused batch risk) | `backend/app/engines/simulator.py`, `serializers.py` | Dashboard **Expiry Intelligence** card | `test_engines.py::test_simulator_fefo_expiry_before_dispensing` |
| Smart Redistribution (ETA, reserve, shelf life, cold-chain exclusion) | `backend/app/engines/rules.py` | **Transfer & Procurement Review** tab | `test_scenarios.py::test_decision_engine_worked_ending_1_and_ending_2` |
| Procurement Planning (inbound POs, pack rounding, no false prevention claim) | `backend/app/engines/rules.py` | `Escalated/Procurement` status & PO badges | `test_scenarios.py::test_decision_engine_worked_ending_1_and_ending_2` |
| AI Decision Intelligence (reason codes, rejected alternatives, sensitivity) | `backend/app/engines/rules.py` (`ReasonCode` `StrEnum`) | Plain-language toggle & Review tab | `test_scenarios.py::test_decision_engine_worked_ending_1_and_ending_2` |
| Worked Medicine X Scenario (Ending 1: 6u B→A; Ending 2: refused & escalated) | `seed.py`, `workflow_service.py`, `GuidedDemoPanel.tsx` | **Guided Demo** panel | `test_scenarios.py::test_decision_engine_worked_ending_1_and_ending_2` |
| Stakeholder Views (Patient, Doctor, Pharmacist, Procurement, Buyer) | `security.py`, `App.tsx`, `DashboardTab.tsx`, `EvaluationTab.tsx` | Role switcher & `/auth/demo-login` | `test_scenarios.py::test_doctor_role_criticality_and_security_headers` |
| Atomic Approval & Stock Integrity | `workflow_service.py` (`Proposed -> Approved -> In Transit -> Received`) | `POST /proposals/{id}/approve|dispatch|receive|cancel` | `test_scenarios.py::test_concurrent_approvals_cannot_double_reserve_and_stale_rejected` |
| 3-Policy Replay & Impact/ROI | `simulator.py`, `EvaluationTab.tsx` | `GET /evaluation/replay` | `test_scenarios.py::test_policy_replay_and_csv_validation` |
