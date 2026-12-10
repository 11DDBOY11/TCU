import json
from datetime import datetime
from typing import Any, Dict, List, Optional
from ..models import AuditEvent, Batch, Facility, Medicine, PurchaseOrder, Route, TransferProposal


def to_utc_iso(dt: Optional[datetime]) -> Optional[str]:
    """Format a datetime as UTC ISO-8601 with explicit Z suffix."""
    if dt is None:
        return None
    return dt.isoformat() if dt.tzinfo else f"{dt.isoformat()}Z"


def serialize_proposal(prop: TransferProposal) -> Dict[str, Any]:
    """Serialize a TransferProposal ORM model into a JSON-safe dictionary."""
    return {
        "id": prop.id,
        "proposal_code": prop.proposal_code,
        "scenario_name": prop.scenario_name,
        "snapshot_id": prop.snapshot_id,
        "rule_version": prop.rule_version,
        "forecast_version": prop.forecast_version,
        "medicine_id": prop.medicine_id,
        "medicine_sku": prop.medicine.sku_code if prop.medicine else None,
        "medicine_name": prop.medicine.display_name if prop.medicine else None,
        "criticality": prop.criticality,
        "from_facility_code": prop.from_facility.code if prop.from_facility else None,
        "from_facility_name": prop.from_facility.name if prop.from_facility else None,
        "to_facility_code": prop.to_facility.code if prop.to_facility else None,
        "to_facility_name": prop.to_facility.name if prop.to_facility else None,
        "batch_code": prop.batch.batch_code if prop.batch else None,
        "batch_expiry_day": prop.batch.expiry_day if prop.batch else None,
        "proposed_qty": prop.proposed_qty,
        "pack_size": prop.pack_size,
        "eta_day": prop.eta_day,
        "status": prop.status,
        "action_type": prop.action_type,
        "first_shortage_day": prop.first_shortage_day,
        "uncovered_gap_units": prop.uncovered_gap_units,
        "donor_reserve_units": prop.donor_reserve_units,
        "donor_min_projected_units": prop.donor_min_projected_units,
        "expiry_saved_units": prop.expiry_saved_units,
        "procurement_qty": prop.procurement_qty,
        "confidence": prop.confidence,
        "reason_codes": json.loads(prop.reason_codes_json or "[]"),
        "explanation_text": prop.explanation_text,
        "rejected_alternatives": json.loads(prop.rejected_alternatives_json or "[]"),
        "what_would_change": prop.what_would_change,
        "timeline_before": json.loads(prop.timeline_before_json or "[]"),
        "timeline_after": json.loads(prop.timeline_after_json or "[]"),
        "approved_by": prop.approved_by,
        "rejection_reason": prop.rejection_reason,
        "created_at": to_utc_iso(prop.created_at),
        "updated_at": to_utc_iso(prop.updated_at),
        "is_simulated": True,
    }


def serialize_audit_event(event: AuditEvent) -> Dict[str, Any]:
    """Serialize an AuditEvent ORM model with UTC Z timestamp."""
    return {
        "id": event.id,
        "entity_type": event.entity_type,
        "entity_id": event.entity_id,
        "action": event.action,
        "actor_role": event.actor_role,
        "actor_facility": event.actor_facility,
        "reason": event.reason,
        "details": json.loads(event.details_json) if event.details_json else None,
        "created_at": to_utc_iso(event.created_at),
    }


def build_network_overview_payload(
    facilities: List[Facility],
    medicines: List[Medicine],
    batches: List[Batch],
    pos: List[PurchaseOrder],
    routes: List[Route],
) -> Dict[str, Any]:
    """Assemble network inventory matrix, routes, and batch-level expiry risks."""
    fac_by_id = {f.id: f for f in facilities}
    med_by_id = {m.id: m for m in medicines}

    stock_matrix = []
    for med in medicines:
        row: Dict[str, Any] = {
            "medicine_id": med.id,
            "sku_code": med.sku_code,
            "display_name": med.display_name,
            "criticality": med.criticality,
            "storage_type": med.storage_type,
            "pack_size": med.pack_size,
            "min_shelf_life_days": med.min_shelf_life_days,
            "facilities": {},
        }
        for fac in facilities:
            f_batches = [b for b in batches if b.facility_id == fac.id and b.medicine_id == med.id]
            on_hand = sum(b.quantity_on_hand for b in f_batches if b.status == "active")
            reserved = sum(b.quantity_reserved for b in f_batches if b.status == "active")
            expiring_soon = sum(
                b.quantity_on_hand - b.quantity_reserved
                for b in f_batches
                if b.status == "active" and b.expiry_day <= 14
            )
            f_pos = [p for p in pos if p.facility_id == fac.id and p.medicine_id == med.id]
            row["facilities"][fac.code] = {
                "on_hand": on_hand,
                "reserved": reserved,
                "available": max(0, on_hand - reserved),
                "expiring_within_14d": expiring_soon,
                "inbound_pos": [
                    {
                        "po_number": p.po_number,
                        "quantity": p.quantity,
                        "arrival_day": p.expected_arrival_day,
                    }
                    for p in f_pos
                ],
            }
        stock_matrix.append(row)

    expiring_batches = [
        {
            "batch_code": b.batch_code,
            "facility_code": fac_by_id[b.facility_id].code if b.facility_id in fac_by_id else None,
            "medicine_sku": med_by_id[b.medicine_id].sku_code if b.medicine_id in med_by_id else None,
            "medicine_name": med_by_id[b.medicine_id].display_name if b.medicine_id in med_by_id else None,
            "available_units": max(0, b.quantity_on_hand - b.quantity_reserved),
            "expiry_day": b.expiry_day,
        }
        for b in sorted(batches, key=lambda x: x.expiry_day)
        if b.status == "active" and b.expiry_day <= 21 and (b.quantity_on_hand - b.quantity_reserved) > 0
    ]

    latest_snap = max((f.last_snapshot_at for f in facilities), default=datetime.utcnow())
    return {
        "is_simulated": True,
        "snapshot_timestamp": to_utc_iso(latest_snap),
        "facilities": [
            {
                "id": f.id,
                "code": f.code,
                "name": f.name,
                "facility_type": f.facility_type,
                "reserve_units_default": f.reserve_units_default,
            }
            for f in facilities
        ],
        "routes": [
            {
                "from": r.from_facility.code,
                "to": r.to_facility.code,
                "transit_days": r.transit_days,
                "transfer_cost_per_pack": r.transfer_cost_per_pack,
                "is_active": r.is_active,
            }
            for r in routes
        ],
        "expiring_batches": expiring_batches,
        "stock_matrix": stock_matrix,
    }
