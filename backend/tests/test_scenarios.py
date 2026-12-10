import os
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Use an isolated test SQLite DB
os.environ["DATABASE_URL"] = "sqlite:///./test_tcu.db"

from app.db import Base, get_db  # noqa: E402
from app.engines.rules import DonorCandidate, evaluate_transfer_and_procurement  # noqa: E402
from app.engines.simulator import SimBatch, SimReceipt, run_policy_replay, simulate_facility_medicine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Batch, Facility, Medicine, TransferProposal  # noqa: E402
from app.seed import seed_database  # noqa: E402
from app.services.csv_importer import import_csv_data  # noqa: E402
from app.services.workflow_service import run_simulation_and_generate_proposals  # noqa: E402


TEST_DB_URL = "sqlite:///./test_tcu.db"
test_engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False, "timeout": 30})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def setup_clean_db():
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    db = TestingSessionLocal()
    seed_database(db, reset=True)
    db.close()
    yield
    Base.metadata.drop_all(bind=test_engine)


def test_medicine_x_baseline_shortage_day_4_and_5_unit_gap():
    """Week 1 Exit Test: Medicine X reproduces first shortage on day 4 and 5-unit gap before day-7 delivery."""
    batches = [SimBatch(batch_id=1, batch_code="A-01", quantity=5, reserved=0, expiry_day=60)]
    demand = [1.0, 1.0, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0]
    receipts = [SimReceipt(arrival_day=7, quantity=40, expiry_day=97, batch_code="PO-7")]

    sim = simulate_facility_medicine(batches, demand, receipts, horizon_days=8, next_po_day=7)
    assert sim.first_shortage_day == 4
    assert sim.gap_before_next_receipt == 5
    assert sim.total_unmet_units == 5


def test_decision_engine_worked_ending_1_and_ending_2():
    """Week 2 Exit Test: Proposes 6 units from B, rejects C, and refuses unsafe transfer when delayed."""
    rec_batches = [SimBatch(batch_id=1, batch_code="A-01", quantity=5, reserved=0, expiry_day=60)]
    demand = [1.0, 1.0, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0]
    receipts = [SimReceipt(arrival_day=7, quantity=40, expiry_day=97, batch_code="PO-7")]

    cand_b = DonorCandidate(
        facility_id=2, facility_code="FAC-B", facility_name="Facility B",
        batch_id=3, batch_code="B-17", batch_qty_on_hand=20, batch_qty_reserved=0,
        batch_expiry_day=12, batch_status="active", batch_storage_type="ambient",
        donor_reserve_units=60, donor_min_projected_stock=84,
        donor_expiring_unused_units=20, route_active=True, route_transit_days=1, route_cost_per_pack=12.0,
    )
    cand_c = DonorCandidate(
        facility_id=3, facility_code="FAC-C", facility_name="Facility C",
        batch_id=5, batch_code="C-09", batch_qty_on_hand=20, batch_qty_reserved=0,
        batch_expiry_day=45, batch_status="active", batch_storage_type="ambient",
        donor_reserve_units=19, donor_min_projected_stock=20,
        donor_expiring_unused_units=0, route_active=True, route_transit_days=1, route_cost_per_pack=14.0,
    )

    # Ending 1: Safe transfer
    out1 = evaluate_transfer_and_procurement(
        medicine_sku="MED-X", medicine_storage_type="ambient", criticality="critical",
        pack_size=2, min_shelf_life_days=10, recipient_facility_id=1, recipient_code="FAC-A",
        recipient_batches=rec_batches, recipient_demand=demand, recipient_receipts=receipts,
        recipient_reserve_units=15, recipient_lead_time_days=7, recipient_review_period_days=7,
        donor_candidates=[cand_b, cand_c], horizon_days=8,
    )
    assert out1.action_type == "transfer"
    assert out1.selected_donor_code == "FAC-B"
    assert out1.selected_batch_code == "B-17"
    assert out1.proposed_qty == 6
    assert out1.eta_day == 1
    assert out1.expiry_saved_units == 6
    assert out1.timeline_after[3].unmet == 0  # day 4 unmet becomes 0
    assert any(r.facility_code == "FAC-C" and "DONOR_RESERVE_BREACH" in r.reason_codes for r in out1.rejected_alternatives)

    # Ending 2: Route B->A delayed to day 5 (after day-4 shortage) -> Refuses & escalates
    cand_b_delayed = DonorCandidate(**{**cand_b.__dict__, "route_transit_days": 5})
    out2 = evaluate_transfer_and_procurement(
        medicine_sku="MED-X", medicine_storage_type="ambient", criticality="critical",
        pack_size=2, min_shelf_life_days=10, recipient_facility_id=1, recipient_code="FAC-A",
        recipient_batches=rec_batches, recipient_demand=demand, recipient_receipts=receipts,
        recipient_reserve_units=15, recipient_lead_time_days=7, recipient_review_period_days=7,
        donor_candidates=[cand_b_delayed, cand_c], horizon_days=8,
    )
    assert out2.action_type == "procurement"
    assert out2.status == "Escalated/Procurement"
    assert out2.proposed_qty == 0
    assert "ROUTE_DELAYED_PAST_SHORTAGE" in out2.reason_codes


def test_api_lifecycle_idempotency_and_permissions():
    """Week 3 Exit Test: Full approval -> dispatch -> receive lifecycle, idempotency, and RBAC."""
    client = TestClient(app)
    res = client.post(
        "/simulation/runs",
        json={"scenario": "worked_ending_1", "horizon_days": 14},
        headers={"X-Demo-Role": "central_coordinator", "X-Demo-Facility": "NETWORK"},
    )
    assert res.status_code == 200

    alerts = client.get("/alerts?scenario=worked_ending_1").json()["alerts"]
    med_x_prop = next(a for a in alerts if a["medicine_sku"] == "MED-X" and a["to_facility_code"] == "FAC-A")
    pid = med_x_prop["id"]
    assert med_x_prop["proposed_qty"] == 6
    assert med_x_prop["from_facility_code"] == "FAC-B"

    # Viewer cannot approve
    r_view = client.post(f"/proposals/{pid}/approve", json={}, headers={"X-Demo-Role": "viewer", "X-Demo-Facility": "FAC-B"})
    assert r_view.status_code == 403

    # Pharmacist at FAC-C cannot approve FAC-B donor stock
    r_wrong = client.post(f"/proposals/{pid}/approve", json={}, headers={"X-Demo-Role": "pharmacist", "X-Demo-Facility": "FAC-C"})
    assert r_wrong.status_code == 403

    # Pharmacist at FAC-B approves with idempotency key
    r_app = client.post(
        f"/proposals/{pid}/approve",
        json={"idempotency_key": "idem-1"},
        headers={"X-Demo-Role": "pharmacist", "X-Demo-Facility": "FAC-B"},
    )
    assert r_app.status_code == 200
    assert r_app.json()["status"] == "Approved/Reserved"

    # Repeated approve with same idempotency key is safe
    r_app2 = client.post(
        f"/proposals/{pid}/approve",
        json={"idempotency_key": "idem-1"},
        headers={"X-Demo-Role": "pharmacist", "X-Demo-Facility": "FAC-B"},
    )
    assert r_app2.status_code == 200

    # Dispatch -> In Transit (deducts donor B-17 from 20 to 14)
    r_disp = client.post(
        f"/proposals/{pid}/dispatch",
        json={},
        headers={"X-Demo-Role": "pharmacist", "X-Demo-Facility": "FAC-B"},
    )
    assert r_disp.status_code == 200
    assert r_disp.json()["status"] == "In Transit"

    # Idempotent repeat dispatch does not double-deduct
    client.post(f"/proposals/{pid}/dispatch", json={}, headers={"X-Demo-Role": "pharmacist", "X-Demo-Facility": "FAC-B"})

    db = TestingSessionLocal()
    b17 = db.query(Batch).filter(Batch.batch_code == "B-17").first()
    assert b17.quantity_on_hand == 14
    assert b17.quantity_reserved == 0
    db.close()

    # Receive at FAC-A -> Received (adds 6 units to FAC-A)
    r_rec = client.post(
        f"/proposals/{pid}/receive",
        json={},
        headers={"X-Demo-Role": "pharmacist", "X-Demo-Facility": "FAC-A"},
    )
    assert r_rec.status_code == 200
    assert r_rec.json()["status"] == "Received"

    overview = client.get("/network/overview").json()
    med_x_row = next(r for r in overview["stock_matrix"] if r["sku_code"] == "MED-X")
    assert med_x_row["facilities"]["FAC-A"]["on_hand"] == 11  # 5 + 6


def test_concurrent_approvals_cannot_double_reserve_and_stale_rejected():
    """Week 3 Exit Test: Two simultaneous approvals cannot reserve the same stock; stale proposals fail."""
    db = TestingSessionLocal()
    run_simulation_and_generate_proposals(db, scenario="worked_ending_1")
    prop1 = db.query(TransferProposal).filter(TransferProposal.proposed_qty == 6).first()
    b17 = db.query(Batch).filter(Batch.batch_code == "B-17").first()
    # Set B-17 to only 6 units so only ONE 6-unit approval can succeed
    b17.quantity_on_hand = 6
    b17.quantity_reserved = 0
    # Clone a competing proposal for the exact same batch
    prop2 = TransferProposal(
        proposal_code="PROP-COMPETE-1",
        scenario_name="worked_ending_1",
        snapshot_id=prop1.snapshot_id,
        medicine_id=prop1.medicine_id,
        from_facility_id=prop1.from_facility_id,
        to_facility_id=prop1.to_facility_id,
        batch_id=prop1.batch_id,
        proposed_qty=6,
        pack_size=2,
        eta_day=1,
        status="Proposed",
        action_type="transfer",
        criticality="critical",
        first_shortage_day=4,
    )
    db.add(prop2)
    db.commit()
    p1_id, p2_id = prop1.id, prop2.id
    db.close()

    client = TestClient(app)

    def _approve(pid):
        return client.post(
            f"/proposals/{pid}/approve",
            json={},
            headers={"X-Demo-Role": "central_coordinator", "X-Demo-Facility": "NETWORK"},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(_approve, [p1_id, p2_id]))

    assert sorted(codes) == [200, 409]

    # Test stale snapshot rejection
    db = TestingSessionLocal()
    b17 = db.query(Batch).filter(Batch.batch_code == "B-17").first()
    b17.quantity_on_hand = 20
    b17.quantity_reserved = 0
    b17.snapshot_timestamp = datetime.utcnow() - timedelta(hours=30)
    prop2_fresh = db.query(TransferProposal).filter(TransferProposal.id == p2_id).first()
    prop2_fresh.status = "Proposed"
    db.commit()
    db.close()

    r_stale = client.post(
        f"/proposals/{p2_id}/approve",
        json={},
        headers={"X-Demo-Role": "central_coordinator", "X-Demo-Facility": "NETWORK"},
    )
    assert r_stale.status_code == 409
    assert "Stale" in r_stale.json()["detail"]


def test_policy_replay_and_csv_validation():
    """Week 4 Exit Test: Policy replay zero breaches + CSV validation rejects duplicates/bad SKUs."""
    client = TestClient(app)
    replay = client.get("/evaluation/replay").json()
    assert replay["is_simulated"] is True
    policies = {p["policy_name"]: p for p in replay["policies"]}
    assert policies["predictive_plus_redistribution"]["donor_reserve_breaches"] == 0
    assert policies["predictive_plus_redistribution"]["unmet_units"] <= policies["reactive_procurement"]["unmet_units"]

    db = TestingSessionLocal()
    bad_csv = (
        "batch_code,facility_code,medicine_identity,strength,dosage_form,normalized_unit,quantity_on_hand,expiry_date,status,storage_type\n"
        "DUP-1,FAC-A,Amoxicillin-Clavulanate,625mg,Tablet,tablet,10,2027-01-01,active,ambient\n"
        "DUP-1,FAC-A,Amoxicillin-Clavulanate,625mg,Tablet,tablet,10,2027-01-01,active,ambient\n"
    )
    res = import_csv_data(db, "batches", bad_csv)
    assert len(res["errors"]) == 1
    assert "duplicate" in res["errors"][0].lower()
    db.close()


def test_doctor_role_criticality_and_security_headers():
    """Verify doctor role permissions, criticality updates, and security headers."""
    client = TestClient(app)
    r_health = client.get("/health")
    assert r_health.headers.get("x-content-type-options") == "nosniff"
    assert r_health.headers.get("x-frame-options") == "DENY"

    # Doctor can update criticality
    r_crit = client.patch(
        "/medicines/2/criticality",
        json={"criticality": "critical", "reason": "Clinical lead escalation"},
        headers={"X-Demo-Role": "doctor", "X-Demo-Facility": "FAC-A"},
    )
    assert r_crit.status_code == 200
    assert r_crit.json()["criticality"] == "critical"

    # Doctor cannot approve transfer proposals
    client.post(
        "/simulation/runs",
        json={"scenario": "worked_ending_1", "horizon_days": 14},
        headers={"X-Demo-Role": "central_coordinator", "X-Demo-Facility": "NETWORK"},
    )
    alerts = client.get("/alerts?scenario=worked_ending_1").json()["alerts"]
    pid = alerts[0]["id"]
    r_doc_app = client.post(
        f"/proposals/{pid}/approve",
        json={},
        headers={"X-Demo-Role": "doctor", "X-Demo-Facility": "FAC-A"},
    )
    assert r_doc_app.status_code == 403


def test_cancel_releases_reservation_csv_http_and_backtest():
    """Verify cancel releases reserved stock, CSV HTTP validation, and backtest endpoint."""
    client = TestClient(app)
    client.post(
        "/simulation/runs",
        json={"scenario": "worked_ending_1", "horizon_days": 14},
        headers={"X-Demo-Role": "central_coordinator", "X-Demo-Facility": "NETWORK"},
    )
    alerts = client.get("/alerts?scenario=worked_ending_1").json()["alerts"]
    med_x_prop = next(a for a in alerts if a["medicine_sku"] == "MED-X" and a["to_facility_code"] == "FAC-A")
    pid = med_x_prop["id"]

    # Approve then cancel -> reservation must be released back to 0
    assert client.post(
        f"/proposals/{pid}/approve",
        json={},
        headers={"X-Demo-Role": "central_coordinator", "X-Demo-Facility": "NETWORK"},
    ).status_code == 200
    assert client.post(
        f"/proposals/{pid}/cancel",
        json={"note": "Test cancel"},
        headers={"X-Demo-Role": "central_coordinator", "X-Demo-Facility": "NETWORK"},
    ).status_code == 200

    db = TestingSessionLocal()
    b17 = db.query(Batch).filter(Batch.batch_code == "B-17").first()
    assert b17.quantity_reserved == 0
    db.close()

    # Invalid scenario rejected with 422
    r_bad_scen = client.post(
        "/simulation/runs",
        json={"scenario": "invalid_scenario"},
        headers={"X-Demo-Role": "central_coordinator", "X-Demo-Facility": "NETWORK"},
    )
    assert r_bad_scen.status_code == 422

    # CSV HTTP upload: valid & invalid UTF-8
    csv_bytes = b"batch_code,facility_code,medicine_identity,strength,dosage_form,normalized_unit,quantity_on_hand,expiry_date,status,storage_type\nB-NEW,FAC-B,Amoxicillin-Clavulanate,625mg,Tablet,tablet,12,2027-06-01,active,ambient\n"
    r_csv_ok = client.post(
        "/imports",
        data={"template_type": "batches"},
        files={"file": ("batches.csv", csv_bytes, "text/csv")},
        headers={"X-Demo-Role": "central_coordinator", "X-Demo-Facility": "NETWORK"},
    )
    assert r_csv_ok.status_code == 200
    assert r_csv_ok.json()["rows_inserted"] == 1

    r_csv_bad_utf8 = client.post(
        "/imports",
        data={"template_type": "batches"},
        files={"file": ("bad.csv", b"\xff\xfe\x00", "text/csv")},
        headers={"X-Demo-Role": "central_coordinator", "X-Demo-Facility": "NETWORK"},
    )
    assert r_csv_bad_utf8.status_code == 400

    # Backtest endpoint returns all 3 models
    r_bt = client.get("/evaluation/backtest?horizon_days=7")
    assert r_bt.status_code == 200
    model_names = {m["model_name"] for m in r_bt.json()["models"]}
    assert model_names == {"trailing_average_14d", "weekday_baseline", "pooled_gbm"}


