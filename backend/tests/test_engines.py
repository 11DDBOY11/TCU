import os

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

os.environ["DATABASE_URL"] = "sqlite:///./test_tcu.db"

from app.db import Base  # noqa: E402
from app.engines.forecasting import (  # noqa: E402
    pooled_gbm_forecast,
    rolling_origin_backtest,
    trailing_average_forecast,
    weekday_baseline_forecast,
)
from app.engines.rules import DonorCandidate, evaluate_transfer_and_procurement  # noqa: E402
from app.engines.simulator import SimBatch, simulate_facility_medicine  # noqa: E402
from app.seed import seed_database  # noqa: E402
from app.services.csv_importer import import_csv_data  # noqa: E402


def test_forecasting_censored_stockout_and_missing_reports():
    """Zero dispensing during stockout is treated as censored, not true zero demand."""
    df = pd.DataFrame(
        {
            "facility_id": [1] * 10,
            "medicine_id": [1] * 10,
            "day_index": list(range(1, 11)),
            "observed_dispensing": [4.0, 4.0, 4.0, 4.0, 0.0, 0.0, None, 4.0, 4.0, 4.0],
            "actual_demand": [4.0] * 10,
            "stockout_flag": [False, False, False, False, True, True, False, False, False, False],
            "missing_report": [False, False, False, False, False, False, True, False, False, False],
            "on_hand_eod": [10, 8, 6, 4, 0, 0, 10, 8, 6, 4],
        }
    )
    ta = trailing_average_forecast(df, horizon=5, window=10)
    assert len(ta) == 5
    assert all(val == 4.0 for val in ta)

    wb = weekday_baseline_forecast(df, horizon=7, last_day_index=10)
    assert len(wb) == 7
    assert all(val == 4.0 for val in wb)

    pooled = pooled_gbm_forecast(df, horizon=5)
    assert (1, 1) in pooled
    assert len(pooled[(1, 1)].daily_forecast) == 5


def test_rolling_origin_backtest_returns_all_models():
    rows = []
    for d in range(1, 45):
        rows.append(
            {
                "facility_id": 1,
                "medicine_id": 1,
                "day_index": d,
                "observed_dispensing": 3.0 if d % 7 != 0 else 5.0,
                "actual_demand": 3.0 if d % 7 != 0 else 5.0,
                "stockout_flag": False,
                "missing_report": False,
                "on_hand_eod": 20,
            }
        )
    df = pd.DataFrame(rows)
    metrics = rolling_origin_backtest(df, horizon_days=7, cutoffs=[25, 32])
    assert {m.model_name for m in metrics} == {"trailing_average_14d", "weekday_baseline", "pooled_gbm"}


def test_simulator_fefo_expiry_before_dispensing():
    """Batches expiring on day d expire before day d dispensing in FEFO order."""
    batches = [
        SimBatch(batch_id=1, batch_code="EXP-EARLY", quantity=10, reserved=0, expiry_day=2),
        SimBatch(batch_id=2, batch_code="EXP-LATE", quantity=10, reserved=0, expiry_day=30),
    ]
    sim = simulate_facility_medicine(batches, daily_demand=[2.0, 2.0, 2.0], receipts=[], horizon_days=3)
    # Day 1: 2 consumed from EXP-EARLY (8 left). Day 2: EXP-EARLY expires (8 expired!), 2 consumed from EXP-LATE (8 left).
    assert sim.total_expired_units == 8
    assert sim.timeline[1].expired == 8
    assert sim.timeline[2].ending_stock == 6


def test_rules_cold_chain_and_quarantined_exclusions():
    """Cold-chain items and quarantined/min-shelf-life batches must be excluded."""
    rec_batches = [SimBatch(batch_id=1, batch_code="A-CC", quantity=2, reserved=0, expiry_day=30)]
    out_cc = evaluate_transfer_and_procurement(
        medicine_sku="MED-12",
        medicine_storage_type="cold_chain",
        criticality="critical",
        pack_size=1,
        min_shelf_life_days=30,
        recipient_facility_id=1,
        recipient_code="FAC-A",
        recipient_batches=rec_batches,
        recipient_demand=[2.0] * 7,
        recipient_receipts=[],
        recipient_reserve_units=10,
        recipient_lead_time_days=7,
        recipient_review_period_days=7,
        donor_candidates=[],
        horizon_days=7,
    )
    assert out_cc.action_type == "procurement"
    assert any("SPECIAL_HANDLING_EXCLUDED" in r.reason_codes for r in out_cc.rejected_alternatives)

    quarantined = DonorCandidate(
        facility_id=2,
        facility_code="FAC-B",
        facility_name="Facility B",
        batch_id=2,
        batch_code="Q-01",
        batch_qty_on_hand=50,
        batch_qty_reserved=0,
        batch_expiry_day=60,
        batch_status="quarantined",
        batch_storage_type="ambient",
        donor_reserve_units=10,
        donor_min_projected_stock=50,
        donor_expiring_unused_units=0,
        route_active=True,
        route_transit_days=1,
        route_cost_per_pack=10.0,
    )
    out_q = evaluate_transfer_and_procurement(
        medicine_sku="MED-X",
        medicine_storage_type="ambient",
        criticality="critical",
        pack_size=2,
        min_shelf_life_days=10,
        recipient_facility_id=1,
        recipient_code="FAC-A",
        recipient_batches=rec_batches,
        recipient_demand=[2.0] * 7,
        recipient_receipts=[],
        recipient_reserve_units=10,
        recipient_lead_time_days=7,
        recipient_review_period_days=7,
        donor_candidates=[quarantined],
        horizon_days=7,
    )
    assert out_q.action_type == "procurement"
    assert any("BATCH_STATUS_QUARANTINED" in r.reason_codes for r in out_q.rejected_alternatives)


def test_csv_importer_medicines_and_routes():
    engine = create_engine("sqlite:///./test_tcu.db", connect_args={"check_same_thread": False})
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine)
    db = session_factory()
    seed_database(db, reset=True)

    med_csv = (
        "sku_code,medicine_identity,strength,dosage_form,normalized_unit,display_name,criticality,storage_type,pack_size\n"
        "MED-99,Amoxicillin,250mg,Capsule,capsule,Amoxicillin 250mg,essential,ambient,10\n"
    )
    res_med = import_csv_data(db, "medicines", med_csv)
    assert res_med["rows_inserted"] == 1
    assert res_med["errors"] == []

    route_csv = (
        "from_facility_code,to_facility_code,transit_days,transfer_cost_per_pack,is_active\nFAC-B,FAC-A,2,18.5,true\n"
    )
    res_route = import_csv_data(db, "routes", route_csv)
    assert res_route["rows_updated"] == 1
    assert res_route["errors"] == []
    db.close()
