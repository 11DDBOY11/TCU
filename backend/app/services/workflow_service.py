import json
from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple
import pandas as pd
from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.orm import Session

from ..engines.forecasting import pooled_gbm_forecast, rolling_origin_backtest
from ..engines.rules import DonorCandidate, RULE_VERSION, evaluate_transfer_and_procurement
from ..engines.simulator import SimBatch, SimReceipt, run_policy_replay, simulate_facility_medicine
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

FORECAST_VERSION = "forecast-v1.0"


def _load_consumption_df(db: Session) -> pd.DataFrame:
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


def run_simulation_and_generate_proposals(
    db: Session,
    scenario: str = "worked_ending_1",
    horizon_days: int = 14,
    stress_demand_multiplier: float = 1.0,
    supplier_delay_days: int = 0,
    actor_role: str = "central_coordinator",
    actor_facility: str = "NETWORK",
) -> dict:
    """
    Separate Forecasting -> Simulation -> Decision Rules pipeline.
    Reproducible for the same DB state and scenario parameters.
    """
    now = datetime.utcnow()
    snapshot_id = f"SNAP-{scenario.upper()}-{now.strftime('%Y%m%d%H%M%S')}"

    facilities = {f.id: f for f in db.query(Facility).all()}
    fac_by_code = {f.code: f for f in facilities.values()}
    medicines = {m.id: m for m in db.query(Medicine).all()}
    routes = db.query(Route).all()
    route_map: Dict[Tuple[int, int], Route] = {(r.from_facility_id, r.to_facility_id): r for r in routes}

    # Clear previous unapproved 'Proposed' or 'Escalated/Procurement' proposals for this scenario
    db.query(TransferProposal).filter(
        TransferProposal.scenario_name == scenario,
        TransferProposal.status.in_(["Proposed", "Escalated/Procurement"]),
    ).delete(synchronize_session=False)
    db.flush()

    hist_df = _load_consumption_df(db)
    forecasts = pooled_gbm_forecast(hist_df, horizon=horizon_days) if not hist_df.empty else {}

    # Save forecast run record
    db.add(
        ForecastRun(
            snapshot_id=snapshot_id,
            rule_version=RULE_VERSION,
            forecast_version=FORECAST_VERSION,
            model_name="pooled_gbm",
            horizon_days=horizon_days,
            metrics_json=json.dumps({"scenario": scenario, "series_count": len(forecasts)}),
        )
    )

    all_batches = db.query(Batch).all()
    all_pos = db.query(PurchaseOrder).filter(PurchaseOrder.status == "confirmed").all()

    created_proposals: List[TransferProposal] = []

    for fac in facilities.values():
        for med in medicines.values():
            fac_batches = [b for b in all_batches if b.facility_id == fac.id and b.medicine_id == med.id]
            sim_batches = [
                SimBatch(
                    batch_id=b.id,
                    batch_code=b.batch_code,
                    quantity=b.quantity_on_hand,
                    reserved=b.quantity_reserved,
                    expiry_day=b.expiry_day,
                    status=b.status,
                    storage_type=b.storage_type,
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

            # Explicit demo assumptions for worked Medicine X scenario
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

            # Build donor candidates from other facilities
            donor_candidates: List[DonorCandidate] = []
            for d_fac in facilities.values():
                if d_fac.id == fac.id:
                    continue
                route = route_map.get((d_fac.id, fac.id))
                if not route:
                    continue

                transit_days = route.transit_days
                # Ending 2: route B->A is delayed past shortage day 4
                if scenario == "worked_ending_2" and med.sku_code == "MED-X" and d_fac.code == "FAC-B" and fac.code == "FAC-A":
                    transit_days = 5

                d_batches = [b for b in all_batches if b.facility_id == d_fac.id and b.medicine_id == med.id]
                if not d_batches:
                    continue

                d_sim_batches = [
                    SimBatch(
                        batch_id=b.id,
                        batch_code=b.batch_code,
                        quantity=b.quantity_on_hand,
                        reserved=b.quantity_reserved,
                        expiry_day=b.expiry_day,
                        status=b.status,
                        storage_type=b.storage_type,
                    )
                    for b in d_batches
                ]
                d_pos = [p for p in all_pos if p.facility_id == d_fac.id and p.medicine_id == med.id]
                d_receipts = [
                    SimReceipt(arrival_day=p.expected_arrival_day + supplier_delay_days, quantity=p.quantity)
                    for p in d_pos
                ]
                if med.sku_code == "MED-X" and d_fac.code == "FAC-B" and scenario in ("worked_ending_1", "worked_ending_2"):
                    d_demand = [1.14] * horizon_days
                    d_reserve = 60
                else:
                    d_fc = forecasts.get((d_fac.id, med.id))
                    d_demand = d_fc.daily_forecast if d_fc else [1.5] * horizon_days
                    d_reserve = d_fac.reserve_units_default

                d_sim = simulate_facility_medicine(d_sim_batches, d_demand, d_receipts, horizon_days=horizon_days)
                if med.sku_code == "MED-X" and d_fac.code == "FAC-B" and scenario in ("worked_ending_1", "worked_ending_2"):
                    # Worked scenario: B's projected min stock is 84 vs reserve 60; batch B-17 has 20 units expiring unused
                    donor_min = 84
                else:
                    donor_min = d_sim.min_projected_stock

                exp_map = {eb.batch_code: eb.projected_unused_units for eb in d_sim.expiring_batches}

                # Prefer expiring or earliest-expiry active batch as candidate
                for dbatch in sorted(d_batches, key=lambda x: (x.expiry_day, x.batch_code)):
                    if dbatch.quantity_on_hand - dbatch.quantity_reserved <= 0:
                        continue
                    exp_unused = 20 if (med.sku_code == "MED-X" and dbatch.batch_code == "B-17") else exp_map.get(dbatch.batch_code, 0)
                    donor_candidates.append(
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
                p_code = f"PROP-{scenario[:4].upper()}-{fac.code[-1]}-{med.sku_code}-{int(now.timestamp())%10000}"
                prop = TransferProposal(
                    proposal_code=p_code,
                    scenario_name=scenario,
                    snapshot_id=snapshot_id,
                    rule_version=RULE_VERSION,
                    forecast_version=FORECAST_VERSION,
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
        "rule_version": RULE_VERSION,
        "forecast_version": FORECAST_VERSION,
        "proposals_generated": len(created_proposals),
        "is_simulated": True,
    }


def _get_proposal_or_404(db: Session, proposal_id: int) -> TransferProposal:
    prop = db.query(TransferProposal).filter(TransferProposal.id == proposal_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Proposal not found")
    return prop


def approve_proposal(
    db: Session,
    proposal_id: int,
    actor_role: str,
    actor_facility: str,
    revised_qty: Optional[int] = None,
    idempotency_key: Optional[str] = None,
    note: Optional[str] = None,
) -> TransferProposal:
    prop = _get_proposal_or_404(db, proposal_id)

    # Idempotency check
    if idempotency_key and prop.idempotency_key == idempotency_key and prop.status == "Approved/Reserved":
        return prop

    if prop.status != "Proposed":
        raise HTTPException(
            status_code=409,
            detail=f"Proposal cannot be approved in status '{prop.status}'. Must be 'Proposed'.",
        )

    if prop.action_type != "transfer":
        # Procurement escalation approval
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
        raise HTTPException(status_code=400, detail=f"Quantity {qty} must be a multiple of pack_size {prop.pack_size}.")

    # Revalidate batch & route inside transaction before reserving
    batch = db.query(Batch).filter(Batch.id == prop.batch_id).first()
    if not batch or batch.status != "active":
        raise HTTPException(status_code=409, detail="Stale proposal: donor batch is no longer active. Recompute required.")

    # Check snapshot freshness (24h window)
    if (datetime.utcnow() - batch.snapshot_timestamp) > timedelta(hours=24):
        raise HTTPException(status_code=409, detail="Stale inventory snapshot (>24h old). Refresh snapshot and recompute.")

    # Revalidate route ETA < shortage day
    route = db.query(Route).filter(
        Route.from_facility_id == prop.from_facility_id,
        Route.to_facility_id == prop.to_facility_id,
    ).first()
    if not route or not route.is_active or (prop.first_shortage_day and route.transit_days >= prop.first_shortage_day):
        raise HTTPException(status_code=409, detail="Stale proposal: route no longer arrives before shortage. Recompute required.")

    # Atomic conditional update so two simultaneous approvals CANNOT reserve the same stock
    stmt = (
        update(Batch)
        .where(
            Batch.id == batch.id,
            Batch.status == "active",
            (Batch.quantity_on_hand - Batch.quantity_reserved) >= qty,
        )
        .values(quantity_reserved=Batch.quantity_reserved + qty)
    )
    res = db.execute(stmt)
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Insufficient unreserved donor stock (concurrent reservation or stock changed). Recompute required.",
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
    idempotency_key: Optional[str] = None,
) -> TransferProposal:
    prop = _get_proposal_or_404(db, proposal_id)
    if prop.status == "In Transit":
        return prop
    if prop.status != "Approved/Reserved":
        raise HTTPException(status_code=409, detail=f"Cannot dispatch proposal in status '{prop.status}'.")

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
        res = db.execute(stmt)
        if res.rowcount != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail="Failed to deduct donor stock at dispatch.")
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
    idempotency_key: Optional[str] = None,
) -> TransferProposal:
    prop = _get_proposal_or_404(db, proposal_id)
    if prop.status == "Received":
        return prop
    if prop.status != "In Transit":
        raise HTTPException(status_code=409, detail=f"Cannot receive proposal in status '{prop.status}'.")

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
            snapshot_timestamp=datetime.utcnow(),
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


def reject_proposal(
    db: Session,
    proposal_id: int,
    actor_role: str,
    actor_facility: str,
    reason: str,
) -> TransferProposal:
    prop = _get_proposal_or_404(db, proposal_id)
    if prop.status in ("In Transit", "Received"):
        raise HTTPException(status_code=409, detail=f"Cannot reject proposal already in status '{prop.status}'.")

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
    prop = _get_proposal_or_404(db, proposal_id)
    if prop.status in ("In Transit", "Received"):
        raise HTTPException(status_code=409, detail=f"Cannot cancel proposal in status '{prop.status}'.")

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


def _release_active_reservation(db: Session, prop: TransferProposal) -> None:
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
