import json
from datetime import UTC, date, datetime, timedelta

import numpy as np
from sqlalchemy.orm import Session

from .models import (
    AuditEvent,
    Batch,
    DailyConsumption,
    Facility,
    InventoryEvent,
    Medicine,
    PurchaseOrder,
    Route,
    StockReservation,
    TransferProposal,
)

MEDICINES_CATALOG = [
    (
        "MED-X",
        "Amoxicillin-Clavulanate",
        "625mg",
        "Tablet",
        "tablet",
        "Medicine X (Amox-Clav 625mg)",
        "critical",
        "ambient",
        2,
        10,
        12.5,
    ),
    (
        "MED-Y",
        "Metformin",
        "500mg",
        "Tablet",
        "tablet",
        "Medicine Y (Metformin 500mg)",
        "essential",
        "ambient",
        10,
        14,
        3.0,
    ),
    (
        "MED-Z",
        "Ceftriaxone",
        "1g",
        "Injection Vial",
        "vial",
        "Medicine Z (Ceftriaxone 1g)",
        "critical",
        "ambient",
        5,
        14,
        45.0,
    ),
    ("MED-04", "Paracetamol", "500mg", "Tablet", "tablet", "Paracetamol 500mg", "essential", "ambient", 10, 14, 1.5),
    (
        "MED-05",
        "Oral Rehydration Salts",
        "20.5g",
        "Sachet",
        "sachet",
        "ORS WHO Formula Sachet",
        "critical",
        "ambient",
        10,
        14,
        4.0,
    ),
    ("MED-06", "Azithromycin", "500mg", "Tablet", "tablet", "Azithromycin 500mg", "essential", "ambient", 3, 14, 18.0),
    ("MED-07", "Atenolol", "50mg", "Tablet", "tablet", "Atenolol 50mg", "essential", "ambient", 10, 14, 2.5),
    ("MED-08", "Omeprazole", "20mg", "Capsule", "capsule", "Omeprazole 20mg", "standard", "ambient", 10, 14, 3.2),
    (
        "MED-09",
        "Salbutamol",
        "100mcg",
        "Inhaler",
        "inhaler",
        "Salbutamol 100mcg Inhaler",
        "critical",
        "ambient",
        2,
        21,
        95.0,
    ),
    (
        "MED-10",
        "Ciprofloxacin",
        "500mg",
        "Tablet",
        "tablet",
        "Ciprofloxacin 500mg",
        "essential",
        "ambient",
        10,
        14,
        8.0,
    ),
    ("MED-11", "Zinc Sulfate", "20mg", "Tablet", "tablet", "Zinc Sulfate 20mg", "essential", "ambient", 10, 14, 2.0),
    (
        "MED-12",
        "Insulin Glargine",
        "100IU/mL",
        "Pen",
        "pen",
        "Insulin Glargine 100IU/mL (Cold Chain)",
        "critical",
        "cold_chain",
        1,
        30,
        320.0,
    ),
]


def _seed_consumption_history(db: Session, fac_list: list[Facility], meds: list[Medicine], today: date) -> None:
    """Generate 180 days of deterministic synthetic daily dispensing and stockout records."""
    rng = np.random.default_rng(42)
    start_date = today - timedelta(days=180)
    consumption_rows: list[DailyConsumption] = []

    for fac in fac_list:
        for med in meds:
            if med.sku_code == "MED-X" and fac.code == "FAC-A":
                base_rate = 1.8
            elif med.sku_code == "MED-X" and fac.code == "FAC-B":
                base_rate = 1.2
            else:
                base_rate = float(rng.integers(2, 8))

            on_hand = int(base_rate * 25)
            for day_idx in range(1, 181):
                rec_date = start_date + timedelta(days=day_idx)
                weekday_factor = 1.15 if (day_idx % 7) in (0, 1, 2) else 0.85
                actual = float(max(0, rng.poisson(base_rate * weekday_factor)))
                if day_idx % 14 == 0:
                    on_hand += int(base_rate * 15)

                missing = bool(rng.random() < 0.03)
                if on_hand <= 0:
                    stockout = True
                    dispensed: float | None = 0.0 if not missing else None
                else:
                    dispensed_val = min(float(on_hand), actual)
                    on_hand -= int(dispensed_val)
                    stockout = dispensed_val < actual
                    dispensed = None if missing else dispensed_val

                consumption_rows.append(
                    DailyConsumption(
                        facility_id=fac.id,
                        medicine_id=med.id,
                        day_index=day_idx,
                        record_date=rec_date,
                        observed_dispensing=dispensed,
                        actual_demand=actual,
                        stockout_flag=stockout,
                        missing_report=missing,
                        on_hand_eod=on_hand,
                    )
                )
    db.bulk_save_objects(consumption_rows)
    db.flush()


def seed_database(db: Session, reset: bool = False) -> str:
    """Seed 3 facilities, 12 medicine SKUs, 180 days of synthetic data, and initial batches."""
    if not reset and db.query(Facility).count() > 0:
        return "already_seeded"

    if reset:
        for tbl in [
            AuditEvent,
            StockReservation,
            TransferProposal,
            InventoryEvent,
            DailyConsumption,
            PurchaseOrder,
            Batch,
            Route,
            Medicine,
            Facility,
        ]:
            db.query(tbl).delete()
        db.commit()

    now = datetime.now(UTC)
    today = date.today()
    snapshot_id = f"SNAP-{now.strftime('%Y%m%d-%H%M%S')}"

    fac_a = Facility(
        code="FAC-A",
        name="Facility A (District General)",
        facility_type="District Hospital",
        reserve_units_default=15,
        reserve_days=7,
        default_lead_time_days=7,
        review_period_days=7,
        last_snapshot_at=now,
    )
    fac_b = Facility(
        code="FAC-B",
        name="Facility B (Regional Referral)",
        facility_type="Referral Hospital",
        reserve_units_default=60,
        reserve_days=7,
        default_lead_time_days=7,
        review_period_days=7,
        last_snapshot_at=now,
    )
    fac_c = Facility(
        code="FAC-C",
        name="Facility C (Community Health)",
        facility_type="Community Health Center",
        reserve_units_default=19,
        reserve_days=7,
        default_lead_time_days=7,
        review_period_days=7,
        last_snapshot_at=now,
    )
    db.add_all([fac_a, fac_b, fac_c])
    db.flush()

    meds = [
        Medicine(
            sku_code=row[0],
            medicine_identity=row[1],
            strength=row[2],
            dosage_form=row[3],
            normalized_unit=row[4],
            display_name=row[5],
            criticality=row[6],
            storage_type=row[7],
            pack_size=row[8],
            min_shelf_life_days=row[9],
            unit_cost=row[10],
        )
        for row in MEDICINES_CATALOG
    ]
    db.add_all(meds)
    db.flush()

    routes = [
        Route(
            from_facility_id=fac_b.id,
            to_facility_id=fac_a.id,
            transit_days=1,
            transfer_cost_per_pack=12.0,
            is_active=True,
            reliability_score=0.96,
        ),
        Route(
            from_facility_id=fac_c.id,
            to_facility_id=fac_a.id,
            transit_days=1,
            transfer_cost_per_pack=14.0,
            is_active=True,
            reliability_score=0.92,
        ),
        Route(
            from_facility_id=fac_a.id,
            to_facility_id=fac_b.id,
            transit_days=1,
            transfer_cost_per_pack=12.0,
            is_active=True,
            reliability_score=0.96,
        ),
        Route(
            from_facility_id=fac_c.id,
            to_facility_id=fac_b.id,
            transit_days=2,
            transfer_cost_per_pack=16.0,
            is_active=True,
            reliability_score=0.90,
        ),
        Route(
            from_facility_id=fac_a.id,
            to_facility_id=fac_c.id,
            transit_days=1,
            transfer_cost_per_pack=14.0,
            is_active=True,
            reliability_score=0.92,
        ),
        Route(
            from_facility_id=fac_b.id,
            to_facility_id=fac_c.id,
            transit_days=2,
            transfer_cost_per_pack=16.0,
            is_active=True,
            reliability_score=0.90,
        ),
    ]
    db.add_all(routes)
    db.flush()

    fac_list = [fac_a, fac_b, fac_c]
    _seed_consumption_history(db, fac_list, meds, today)

    med_x, med_y, med_z = meds[0], meds[1], meds[2]
    batches = [
        Batch(
            batch_code="A-01",
            facility_id=fac_a.id,
            medicine_id=med_x.id,
            quantity_on_hand=5,
            quantity_reserved=0,
            expiry_day=60,
            expiry_date=today + timedelta(days=60),
            status="active",
            storage_type="ambient",
            received_date=today - timedelta(days=10),
            snapshot_timestamp=now,
        ),
        Batch(
            batch_code="B-15",
            facility_id=fac_b.id,
            medicine_id=med_x.id,
            quantity_on_hand=14,
            quantity_reserved=0,
            expiry_day=10,
            expiry_date=today + timedelta(days=10),
            status="active",
            storage_type="ambient",
            received_date=today - timedelta(days=80),
            snapshot_timestamp=now,
        ),
        Batch(
            batch_code="B-17",
            facility_id=fac_b.id,
            medicine_id=med_x.id,
            quantity_on_hand=20,
            quantity_reserved=0,
            expiry_day=12,
            expiry_date=today + timedelta(days=12),
            status="active",
            storage_type="ambient",
            received_date=today - timedelta(days=75),
            snapshot_timestamp=now,
        ),
        Batch(
            batch_code="B-22",
            facility_id=fac_b.id,
            medicine_id=med_x.id,
            quantity_on_hand=66,
            quantity_reserved=0,
            expiry_day=90,
            expiry_date=today + timedelta(days=90),
            status="active",
            storage_type="ambient",
            received_date=today - timedelta(days=5),
            snapshot_timestamp=now,
        ),
        Batch(
            batch_code="C-09",
            facility_id=fac_c.id,
            medicine_id=med_x.id,
            quantity_on_hand=20,
            quantity_reserved=0,
            expiry_day=45,
            expiry_date=today + timedelta(days=45),
            status="active",
            storage_type="ambient",
            received_date=today - timedelta(days=20),
            snapshot_timestamp=now,
        ),
        Batch(
            batch_code="YA-01",
            facility_id=fac_a.id,
            medicine_id=med_y.id,
            quantity_on_hand=80,
            quantity_reserved=0,
            expiry_day=25,
            expiry_date=today + timedelta(days=25),
            status="active",
            storage_type="ambient",
            received_date=today - timedelta(days=30),
            snapshot_timestamp=now,
        ),
        Batch(
            batch_code="YB-01",
            facility_id=fac_b.id,
            medicine_id=med_y.id,
            quantity_on_hand=10,
            quantity_reserved=0,
            expiry_day=50,
            expiry_date=today + timedelta(days=50),
            status="active",
            storage_type="ambient",
            received_date=today - timedelta(days=15),
            snapshot_timestamp=now,
        ),
        Batch(
            batch_code="YC-01",
            facility_id=fac_c.id,
            medicine_id=med_y.id,
            quantity_on_hand=15,
            quantity_reserved=0,
            expiry_day=40,
            expiry_date=today + timedelta(days=40),
            status="active",
            storage_type="ambient",
            received_date=today - timedelta(days=15),
            snapshot_timestamp=now,
        ),
        Batch(
            batch_code="ZA-01",
            facility_id=fac_a.id,
            medicine_id=med_z.id,
            quantity_on_hand=20,
            quantity_reserved=0,
            expiry_day=55,
            expiry_date=today + timedelta(days=55),
            status="active",
            storage_type="ambient",
            received_date=today - timedelta(days=20),
            snapshot_timestamp=now,
        ),
        Batch(
            batch_code="ZB-01",
            facility_id=fac_b.id,
            medicine_id=med_z.id,
            quantity_on_hand=15,
            quantity_reserved=0,
            expiry_day=45,
            expiry_date=today + timedelta(days=45),
            status="active",
            storage_type="ambient",
            received_date=today - timedelta(days=10),
            snapshot_timestamp=now,
        ),
        Batch(
            batch_code="ZC-01",
            facility_id=fac_c.id,
            medicine_id=med_z.id,
            quantity_on_hand=120,
            quantity_reserved=0,
            expiry_day=18,
            expiry_date=today + timedelta(days=18),
            status="active",
            storage_type="ambient",
            received_date=today - timedelta(days=60),
            snapshot_timestamp=now,
        ),
    ]

    for med in meds[3:]:
        for fac in fac_list:
            qty = 45 if fac.code != "FAC-B" else 75
            batches.append(
                Batch(
                    batch_code=f"{med.sku_code}-{fac.code[-1]}1",
                    facility_id=fac.id,
                    medicine_id=med.id,
                    quantity_on_hand=qty,
                    quantity_reserved=0,
                    expiry_day=75,
                    expiry_date=today + timedelta(days=75),
                    status="active",
                    storage_type=med.storage_type,
                    received_date=today - timedelta(days=15),
                    snapshot_timestamp=now,
                )
            )

    db.add_all(batches)
    db.flush()

    db.add(
        PurchaseOrder(
            po_number="PO-2026-X101",
            facility_id=fac_a.id,
            medicine_id=med_x.id,
            quantity=40,
            order_day=-2,
            expected_arrival_day=7,
            status="confirmed",
            is_emergency=False,
            unit_cost=med_x.unit_cost,
        )
    )
    db.add(
        AuditEvent(
            entity_type="system",
            entity_id=snapshot_id,
            action="SEED_SYNTHETIC_NETWORK",
            actor_role="central_coordinator",
            actor_facility="NETWORK",
            reason="Initial 180-day synthetic dataset & worked Medicine X scenario seeded",
            details_json=json.dumps({"facilities": 3, "medicines": len(meds), "days": 180}),
        )
    )
    db.commit()
    return snapshot_id
