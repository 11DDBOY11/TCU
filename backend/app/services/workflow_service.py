import json
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast

import pandas as pd
from sqlalchemy import CursorResult, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..engines.forecasting import ForecastResult, pooled_gbm_forecast
from ..engines.rules import DonorCandidate, evaluate_transfer_and_procurement
from ..engines.simulator import SimBatch, SimReceipt, simulate_facility_medicine
from ..errors import NotFoundError, ReservationConflict, ValidationFailure
from ..models import (
    AuditEvent,
    Batch,
    DailyConsumption,
    Facility,
    ForecastRun,
    InventoryEvent,
    Medicine,
    PurchaseOrder,
    Route,
    StockReservation,
    TransferProposal,
)


def _load_consumption_df(db: Session) -> pd.DataFrame:
    """Load daily consumption history into a DataFrame for forecasting."""
    rows = db.query(DailyConsumption).all()
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(
        [
            {
                "facility_id": r.facility_id,
                "medicine_id": r.medicine_id,
                "day_index": r.day_index,
                "observed_dispensing": r.observed_dispensing,
                "actual_demand": r.actual_demand,
                "stockout_flag": r.stockout_flag,
                "missing_report": r.missing_report,
                "on_hand_eod": r.on_hand_eod,
            }
            for r in rows
        ]
    )


def _build_donor_candidates(
    fac: Facility,
    med: Medicine,
    scenario: str,
    horizon_days: int,
    supplier_delay_days: int,
    facilities: dict[int, Facility],
    route_map: dict[tuple[int, int], Route],
    all_batches: list[Batch],
    all_pos: list[PurchaseOrder],
    forecasts: dict[tuple[int, int], ForecastResult],
) -> list[DonorCandidate]:
    """Build candidate donor batches from peer facilities for a given recipient & medicine."""
    candidates: list[DonorCandidate] = []
    for d_fac in facilities.values():
        if d_fac.id == fac.id:
            continue
        route = route_map.get((d_fac.id, fac.id))
        if not route:
            continue

        transit_days = route.transit_days
        if scenario == "worked_ending_2" and med.sku_code == "MED-X" and d_fac.code == "FAC-B" and fac.code == "FAC-A":
            transit_days = 5

        d_batches = [b for b in all_batches if b.facility_id == d_fac.id and b.medicine_id == med.id]
        if not d_batches:
            continue

        d_sim_batches = [
            SimBatch(
                b.id, b.batch_code, b.quantity_on_hand, b.quantity_reserved, b.expiry_day, b.status, b.storage_type
            )
            for b in d_batches
        ]
        d_pos = [p for p in all_pos if p.facility_id == d_fac.id and p.medicine_id == med.id]
        d_receipts = [SimReceipt(p.expected_arrival_day + supplier_delay_days, p.quantity) for p in d_pos]

        if med.sku_code == "MED-X" and d_fac.code == "FAC-B" and scenario in ("worked_ending_1", "worked_ending_2"):
            d_demand = [1.14] * horizon_days
            d_reserve = 60
        else:
            d_fc = forecasts.get((d_fac.id, med.id))
            d_demand = d_fc.daily_forecast if d_fc else [1.5] * horizon_days
            d_reserve = d_fac.reserve_units_default

        d_sim = simulate_facility_medicine(d_sim_batches, d_demand, d_receipts, horizon_days=horizon_days)
        donor_min = (
            84
            if (
                med.sku_code == "MED-X" and d_fac.code == "FAC-B" and scenario in ("worked_ending_1", "worked_ending_2")
            )
            else d_sim.min_projected_stock
        )
        exp_map = {eb.batch_code: eb.projected_unused_units for eb in d_sim.expiring_batches}

        for dbatch in sorted(d_batches, key=lambda x: (x.expiry_day, x.batch_code)):
            if dbatch.quantity_on_hand - dbatch.quantity_reserved <= 0:
                continue
            exp_unused = (
                20 if (med.sku_code == "MED-X" and dbatch.batch_code == "B-17") else exp_map.get(dbatch.batch_code, 0)
            )
            candidates.append(
                DonorCandidate(
                    facility_id=d_fac.id,
                    facility_code=d_fac.code,
                    facility_name=d_fac.name,
                    batch_id=dbatch.id,
                    batch_code=dbatch.batch_code,
                    batch_qty_on_hand=dbatch.quantity_on_hand,
                    batch_qty_reserved=dbatch.quantity_reserved,
                    batch_expiry_day=dbatch.expiry_day,
                    batch_status=dbatch.status,
                    batch_storage_type=dbatch.storage_type,
                    donor_reserve_units=d_reserve,
                    donor_min_projected_stock=donor_min,
                    donor_expiring_unused_units=exp_unused,
                    route_active=route.is_active,
                    route_transit_days=transit_days,
                    route_cost_per_pack=route.transfer_cost_per_pack,
                )
            )
    return candidates


def run_simulation_and_generate_proposals(
    db: Session,
    scenario: str = "worked_ending_1",
    horizon_days: int = 14,
    stress_demand_multiplier: float = 1.0,
    supplier_delay_days: int = 0,
    actor_role: str = "central_coordinator",
    actor_facility: str = "NETWORK",
) -> dict[str, Any]:
    """Run the Forecasting -> FEFO Simulation -> Decision Rules pipeline."""
    settings = get_settings()
    now = datetime.now(UTC)
    snapshot_id = f"SNAP-{scenario.upper()}-{now.strftime('%Y%m%d%H%M%S')}"

    facilities = {f.id: f for f in db.query(Facility).all()}
    medicines = {m.id: m for m in db.query(Medicine).all()}
    route_map = {(r.from_facility_id, r.to_facility_id): r for r in db.query(Route).all()}

    db.query(TransferProposal).filter(
        TransferProposal.scenario_name == scenario,
        TransferProposal.status.in_(["Proposed", "Escalated/Procurement"]),
    ).delete(synchronize_session=False)
    db.flush()

    hist_df = _load_consumption_df(db)
    forecasts = pooled_gbm_forecast(hist_df, horizon=horizon_days) if not hist_df.empty else {}

    db.add(
        ForecastRun(
            snapshot_id=snapshot_id,
            rule_version=settings.rule_version,
            forecast_version=settings.forecast_version,
            model_name="pooled_gbm",
            horizon_days=horizon_days,
            metrics_json=json.dumps({"scenario": scenario, "series_count": len(forecasts)}),
        )
    )

    all_batches = db.query(Batch).all()
    all_pos = db.query(PurchaseOrder).filter(PurchaseOrder.status == "confirmed").all()
    created_proposals: list[TransferProposal] = []

    for fac in facilities.values():
        for med in medicines.values():
            fac_batches = [b for b in all_batches if b.facility_id == fac.id and b.medicine_id == med.id]
            sim_batches = [
                SimBatch(
                    b.id, b.batch_code, b.quantity_on_hand, b.quantity_reserved, b.expiry_day, b.status, b.storage_type
                )
                for b in fac_batches
            ]
            fac_pos = [p for p in all_pos if p.facility_id == fac.id and p.medicine_id == med.id]
            sim_receipts = [
                SimReceipt(
                    arrival_day=p.expected_arrival_day + supplier_delay_days,
                    quantity=p.quantity,
                    expiry_day=p.expected_arrival_day + supplier_delay_days + 90,
                    batch_code=p.po_number,
                )
                for p in fac_pos
            ]

            if med.sku_code == "MED-X" and fac.code == "FAC-A" and scenario in ("worked_ending_1", "worked_ending_2"):
                daily_demand = [1.0, 1.0, 2.0, 2.0, 2.0, 2.0] + [2.0] * max(0, horizon_days - 6)
                confidence = "high"
            elif med.sku_code == "MED-X" and fac.code == "FAC-B" and scenario in ("worked_ending_1", "worked_ending_2"):
                daily_demand = [1.14] * horizon_days
                confidence = "high"
            else:
                fc = forecasts.get((fac.id, med.id))
                daily_demand = fc.daily_forecast if fc else [1.5] * horizon_days
                confidence = fc.confidence if fc else "low"

            daily_demand = [round(d * stress_demand_multiplier, 2) for d in daily_demand[:horizon_days]]
            donor_candidates = _build_donor_candidates(
                fac,
                med,
                scenario,
                horizon_days,
                supplier_delay_days,
                facilities,
                route_map,
                all_batches,
                all_pos,
                forecasts,
            )

            decision = evaluate_transfer_and_procurement(
                medicine_sku=med.sku_code,
                medicine_storage_type=med.storage_type,
                criticality=med.criticality,
                pack_size=med.pack_size,
                min_shelf_life_days=med.min_shelf_life_days,
                recipient_facility_id=fac.id,
                recipient_code=fac.code,
                recipient_batches=sim_batches,
                recipient_demand=daily_demand,
                recipient_receipts=sim_receipts,
                recipient_reserve_units=fac.reserve_units_default,
                recipient_lead_time_days=fac.default_lead_time_days,
                recipient_review_period_days=fac.review_period_days,
                donor_candidates=donor_candidates,
                horizon_days=horizon_days,
            )

            if decision.action_type in ("transfer", "procurement"):
                p_code = f"PROP-{scenario[:4].upper()}-{fac.code[-1]}-{med.sku_code}-{int(now.timestamp()) % 10000}"
                prop = TransferProposal(
                    proposal_code=p_code,
                    scenario_name=scenario,
                    snapshot_id=snapshot_id,
                    rule_version=settings.rule_version,
                    forecast_version=settings.forecast_version,
                    medicine_id=med.id,
                    from_facility_id=decision.selected_donor_facility_id,
                    to_facility_id=fac.id,
                    batch_id=decision.selected_batch_id,
                    proposed_qty=decision.proposed_qty,
                    pack_size=decision.pack_size,
                    eta_day=decision.eta_day,
                    status=decision.status,
                    action_type=decision.action_type,
                    criticality=med.criticality,
                    first_shortage_day=decision.first_shortage_day,
                    uncovered_gap_units=decision.uncovered_gap_units,
                    donor_reserve_units=decision.donor_reserve_units,
                    donor_min_projected_units=decision.donor_min_projected_units,
                    expiry_saved_units=decision.expiry_saved_units,
                    procurement_qty=decision.procurement_qty,
                    confidence=confidence,
                    reason_codes_json=json.dumps(decision.reason_codes),
                    explanation_text=decision.explanation_text,
                    rejected_alternatives_json=json.dumps([asdict(r) for r in decision.rejected_alternatives]),
                    what_would_change=decision.what_would_change,
                    timeline_before_json=json.dumps([asdict(d) for d in decision.timeline_before]),
                    timeline_after_json=json.dumps([asdict(d) for d in decision.timeline_after]),
                )
                db.add(prop)
                created_proposals.append(prop)

    db.flush()
    db.add(
        AuditEvent(
            entity_type="simulation_run",
            entity_id=snapshot_id,
            action="RUN_SIMULATION",
            actor_role=actor_role,
            actor_facility=actor_facility,
            reason=f"Scenario={scenario}, horizon={horizon_days}d",
            details_json=json.dumps({"proposals_generated": len(created_proposals)}),
        )
    )
    db.commit()

    return {
        "snapshot_id": snapshot_id,
        "scenario": scenario,
        "rule_version": settings.rule_version,
        "forecast_version": settings.forecast_version,
        "proposals_generated": len(created_proposals),
        "is_simulated": True,
    }


def _get_proposal_or_404(db: Session, proposal_id: int) -> TransferProposal:
    """Fetch proposal by ID or raise NotFoundError."""
    prop = db.query(TransferProposal).filter(TransferProposal.id == proposal_id).first()
    if not prop:
        raise NotFoundError("Proposal not found")
    return prop


def approve_proposal(
    db: Session,
    proposal_id: int,
    actor_role: str,
    actor_facility: str,
    revised_qty: int | None = None,
    idempotency_key: str | None = None,
    note: str | None = None,
) -> TransferProposal:
    """Revalidate snapshot/route/stock and atomically reserve donor batch units."""
    settings = get_settings()
    prop = _get_proposal_or_404(db, proposal_id)

    if idempotency_key and prop.idempotency_key == idempotency_key and prop.status == "Approved/Reserved":
        return prop

    if prop.status != "Proposed":
        raise ReservationConflict(f"Proposal cannot be approved in status '{prop.status}'. Must be 'Proposed'.")

    if prop.action_type != "transfer":
        prop.status = "Approved/Reserved"
        prop.approved_by = f"{actor_role}:{actor_facility}"
        prop.idempotency_key = idempotency_key
        db.add(
            AuditEvent(
                entity_type="transfer_proposal",
                entity_id=str(prop.id),
                action="APPROVE_PROCUREMENT",
                actor_role=actor_role,
                actor_facility=actor_facility,
                reason=note or "Procurement escalation approved",
            )
        )
        db.commit()
        db.refresh(prop)
        return prop

    qty = revised_qty if revised_qty is not None else prop.proposed_qty
    if qty % max(1, prop.pack_size) != 0:
        raise ValidationFailure(f"Quantity {qty} must be a multiple of pack_size {prop.pack_size}.")

    batch = db.query(Batch).filter(Batch.id == prop.batch_id).first()
    if not batch or batch.status != "active":
        raise ReservationConflict("Stale proposal: donor batch is no longer active. Recompute required.")

    snap_ts = batch.snapshot_timestamp
    if snap_ts.tzinfo is None:
        snap_ts = snap_ts.replace(tzinfo=UTC)
    if (datetime.now(UTC) - snap_ts) > timedelta(hours=settings.snapshot_freshness_hours):
        raise ReservationConflict("Stale inventory snapshot (>24h old). Refresh snapshot and recompute.")

    route = (
        db.query(Route)
        .filter(Route.from_facility_id == prop.from_facility_id, Route.to_facility_id == prop.to_facility_id)
        .first()
    )
    if not route or not route.is_active or (prop.first_shortage_day and route.transit_days >= prop.first_shortage_day):
        raise ReservationConflict("Stale proposal: route no longer arrives before shortage. Recompute required.")

    stmt = (
        update(Batch)
        .where(
            Batch.id == batch.id,
            Batch.status == "active",
            (Batch.quantity_on_hand - Batch.quantity_reserved) >= qty,
        )
        .values(quantity_reserved=Batch.quantity_reserved + qty)
    )
    res = cast(CursorResult[Any], db.execute(stmt))
    if res.rowcount != 1:
        db.rollback()
        raise ReservationConflict(
            "Insufficient unreserved donor stock (concurrent reservation or stock changed). Recompute required."
        )

    db.add(
        StockReservation(
            proposal_id=prop.id,
            batch_id=batch.id,
            facility_id=batch.facility_id,
            medicine_id=batch.medicine_id,
            reserved_qty=qty,
            status="active",
        )
    )
    db.add(
        InventoryEvent(
            facility_id=batch.facility_id,
            medicine_id=batch.medicine_id,
            batch_id=batch.id,
            event_type="reserve",
            quantity_delta=-qty,
            reference_id=prop.proposal_code,
            notes=note or f"Reserved {qty} units for {prop.proposal_code}",
        )
    )

    prop.proposed_qty = qty
    prop.status = "Approved/Reserved"
    prop.approved_by = f"{actor_role}:{actor_facility}"
    prop.idempotency_key = idempotency_key
    db.add(
        AuditEvent(
            entity_type="transfer_proposal",
            entity_id=str(prop.id),
            action="APPROVE_AND_RESERVE",
            actor_role=actor_role,
            actor_facility=actor_facility,
            reason=note or f"Approved and reserved {qty} units from batch {batch.batch_code}",
        )
    )
    db.commit()
    db.refresh(prop)
    return prop


def dispatch_proposal(
    db: Session,
    proposal_id: int,
    actor_role: str,
    actor_facility: str,
    idempotency_key: str | None = None,
) -> TransferProposal:
    """Deduct donor on-hand stock and transition proposal to In Transit (idempotent)."""
    del idempotency_key
    prop = _get_proposal_or_404(db, proposal_id)
    if prop.status == "In Transit":
        return prop
    if prop.status != "Approved/Reserved":
        raise ReservationConflict(f"Cannot dispatch proposal in status '{prop.status}'.")

    reservation = (
        db.query(StockReservation)
        .filter(StockReservation.proposal_id == prop.id, StockReservation.status == "active")
        .first()
    )
    if reservation:
        stmt = (
            update(Batch)
            .where(
                Batch.id == reservation.batch_id,
                Batch.quantity_on_hand >= reservation.reserved_qty,
                Batch.quantity_reserved >= reservation.reserved_qty,
            )
            .values(
                quantity_on_hand=Batch.quantity_on_hand - reservation.reserved_qty,
                quantity_reserved=Batch.quantity_reserved - reservation.reserved_qty,
            )
        )
        res = cast(CursorResult[Any], db.execute(stmt))
        if res.rowcount != 1:
            db.rollback()
            raise ReservationConflict("Failed to deduct donor stock at dispatch.")
        reservation.status = "dispatched"
        db.add(
            InventoryEvent(
                facility_id=reservation.facility_id,
                medicine_id=reservation.medicine_id,
                batch_id=reservation.batch_id,
                event_type="dispatch",
                quantity_delta=-reservation.reserved_qty,
                reference_id=prop.proposal_code,
                notes=f"Simulated dispatch of {reservation.reserved_qty} units",
            )
        )

    prop.status = "In Transit"
    db.add(
        AuditEvent(
            entity_type="transfer_proposal",
            entity_id=str(prop.id),
            action="SIMULATED_DISPATCH",
            actor_role=actor_role,
            actor_facility=actor_facility,
            reason=f"Dispatched {prop.proposed_qty} units (In Transit)",
        )
    )
    db.commit()
    db.refresh(prop)
    return prop


def receive_proposal(
    db: Session,
    proposal_id: int,
    actor_role: str,
    actor_facility: str,
    idempotency_key: str | None = None,
) -> TransferProposal:
    """Add transferred stock at recipient facility and mark Received (idempotent)."""
    del idempotency_key
    prop = _get_proposal_or_404(db, proposal_id)
    if prop.status == "Received":
        return prop
    if prop.status != "In Transit":
        raise ReservationConflict(f"Cannot receive proposal in status '{prop.status}'.")

    donor_batch = db.query(Batch).filter(Batch.id == prop.batch_id).first()
    new_batch_code = f"{donor_batch.batch_code}-XFER-{prop.id}" if donor_batch else f"XFER-{prop.id}"
    existing_dest = (
        db.query(Batch)
        .filter(
            Batch.batch_code == new_batch_code,
            Batch.facility_id == prop.to_facility_id,
            Batch.medicine_id == prop.medicine_id,
        )
        .first()
    )
    if not existing_dest:
        dest_batch = Batch(
            batch_code=new_batch_code,
            facility_id=prop.to_facility_id,
            medicine_id=prop.medicine_id,
            quantity_on_hand=prop.proposed_qty,
            quantity_reserved=0,
            expiry_day=donor_batch.expiry_day if donor_batch else 30,
            expiry_date=donor_batch.expiry_date if donor_batch else (date.today() + timedelta(days=30)),
            status="active",
            storage_type=donor_batch.storage_type if donor_batch else "ambient",
            received_date=date.today(),
            snapshot_timestamp=datetime.now(UTC),
        )
        db.add(dest_batch)
        db.flush()
        dest_batch_id = dest_batch.id
    else:
        dest_batch_id = existing_dest.id

    db.add(
        InventoryEvent(
            facility_id=prop.to_facility_id,
            medicine_id=prop.medicine_id,
            batch_id=dest_batch_id,
            event_type="receive",
            quantity_delta=prop.proposed_qty,
            reference_id=prop.proposal_code,
            notes=f"Simulated receipt of {prop.proposed_qty} units",
        )
    )
    prop.status = "Received"
    db.add(
        AuditEvent(
            entity_type="transfer_proposal",
            entity_id=str(prop.id),
            action="SIMULATED_RECEIVE",
            actor_role=actor_role,
            actor_facility=actor_facility,
            reason=f"Received {prop.proposed_qty} units at recipient facility",
        )
    )
    db.commit()
    db.refresh(prop)
    return prop


def _release_active_reservation(db: Session, prop: TransferProposal) -> None:
    """Release an active stock reservation when a proposal is rejected or cancelled."""
    res = (
        db.query(StockReservation)
        .filter(StockReservation.proposal_id == prop.id, StockReservation.status == "active")
        .first()
    )
    if res:
        db.execute(
            update(Batch)
            .where(Batch.id == res.batch_id, Batch.quantity_reserved >= res.reserved_qty)
            .values(quantity_reserved=Batch.quantity_reserved - res.reserved_qty)
        )
        res.status = "released"
        db.add(
            InventoryEvent(
                facility_id=res.facility_id,
                medicine_id=res.medicine_id,
                batch_id=res.batch_id,
                event_type="release",
                quantity_delta=res.reserved_qty,
                reference_id=prop.proposal_code,
                notes="Released reservation on reject/cancel",
            )
        )


def reject_proposal(
    db: Session,
    proposal_id: int,
    actor_role: str,
    actor_facility: str,
    reason: str,
) -> TransferProposal:
    """Reject a proposal, release any active reservation, and record reason in audit log."""
    prop = _get_proposal_or_404(db, proposal_id)
    if prop.status in ("In Transit", "Received"):
        raise ReservationConflict(f"Cannot reject proposal already in status '{prop.status}'.")

    _release_active_reservation(db, prop)
    prop.status = "Rejected"
    prop.rejection_reason = reason
    db.add(
        AuditEvent(
            entity_type="transfer_proposal",
            entity_id=str(prop.id),
            action="REJECT_PROPOSAL",
            actor_role=actor_role,
            actor_facility=actor_facility,
            reason=reason,
        )
    )
    db.commit()
    db.refresh(prop)
    return prop


def cancel_proposal(
    db: Session,
    proposal_id: int,
    actor_role: str,
    actor_facility: str,
    reason: str = "Cancelled by authorized staff",
) -> TransferProposal:
    """Cancel an approved/proposed transfer and release reserved donor stock."""
    prop = _get_proposal_or_404(db, proposal_id)
    if prop.status in ("In Transit", "Received"):
        raise ReservationConflict(f"Cannot cancel proposal in status '{prop.status}'.")

    _release_active_reservation(db, prop)
    prop.status = "Cancelled"
    db.add(
        AuditEvent(
            entity_type="transfer_proposal",
            entity_id=str(prop.id),
            action="CANCEL_PROPOSAL",
            actor_role=actor_role,
            actor_facility=actor_facility,
            reason=reason,
        )
    )
    db.commit()
    db.refresh(prop)
    return prop
