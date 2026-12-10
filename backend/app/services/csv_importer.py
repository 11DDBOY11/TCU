import csv
import io
from datetime import date, datetime, timedelta
from typing import Dict, List, Tuple
from sqlalchemy.orm import Session
from ..models import Batch, DailyConsumption, Facility, Medicine, PurchaseOrder, Route


REQUIRED_COLUMNS: Dict[str, List[str]] = {
    "medicines": ["sku_code", "medicine_identity", "strength", "dosage_form", "normalized_unit", "display_name", "criticality", "storage_type", "pack_size"],
    "facilities": ["code", "name", "facility_type", "reserve_units_default"],
    "batches": ["batch_code", "facility_code", "medicine_identity", "strength", "dosage_form", "normalized_unit", "quantity_on_hand", "expiry_date", "status", "storage_type"],
    "daily_consumption": ["facility_code", "medicine_identity", "strength", "dosage_form", "normalized_unit", "record_date", "observed_dispensing", "stockout_flag"],
    "purchase_orders": ["po_number", "facility_code", "medicine_identity", "strength", "dosage_form", "normalized_unit", "quantity", "expected_arrival_day", "status"],
    "routes": ["from_facility_code", "to_facility_code", "transit_days", "transfer_cost_per_pack", "is_active"],
}


def _clean_cell(val: str | None) -> str:
    s = (val or "").strip()
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        s = "'" + s
    return s


def _find_medicine_by_canonical_sku(
    db: Session, identity: str, strength: str, dosage_form: str, unit: str
) -> Medicine | None:
    return (
        db.query(Medicine)
        .filter(
            Medicine.medicine_identity == identity.strip(),
            Medicine.strength == strength.strip(),
            Medicine.dosage_form == dosage_form.strip(),
            Medicine.normalized_unit == unit.strip().lower(),
        )
        .first()
    )


def import_csv_data(db: Session, template_type: str, raw_csv: str) -> dict:
    if template_type not in REQUIRED_COLUMNS:
        return {
            "template_type": template_type,
            "rows_processed": 0,
            "rows_inserted": 0,
            "rows_updated": 0,
            "warnings": [],
            "errors": [f"Unsupported template_type '{template_type}'. Must be one of {list(REQUIRED_COLUMNS.keys())}."],
            "snapshot_fresh": False,
        }

    reader = csv.DictReader(io.StringIO(raw_csv.strip()))
    if not reader.fieldnames:
        return {
            "template_type": template_type,
            "rows_processed": 0,
            "rows_inserted": 0,
            "rows_updated": 0,
            "warnings": [],
            "errors": ["Empty CSV or missing header row."],
            "snapshot_fresh": False,
        }

    missing_cols = [c for c in REQUIRED_COLUMNS[template_type] if c not in reader.fieldnames]
    if missing_cols:
        return {
            "template_type": template_type,
            "rows_processed": 0,
            "rows_inserted": 0,
            "rows_updated": 0,
            "warnings": [],
            "errors": [f"Missing required columns: {missing_cols}"],
            "snapshot_fresh": False,
        }

    rows = list(reader)
    errors: List[str] = []
    warnings: List[str] = []
    inserted = 0
    updated = 0
    seen_keys = set()
    now = datetime.utcnow()
    today = date.today()
    snapshot_fresh = True

    for idx, row in enumerate(rows, start=2):
        if template_type == "batches":
            b_code = (row.get("batch_code") or "").strip()
            f_code = (row.get("facility_code") or "").strip()
            if not b_code or not f_code:
                errors.append(f"Row {idx}: batch_code and facility_code are required.")
                continue

            dup_key = (b_code, f_code, row["medicine_identity"].strip(), row["strength"].strip(), row["dosage_form"].strip(), row["normalized_unit"].strip().lower())
            if dup_key in seen_keys:
                errors.append(f"Row {idx}: duplicate batch row for {b_code} at {f_code}.")
                continue
            seen_keys.add(dup_key)

            try:
                qty = int(row["quantity_on_hand"])
                if qty < 0:
                    raise ValueError("negative quantity")
            except ValueError:
                errors.append(f"Row {idx}: invalid quantity_on_hand '{row.get('quantity_on_hand')}'.")
                continue

            try:
                exp_date = date.fromisoformat(row["expiry_date"].strip())
            except ValueError:
                errors.append(f"Row {idx}: invalid ISO expiry_date '{row.get('expiry_date')}'.")
                continue

            snap_ts_str = (row.get("snapshot_timestamp") or "").strip()
            if snap_ts_str:
                try:
                    snap_ts = datetime.fromisoformat(snap_ts_str)
                    if (now - snap_ts) > timedelta(hours=24):
                        snapshot_fresh = False
                        warnings.append(f"Row {idx}: snapshot_timestamp {snap_ts_str} is stale (>24h old).")
                except ValueError:
                    errors.append(f"Row {idx}: invalid snapshot_timestamp '{snap_ts_str}'.")
                    continue

            fac = db.query(Facility).filter(Facility.code == f_code).first()
            if not fac:
                errors.append(f"Row {idx}: unknown facility_code '{f_code}'.")
                continue

            med = _find_medicine_by_canonical_sku(
                db, row["medicine_identity"], row["strength"], row["dosage_form"], row["normalized_unit"]
            )
            if not med:
                errors.append(
                    f"Row {idx}: no canonical SKU match for ({row['medicine_identity']}, {row['strength']}, {row['dosage_form']}, {row['normalized_unit']})."
                )
                continue

            exp_day = (exp_date - today).days
            existing = (
                db.query(Batch)
                .filter(Batch.batch_code == b_code, Batch.facility_id == fac.id, Batch.medicine_id == med.id)
                .first()
            )
            if existing:
                existing.quantity_on_hand = qty
                existing.expiry_date = exp_date
                existing.expiry_day = exp_day
                existing.status = row["status"].strip().lower()
                existing.storage_type = row["storage_type"].strip().lower()
                existing.snapshot_timestamp = now
                updated += 1
            else:
                db.add(
                    Batch(
                        batch_code=b_code,
                        facility_id=fac.id,
                        medicine_id=med.id,
                        quantity_on_hand=qty,
                        quantity_reserved=0,
                        expiry_day=exp_day,
                        expiry_date=exp_date,
                        status=row["status"].strip().lower(),
                        storage_type=row["storage_type"].strip().lower(),
                        received_date=today,
                        snapshot_timestamp=now,
                    )
                )
                inserted += 1

        elif template_type == "medicines":
            sku = row["sku_code"].strip()
            if sku in seen_keys:
                errors.append(f"Row {idx}: duplicate sku_code '{sku}'.")
                continue
            seen_keys.add(sku)
            try:
                pack = int(row["pack_size"])
                if pack < 1:
                    raise ValueError()
            except ValueError:
                errors.append(f"Row {idx}: pack_size must be >= 1.")
                continue

            existing = _find_medicine_by_canonical_sku(
                db, row["medicine_identity"], row["strength"], row["dosage_form"], row["normalized_unit"]
            )
            if existing:
                existing.display_name = row["display_name"].strip()
                existing.criticality = row["criticality"].strip().lower()
                existing.pack_size = pack
                updated += 1
            else:
                db.add(
                    Medicine(
                        sku_code=sku,
                        medicine_identity=row["medicine_identity"].strip(),
                        strength=row["strength"].strip(),
                        dosage_form=row["dosage_form"].strip(),
                        normalized_unit=row["normalized_unit"].strip().lower(),
                        display_name=row["display_name"].strip(),
                        criticality=row["criticality"].strip().lower(),
                        storage_type=row["storage_type"].strip().lower(),
                        pack_size=pack,
                    )
                )
                inserted += 1

        elif template_type == "routes":
            f_from = row["from_facility_code"].strip()
            f_to = row["to_facility_code"].strip()
            if (f_from, f_to) in seen_keys:
                errors.append(f"Row {idx}: duplicate route {f_from}->{f_to}.")
                continue
            seen_keys.add((f_from, f_to))
            fac_from = db.query(Facility).filter(Facility.code == f_from).first()
            fac_to = db.query(Facility).filter(Facility.code == f_to).first()
            if not fac_from or not fac_to:
                errors.append(f"Row {idx}: invalid facility codes {f_from} -> {f_to}.")
                continue
            route = db.query(Route).filter(Route.from_facility_id == fac_from.id, Route.to_facility_id == fac_to.id).first()
            if route:
                route.transit_days = int(row["transit_days"])
                route.transfer_cost_per_pack = float(row["transfer_cost_per_pack"])
                route.is_active = row["is_active"].strip().lower() in ("true", "1", "yes")
                updated += 1
            else:
                db.add(
                    Route(
                        from_facility_id=fac_from.id,
                        to_facility_id=fac_to.id,
                        transit_days=int(row["transit_days"]),
                        transfer_cost_per_pack=float(row["transfer_cost_per_pack"]),
                        is_active=row["is_active"].strip().lower() in ("true", "1", "yes"),
                    )
                )
                inserted += 1

    if errors:
        db.rollback()
    else:
        db.commit()

    return {
        "template_type": template_type,
        "rows_processed": len(rows),
        "rows_inserted": 0 if errors else inserted,
        "rows_updated": 0 if errors else updated,
        "warnings": warnings,
        "errors": errors,
        "snapshot_fresh": snapshot_fresh,
    }
