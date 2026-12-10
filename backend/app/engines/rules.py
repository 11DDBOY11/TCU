import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from .simulator import DayProjection, SimBatch, SimReceipt, simulate_facility_medicine

RULE_VERSION = "rules-v1.0"


@dataclass
class DonorCandidate:
    facility_id: int
    facility_code: str
    facility_name: str
    batch_id: Optional[int]
    batch_code: str
    batch_qty_on_hand: int
    batch_qty_reserved: int
    batch_expiry_day: int
    batch_status: str
    batch_storage_type: str
    donor_reserve_units: int
    donor_min_projected_stock: int
    donor_expiring_unused_units: int
    route_active: bool
    route_transit_days: int
    route_cost_per_pack: float


@dataclass
class RejectedAlternative:
    facility_code: str
    facility_name: str
    batch_code: str
    reason_codes: List[str]
    reason_text: str


@dataclass
class DecisionOutput:
    action_type: str  # "transfer", "procurement", "none"
    status: str  # "Proposed" or "Escalated/Procurement"
    selected_donor_facility_id: Optional[int]
    selected_donor_code: Optional[str]
    selected_batch_id: Optional[int]
    selected_batch_code: Optional[str]
    proposed_qty: int
    pack_size: int
    eta_day: Optional[int]
    first_shortage_day: Optional[int]
    uncovered_gap_units: int
    donor_reserve_units: int
    donor_min_projected_units: int
    expiry_saved_units: int
    procurement_qty: int
    reason_codes: List[str]
    explanation_text: str
    rejected_alternatives: List[RejectedAlternative]
    what_would_change: str
    timeline_before: List[DayProjection]
    timeline_after: List[DayProjection]


def evaluate_transfer_and_procurement(
    medicine_sku: str,
    medicine_storage_type: str,
    criticality: str,
    pack_size: int,
    min_shelf_life_days: int,
    recipient_facility_id: int,
    recipient_code: str,
    recipient_batches: List[SimBatch],
    recipient_demand: List[float],
    recipient_receipts: List[SimReceipt],
    recipient_reserve_units: int,
    recipient_lead_time_days: int,
    recipient_review_period_days: int,
    donor_candidates: List[DonorCandidate],
    horizon_days: int = 14,
) -> DecisionOutput:
    """
    Separate Decision Rules Engine:
    1. Run baseline simulation for recipient to detect first_shortage_day and gap before next confirmed PO.
    2. Filter donor candidates against hard safety, quality, storage, reserve, route, and expiry rules.
    3. Rank feasible candidates deterministically.
    4. If no safe transfer exists, escalate to procurement without claiming a late order prevents the shortage.
    """
    next_po_days = [r.arrival_day for r in recipient_receipts if r.quantity > 0]
    next_po_day = min(next_po_days) if next_po_days else None

    sim_before = simulate_facility_medicine(
        batches=recipient_batches,
        daily_demand=recipient_demand,
        receipts=recipient_receipts,
        horizon_days=horizon_days,
        next_po_day=next_po_day,
    )

    if sim_before.first_shortage_day is None:
        return DecisionOutput(
            action_type="none",
            status="Proposed",
            selected_donor_facility_id=None,
            selected_donor_code=None,
            selected_batch_id=None,
            selected_batch_code=None,
            proposed_qty=0,
            pack_size=pack_size,
            eta_day=None,
            first_shortage_day=None,
            uncovered_gap_units=0,
            donor_reserve_units=0,
            donor_min_projected_units=0,
            expiry_saved_units=0,
            procurement_qty=0,
            reason_codes=["NO_SHORTAGE_PROJECTED"],
            explanation_text=f"{recipient_code} has sufficient projected coverage for {medicine_sku} over the {horizon_days}-day window.",
            rejected_alternatives=[],
            what_would_change="A demand spike or delayed inbound PO would trigger a shortage alert.",
            timeline_before=sim_before.timeline,
            timeline_after=sim_before.timeline,
        )

    shortage_day = sim_before.first_shortage_day
    gap_units = sim_before.gap_before_next_receipt if next_po_day is not None else sim_before.total_unmet_units
    # Pack-round the required transfer quantity up to full packs
    packs_needed = max(1, math.ceil(gap_units / max(1, pack_size)))
    desired_transfer_qty = packs_needed * max(1, pack_size)

    feasible: List[dict] = []
    rejected: List[RejectedAlternative] = []

    # Cold-chain / special-handling exclusion in MVP
    if medicine_storage_type != "ambient":
        rejected.append(
            RejectedAlternative(
                facility_code="ALL",
                facility_name="Network",
                batch_code="ALL",
                reason_codes=["SPECIAL_HANDLING_EXCLUDED"],
                reason_text=f"{medicine_sku} requires {medicine_storage_type} handling, which is excluded from automated MVP redistribution.",
            )
        )
    else:
        for cand in donor_candidates:
            reasons: List[str] = []
            reason_msgs: List[str] = []

            if cand.batch_status != "active":
                reasons.append(f"BATCH_STATUS_{cand.batch_status.upper()}")
                reason_msgs.append(f"Batch {cand.batch_code} status is '{cand.batch_status}'.")

            if cand.batch_storage_type != "ambient":
                reasons.append("STORAGE_INCOMPATIBLE")
                reason_msgs.append(f"Storage type '{cand.batch_storage_type}' is incompatible.")

            if not cand.route_active:
                reasons.append("ROUTE_INACTIVE")
                reason_msgs.append(f"Route from {cand.facility_code} to {recipient_code} is inactive.")

            eta_day = cand.route_transit_days
            if eta_day >= shortage_day:
                reasons.append("ARRIVES_AFTER_SHORTAGE")
                reason_msgs.append(
                    f"Route ETA day {eta_day} is not before {recipient_code}'s first shortage on day {shortage_day}."
                )

            remaining_shelf_at_eta = cand.batch_expiry_day - eta_day
            if remaining_shelf_at_eta < min_shelf_life_days:
                reasons.append("MIN_SHELF_LIFE_FAILED")
                reason_msgs.append(
                    f"Batch {cand.batch_code} has {remaining_shelf_at_eta} days remaining at ETA, below {recipient_code}'s {min_shelf_life_days}-day rule."
                )

            eligible_batch_qty = max(0, cand.batch_qty_on_hand - cand.batch_qty_reserved)
            spareable_above_reserve = max(0, cand.donor_min_projected_stock - cand.donor_reserve_units)
            max_safe_qty = min(eligible_batch_qty, spareable_above_reserve)
            max_safe_packs = max_safe_qty // max(1, pack_size)

            if max_safe_packs < 1:
                reasons.append("DONOR_RESERVE_BREACH")
                reason_msgs.append(
                    f"{cand.facility_code} cannot release a full {pack_size}-unit pack without breaching its {cand.donor_reserve_units}-unit reserve (projected min {cand.donor_min_projected_stock})."
                )

            # Check recipient can consume proposed quantity before expiry under conservative (80%) consumption
            transfer_qty = min(desired_transfer_qty, max_safe_packs * max(1, pack_size))
            if transfer_qty > 0:
                days_available_to_consume = max(0, cand.batch_expiry_day - eta_day)
                conservative_daily_use = (
                    sum(recipient_demand[:days_available_to_consume]) * 0.8
                    if days_available_to_consume > 0
                    else 0.0
                )
                if transfer_qty > conservative_daily_use and days_available_to_consume < 30:
                    # Only block if batch would expire before recipient can consume it
                    if sum(recipient_demand[eta_day - 1 : cand.batch_expiry_day - 1]) < transfer_qty:
                        reasons.append("RECIPIENT_CANNOT_CONSUME_BEFORE_EXPIRY")
                        reason_msgs.append(
                            f"{recipient_code} cannot consume {transfer_qty} units of {cand.batch_code} before expiry day {cand.batch_expiry_day}."
                        )

            if reasons:
                rejected.append(
                    RejectedAlternative(
                        facility_code=cand.facility_code,
                        facility_name=cand.facility_name,
                        batch_code=cand.batch_code,
                        reason_codes=reasons,
                        reason_text=" ".join(reason_msgs),
                    )
                )
            else:
                expiry_saved = min(transfer_qty, cand.donor_expiring_unused_units)
                feasible.append(
                    {
                        "cand": cand,
                        "transfer_qty": transfer_qty,
                        "eta_day": eta_day,
                        "expiry_saved": expiry_saved,
                        "covers_full_gap": transfer_qty >= gap_units,
                    }
                )

    if feasible:
        # Deterministic ranking:
        # 1. Covers full gap (True first)
        # 2. Higher expiry saved
        # 3. Faster ETA (fewer transit days)
        # 4. Lower transport cost
        # 5. Facility code tie-breaker
        feasible.sort(
            key=lambda x: (
                not x["covers_full_gap"],
                -x["expiry_saved"],
                x["eta_day"],
                x["cand"].route_cost_per_pack,
                x["cand"].facility_code,
            )
        )
        best = feasible[0]
        cand: DonorCandidate = best["cand"]
        qty = best["transfer_qty"]
        eta = best["eta_day"]
        expiry_saved = best["expiry_saved"]

        # Any other feasible options not chosen are recorded as lower-ranked alternatives
        for alt in feasible[1:]:
            ac: DonorCandidate = alt["cand"]
            rejected.append(
                RejectedAlternative(
                    facility_code=ac.facility_code,
                    facility_name=ac.facility_name,
                    batch_code=ac.batch_code,
                    reason_codes=["LOWER_RANKED_ALTERNATIVE"],
                    reason_text=f"Batch {ac.batch_code} at {ac.facility_code} was feasible but ranked below batch {cand.batch_code} at {cand.facility_code} (expiry saved: {alt['expiry_saved']}, ETA: day {alt['eta_day']}).",
                )
            )

        receipts_after = list(recipient_receipts) + [
            SimReceipt(
                arrival_day=eta,
                quantity=qty,
                expiry_day=cand.batch_expiry_day,
                batch_code=cand.batch_code,
            )
        ]
        sim_after = simulate_facility_medicine(
            batches=recipient_batches,
            daily_demand=recipient_demand,
            receipts=receipts_after,
            horizon_days=horizon_days,
            next_po_day=next_po_day,
        )

        reason_codes = [
            "SAFE_TRANSFER_APPROVED_RULES",
            "ETA_BEFORE_SHORTAGE",
            "DONOR_RESERVE_INTACT",
            "SHELF_LIFE_CLEARED",
        ]
        if expiry_saved > 0:
            reason_codes.append("EXPIRY_WASTE_REDUCED")
        if next_po_day is not None and sim_after.total_unmet_units == 0:
            reason_codes.append("NO_ADDITIONAL_PO_NEEDED")

        po_note = (
            f"No additional order needed because the confirmed day-{next_po_day} receipt restores coverage."
            if next_po_day is not None and sim_after.total_unmet_units == 0
            else f"Monitor replenishment after day {horizon_days}."
        )
        exp_note = (
            f" {expiry_saved} of {cand.donor_expiring_unused_units} at-risk units in batch {cand.batch_code} are put to use before expiry."
            if expiry_saved > 0
            else ""
        )
        explanation = (
            f"{cand.facility_code} was selected because it can deliver {qty} units of batch {cand.batch_code} by day {eta} "
            f"(before {recipient_code}'s day-{shortage_day} shortage), while keeping {cand.facility_code}'s projected minimum stock "
            f"at {cand.donor_min_projected_stock - qty} units (above its {cand.donor_reserve_units}-unit reserve).{exp_note} "
            f"Projected unmet demand at {recipient_code} falls from {sim_before.total_unmet_units} to {sim_after.total_unmet_units} units. {po_note}"
        )
        what_would_change = (
            f"If route {cand.facility_code}->{recipient_code} is delayed to day {shortage_day} or later, "
            f"or if {cand.facility_code}'s spareable stock drops below {qty} units, recompute rather than approving."
        )

        return DecisionOutput(
            action_type="transfer",
            status="Proposed",
            selected_donor_facility_id=cand.facility_id,
            selected_donor_code=cand.facility_code,
            selected_batch_id=cand.batch_id,
            selected_batch_code=cand.batch_code,
            proposed_qty=qty,
            pack_size=pack_size,
            eta_day=eta,
            first_shortage_day=shortage_day,
            uncovered_gap_units=gap_units,
            donor_reserve_units=cand.donor_reserve_units,
            donor_min_projected_units=cand.donor_min_projected_stock,
            expiry_saved_units=expiry_saved,
            procurement_qty=0,
            reason_codes=reason_codes,
            explanation_text=explanation,
            rejected_alternatives=rejected,
            what_would_change=what_would_change,
            timeline_before=sim_before.timeline,
            timeline_after=sim_after.timeline,
        )

    # No safe transfer exists -> Escalate to Procurement
    cover_window = min(horizon_days, recipient_lead_time_days + recipient_review_period_days)
    demand_in_window = sum(recipient_demand[:cover_window])
    current_usable = sum(b.usable_qty for b in recipient_batches)
    inbound_in_window = sum(r.quantity for r in recipient_receipts if r.arrival_day <= cover_window)
    raw_order_needed = max(0.0, demand_in_window + recipient_reserve_units - current_usable - inbound_in_window)
    po_packs = max(1, math.ceil(raw_order_needed / max(1, pack_size))) if raw_order_needed > 0 else max(1, packs_needed)
    procurement_qty = po_packs * max(1, pack_size)

    reason_codes = ["NO_SAFE_TRANSFER_EXISTS", "ESCALATED_TO_PROCUREMENT"]
    if any("ARRIVES_AFTER_SHORTAGE" in r.reason_codes for r in rejected):
        reason_codes.append("ROUTE_DELAYED_PAST_SHORTAGE")
    if any("DONOR_RESERVE_BREACH" in r.reason_codes for r in rejected):
        reason_codes.append("INSUFFICIENT_DONOR_RESERVE")

    explanation = (
        f"No safe cross-facility transfer exists for {recipient_code} before its day-{shortage_day} shortage "
        f"({gap_units}-unit uncovered gap). All candidate transfers were rejected by safety, reserve, expiry, or ETA rules. "
        f"Escalated to procurement for authorized review: proposed pack-rounded order of {procurement_qty} units "
        f"(note: standard replenishment lead time {recipient_lead_time_days}d will not prevent the immediate day-{shortage_day} gap)."
    )
    what_would_change = (
        f"If an expedited route arrives before day {shortage_day} or a donor batch clears reserve and shelf-life checks, "
        f"a safe transfer proposal can replace this escalation."
    )

    return DecisionOutput(
        action_type="procurement",
        status="Escalated/Procurement",
        selected_donor_facility_id=None,
        selected_donor_code=None,
        selected_batch_id=None,
        selected_batch_code=None,
        proposed_qty=0,
        pack_size=pack_size,
        eta_day=None,
        first_shortage_day=shortage_day,
        uncovered_gap_units=gap_units,
        donor_reserve_units=0,
        donor_min_projected_units=0,
        expiry_saved_units=0,
        procurement_qty=procurement_qty,
        reason_codes=reason_codes,
        explanation_text=explanation,
        rejected_alternatives=rejected,
        what_would_change=what_would_change,
        timeline_before=sim_before.timeline,
        timeline_after=sim_before.timeline,
    )
