import csv
import io
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Batch, Facility, Medicine, Route

REQUIRED_COLUMNS: dict[str, list[str]] = {
    "medicines": [
        "sku_code",
        "medicine_identity",
        "strength",
        "dosage_form",
        "normalized_unit",
        "display_name",
        "criticality",
        "storage_type",
        "pack_size",
    ],
    "facilities": ["code", "name", "facility_type", "reserve_units_default"],
    "batches": [
        "batch_code",
        "facility_code",
        "medicine_identity",
        "strength",
        "dosage_form",
        "normalized_unit",
        "quantity_on_hand",
        "expiry_date",
        "status",
        "storage_type",
    ],
    "daily_consumption": [
        "facility_code",
        "medicine_identity",
        "strength",
        "dosage_form",
        "normalized_unit",
        "record_date",
        "observed_dispensing",
        "stockout_flag",
    ],
    "purchase_orders": [
        "po_number",
        "facility_code",
        "medicine_identity",
        "strength",
        "dosage_form",
        "normalized_unit",
        "quantity",
        "expected_arrival_day",
        "status",
    ],
    "routes": ["from_facility_code", "to_facility_code", "transit_days", "transfer_cost_per_pack", "is_active"],
}


def sanitize_csv_cell(val: str | None) -> str:
    """Neutralize spreadsheet formula injection characters (=, +, -, @, tab, CR)."""
    s = (val or "").strip()
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def _find_medicine_by_canonical_sku(
    db: Session, identity: str, strength: str, dosage_form: str, unit: str
) -> Medicine | None:
    """Match SKU strictly by canonical identity, strength, form, and normalized unit."""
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


def _process_batch_row(
    db: Session,
    row: dict[str, str],
    idx: int,
    seen_keys: set[tuple[str, ...]],
    now: datetime,
    today: date,
    freshness_hours: int,
) -> tuple[int, int, str | None, str | None, bool]:
    """Validate and upsert one batch CSV row."""
    b_code = sanitize_csv_cell(row.get("batch_code"))
    f_code = sanitize_csv_cell(row.get("facility_code"))
    if not b_code or not f_code:
        return 0, 0, f"Row {idx}: batch_code and facility_code are required.", None, True

    dup_key = (
        b_code,
        f_code,
        row["medicine_identity"].strip(),
        row["strength"].strip(),
        row["dosage_form"].strip(),
        row["normalized_unit"].strip().lower(),
    )
    if dup_key in seen_keys:
        return 0, 0, f"Row {idx}: duplicate batch row for {b_code} at {f_code}.", None, True
    seen_keys.add(dup_key)

    try:
        qty = int(row["quantity_on_hand"])
        if qty < 0:
            raise ValueError("negative quantity")
    except ValueError:
        return 0, 0, f"Row {idx}: invalid quantity_on_hand '{row.get('quantity_on_hand')}'.", None, True

    try:
        exp_date = date.fromisoformat(row["expiry_date"].strip())
    except ValueError:
        return 0, 0, f"Row {idx}: invalid ISO expiry_date '{row.get('expiry_date')}'.", None, True

    warning: str | None = None
    is_fresh = True
    snap_ts_str = (row.get("snapshot_timestamp") or "").strip()
    if snap_ts_str:
        try:
            snap_ts = datetime.fromisoformat(snap_ts_str)
            if snap_ts.tzinfo is None:
                snap_ts = snap_ts.replace(tzinfo=UTC)
            if (now - snap_ts) > timedelta(hours=freshness_hours):
                is_fresh = False
                warning = f"Row {idx}: snapshot_timestamp {snap_ts_str} is stale (>{freshness_hours}h old)."
        except ValueError:
            return 0, 0, f"Row {idx}: invalid snapshot_timestamp '{snap_ts_str}'.", None, True

    fac = db.query(Facility).filter(Facility.code == f_code).first()
    if not fac:
        return 0, 0, f"Row {idx}: unknown facility_code '{f_code}'.", None, True

    med = _find_medicine_by_canonical_sku(
        db, row["medicine_identity"], row["strength"], row["dosage_form"], row["normalized_unit"]
    )
    if not med:
        return (
            0,
            0,
            f"Row {idx}: no canonical SKU match for ({row['medicine_identity']}, {row['strength']}).",
            None,
            True,
        )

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
        existing.status = sanitize_csv_cell(row["status"]).lower()
        existing.storage_type = sanitize_csv_cell(row["storage_type"]).lower()
        existing.snapshot_timestamp = now
        return 0, 1, None, warning, is_fresh

    db.add(
        Batch(
            batch_code=b_code,
            facility_id=fac.id,
            medicine_id=med.id,
            quantity_on_hand=qty,
            quantity_reserved=0,
            expiry_day=exp_day,
            expiry_date=exp_date,
            status=sanitize_csv_cell(row["status"]).lower(),
            storage_type=sanitize_csv_cell(row["storage_type"]).lower(),
            received_date=today,
            snapshot_timestamp=now,
        )
    )
    return 1, 0, None, warning, is_fresh


def _process_medicine_row(
    db: Session, row: dict[str, str], idx: int, seen_keys: set[tuple[str, ...]]
) -> tuple[int, int, str | None]:
    """Validate and upsert one medicine catalog CSV row."""
    sku = sanitize_csv_cell(row["sku_code"])
    if (sku,) in seen_keys:
        return 0, 0, f"Row {idx}: duplicate sku_code '{sku}'."
    seen_keys.add((sku,))

    try:
        pack = int(row["pack_size"])
        if pack < 1:
            raise ValueError
    except ValueError:
        return 0, 0, f"Row {idx}: pack_size must be >= 1."

    existing = _find_medicine_by_canonical_sku(
        db, row["medicine_identity"], row["strength"], row["dosage_form"], row["normalized_unit"]
    )
    if existing:
        existing.display_name = sanitize_csv_cell(row["display_name"])
        existing.criticality = sanitize_csv_cell(row["criticality"]).lower()
        existing.pack_size = pack
        return 0, 1, None

    db.add(
        Medicine(
            sku_code=sku,
            medicine_identity=sanitize_csv_cell(row["medicine_identity"]),
            strength=sanitize_csv_cell(row["strength"]),
            dosage_form=sanitize_csv_cell(row["dosage_form"]),
            normalized_unit=sanitize_csv_cell(row["normalized_unit"]).lower(),
            display_name=sanitize_csv_cell(row["display_name"]),
            criticality=sanitize_csv_cell(row["criticality"]).lower(),
            storage_type=sanitize_csv_cell(row["storage_type"]).lower(),
            pack_size=pack,
        )
    )
    return 1, 0, None


def _process_route_row(
    db: Session, row: dict[str, str], idx: int, seen_keys: set[tuple[str, ...]]
) -> tuple[int, int, str | None]:
    """Validate and upsert one route CSV row."""
    f_from = sanitize_csv_cell(row["from_facility_code"])
    f_to = sanitize_csv_cell(row["to_facility_code"])
    if (f_from, f_to) in seen_keys:
        return 0, 0, f"Row {idx}: duplicate route {f_from}->{f_to}."
    seen_keys.add((f_from, f_to))

    fac_from = db.query(Facility).filter(Facility.code == f_from).first()
    fac_to = db.query(Facility).filter(Facility.code == f_to).first()
    if not fac_from or not fac_to:
        return 0, 0, f"Row {idx}: invalid facility codes {f_from} -> {f_to}."

    route = db.query(Route).filter(Route.from_facility_id == fac_from.id, Route.to_facility_id == fac_to.id).first()
    is_active = row["is_active"].strip().lower() in ("true", "1", "yes")
    if route:
        route.transit_days = int(row["transit_days"])
        route.transfer_cost_per_pack = float(row["transfer_cost_per_pack"])
        route.is_active = is_active
        return 0, 1, None

    db.add(
        Route(
            from_facility_id=fac_from.id,
            to_facility_id=fac_to.id,
            transit_days=int(row["transit_days"]),
            transfer_cost_per_pack=float(row["transfer_cost_per_pack"]),
            is_active=is_active,
        )
    )
    return 1, 0, None


def import_csv_data(db: Session, template_type: str, raw_csv: str) -> dict[str, Any]:
    """Validate and import a CSV template with UTF-8 BOM stripping and row-count caps."""
    settings = get_settings()
    if template_type not in REQUIRED_COLUMNS:
        return {
            "template_type": template_type,
            "rows_processed": 0,
            "rows_inserted": 0,
            "rows_updated": 0,
            "warnings": [],
            "errors": [f"Unsupported template_type '{template_type}'."],
            "snapshot_fresh": False,
        }

    cleaned_csv = raw_csv.lstrip("\ufeff").strip()
    reader = csv.DictReader(io.StringIO(cleaned_csv))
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
    if len(rows) > settings.max_csv_rows:
        return {
            "template_type": template_type,
            "rows_processed": len(rows),
            "rows_inserted": 0,
            "rows_updated": 0,
            "warnings": [],
            "errors": [f"CSV exceeds maximum allowed row count ({settings.max_csv_rows})."],
            "snapshot_fresh": False,
        }

    errors: list[str] = []
    warnings: list[str] = []
    inserted = 0
    updated = 0
    seen_keys: set[tuple[str, ...]] = set()
    now = datetime.now(UTC)
    today = date.today()
    snapshot_fresh = True

    for idx, row in enumerate(rows, start=2):
        if template_type == "batches":
            ins, upd, err, warn, fresh = _process_batch_row(
                db, row, idx, seen_keys, now, today, settings.snapshot_freshness_hours
            )
            inserted += ins
            updated += upd
            if err:
                errors.append(err)
            if warn:
                warnings.append(warn)
            if not fresh:
                snapshot_fresh = False
        elif template_type == "medicines":
            ins, upd, err = _process_medicine_row(db, row, idx, seen_keys)
            inserted += ins
            updated += upd
            if err:
                errors.append(err)
        elif template_type == "routes":
            ins, upd, err = _process_route_row(db, row, idx, seen_keys)
            inserted += ins
            updated += upd
            if err:
                errors.append(err)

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
