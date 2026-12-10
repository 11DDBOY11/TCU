import math
from dataclasses import dataclass
from enum import StrEnum

from ..config import get_settings
from .simulator import DayProjection, SimBatch, SimReceipt, simulate_facility_medicine

RULE_VERSION = get_settings().rule_version


class ReasonCode(StrEnum):
    """Structured, deterministic reason codes explaining every rule decision."""

    NO_SHORTAGE_PROJECTED = "NO_SHORTAGE_PROJECTED"
    SPECIAL_HANDLING_EXCLUDED = "SPECIAL_HANDLING_EXCLUDED"
    STORAGE_INCOMPATIBLE = "STORAGE_INCOMPATIBLE"
    ROUTE_INACTIVE = "ROUTE_INACTIVE"
    ARRIVES_AFTER_SHORTAGE = "ARRIVES_AFTER_SHORTAGE"
    MIN_SHELF_LIFE_FAILED = "MIN_SHELF_LIFE_FAILED"
    DONOR_RESERVE_BREACH = "DONOR_RESERVE_BREACH"
    RECIPIENT_CANNOT_CONSUME_BEFORE_EXPIRY = "RECIPIENT_CANNOT_CONSUME_BEFORE_EXPIRY"
    LOWER_RANKED_ALTERNATIVE = "LOWER_RANKED_ALTERNATIVE"
    SAFE_TRANSFER_APPROVED_RULES = "SAFE_TRANSFER_APPROVED_RULES"
    ETA_BEFORE_SHORTAGE = "ETA_BEFORE_SHORTAGE"
    DONOR_RESERVE_INTACT = "DONOR_RESERVE_INTACT"
    SHELF_LIFE_CLEARED = "SHELF_LIFE_CLEARED"
    EXPIRY_WASTE_REDUCED = "EXPIRY_WASTE_REDUCED"
    NO_ADDITIONAL_PO_NEEDED = "NO_ADDITIONAL_PO_NEEDED"
    NO_SAFE_TRANSFER_EXISTS = "NO_SAFE_TRANSFER_EXISTS"
    ESCALATED_TO_PROCUREMENT = "ESCALATED_TO_PROCUREMENT"
    ROUTE_DELAYED_PAST_SHORTAGE = "ROUTE_DELAYED_PAST_SHORTAGE"
    INSUFFICIENT_DONOR_RESERVE = "INSUFFICIENT_DONOR_RESERVE"


@dataclass
class DonorCandidate:
    """Candidate donor batch and route evaluated against hard transfer rules."""

    facility_id: int
    facility_code: str
    facility_name: str
    batch_id: int | None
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
    """Candidate donor rejected by hard safety, reserve, expiry, or ETA checks."""

    facility_code: str
    facility_name: str
    batch_code: str
    reason_codes: list[str]
    reason_text: str


@dataclass
class DecisionOutput:
    """Deterministic recommendation produced by the decision rules engine."""

    action_type: str
    status: str
    selected_donor_facility_id: int | None
    selected_donor_code: str | None
    selected_batch_id: int | None
    selected_batch_code: str | None
    proposed_qty: int
    pack_size: int
    eta_day: int | None
    first_shortage_day: int | None
    uncovered_gap_units: int
    donor_reserve_units: int
    donor_min_projected_units: int
    expiry_saved_units: int
    procurement_qty: int
    reason_codes: list[str]
    explanation_text: str
    rejected_alternatives: list[RejectedAlternative]
    what_would_change: str
    timeline_before: list[DayProjection]
    timeline_after: list[DayProjection]


def _evaluate_candidate(
    cand: DonorCandidate,
    recipient_code: str,
    shortage_day: int,
    pack_size: int,
    min_shelf_life_days: int,
    desired_transfer_qty: int,
    recipient_demand: list[float],
) -> tuple[dict | None, RejectedAlternative | None]:
    """Apply hard safety, reserve, expiry, and ETA filters to a single donor candidate."""
    reasons: list[str] = []
    msgs: list[str] = []

    if cand.batch_status != "active":
        reasons.append(f"BATCH_STATUS_{cand.batch_status.upper()}")
        msgs.append(f"Batch {cand.batch_code} status is '{cand.batch_status}'.")
    if cand.batch_storage_type != "ambient":
        reasons.append(ReasonCode.STORAGE_INCOMPATIBLE)
        msgs.append(f"Storage type '{cand.batch_storage_type}' is incompatible.")
    if not cand.route_active:
        reasons.append(ReasonCode.ROUTE_INACTIVE)
        msgs.append(f"Route from {cand.facility_code} to {recipient_code} is inactive.")

    eta_day = cand.route_transit_days
    if eta_day >= shortage_day:
        reasons.append(ReasonCode.ARRIVES_AFTER_SHORTAGE)
        msgs.append(f"Route ETA day {eta_day} is not before {recipient_code}'s first shortage on day {shortage_day}.")

    remaining_shelf = cand.batch_expiry_day - eta_day
    if remaining_shelf < min_shelf_life_days:
        reasons.append(ReasonCode.MIN_SHELF_LIFE_FAILED)
        msgs.append(
            f"Batch {cand.batch_code} has {remaining_shelf} days remaining at ETA, "
            f"below {recipient_code}'s {min_shelf_life_days}-day rule."
        )

    eligible_qty = max(0, cand.batch_qty_on_hand - cand.batch_qty_reserved)
    spareable = max(0, cand.donor_min_projected_stock - cand.donor_reserve_units)
    max_safe_packs = min(eligible_qty, spareable) // max(1, pack_size)
    if max_safe_packs < 1:
        reasons.append(ReasonCode.DONOR_RESERVE_BREACH)
        msgs.append(
            f"{cand.facility_code} cannot release a full {pack_size}-unit pack without breaching its "
            f"{cand.donor_reserve_units}-unit reserve (projected min {cand.donor_min_projected_stock})."
        )

    transfer_qty = min(desired_transfer_qty, max_safe_packs * max(1, pack_size))
    if transfer_qty > 0:
        days_to_consume = max(0, cand.batch_expiry_day - eta_day)
        factor = get_settings().conservative_consumption_factor
        conservative_use = sum(recipient_demand[:days_to_consume]) * factor if days_to_consume > 0 else 0.0
        if (
            transfer_qty > conservative_use
            and days_to_consume < 30
            and sum(recipient_demand[eta_day - 1 : cand.batch_expiry_day - 1]) < transfer_qty
        ):
            reasons.append(ReasonCode.RECIPIENT_CANNOT_CONSUME_BEFORE_EXPIRY)
            msgs.append(
                f"{recipient_code} cannot consume {transfer_qty} units of {cand.batch_code} "
                f"before expiry day {cand.batch_expiry_day}."
            )

    if reasons:
        return None, RejectedAlternative(
            facility_code=cand.facility_code,
            facility_name=cand.facility_name,
            batch_code=cand.batch_code,
            reason_codes=reasons,
            reason_text=" ".join(msgs),
        )

    return {
        "cand": cand,
        "transfer_qty": transfer_qty,
        "eta_day": eta_day,
        "expiry_saved": min(transfer_qty, cand.donor_expiring_unused_units),
    }, None


def _build_transfer_decision(
    best: dict,
    other_feasible: list[dict],
    rejected: list[RejectedAlternative],
    recipient_code: str,
    recipient_batches: list[SimBatch],
    recipient_demand: list[float],
    recipient_receipts: list[SimReceipt],
    shortage_day: int,
    gap_units: int,
    pack_size: int,
    horizon_days: int,
    next_po_day: int | None,
    sim_before_unmet: int,
    timeline_before: list[DayProjection],
) -> DecisionOutput:
    """Rank winning transfer option, replay recipient timeline, and explain."""
    cand: DonorCandidate = best["cand"]
    qty: int = best["transfer_qty"]
    eta: int = best["eta_day"]
    expiry_saved: int = best["expiry_saved"]

    for alt in other_feasible:
        ac: DonorCandidate = alt["cand"]
        rejected.append(
            RejectedAlternative(
                facility_code=ac.facility_code,
                facility_name=ac.facility_name,
                batch_code=ac.batch_code,
                reason_codes=[ReasonCode.LOWER_RANKED_ALTERNATIVE],
                reason_text=(
                    f"Batch {ac.batch_code} at {ac.facility_code} was feasible but ranked below "
                    f"batch {cand.batch_code} at {cand.facility_code} "
                    f"(expiry saved: {alt['expiry_saved']}, ETA: day {alt['eta_day']})."
                ),
            )
        )

    receipts_after = [*recipient_receipts, SimReceipt(eta, qty, cand.batch_expiry_day, cand.batch_code)]
    sim_after = simulate_facility_medicine(
        batches=recipient_batches,
        daily_demand=recipient_demand,
        receipts=receipts_after,
        horizon_days=horizon_days,
        next_po_day=next_po_day,
    )

    reason_codes: list[str] = [
        ReasonCode.SAFE_TRANSFER_APPROVED_RULES,
        ReasonCode.ETA_BEFORE_SHORTAGE,
        ReasonCode.DONOR_RESERVE_INTACT,
        ReasonCode.SHELF_LIFE_CLEARED,
    ]
    if expiry_saved > 0:
        reason_codes.append(ReasonCode.EXPIRY_WASTE_REDUCED)
    if next_po_day is not None and sim_after.total_unmet_units == 0:
        reason_codes.append(ReasonCode.NO_ADDITIONAL_PO_NEEDED)

    po_note = (
        f"No additional order needed because the confirmed day-{next_po_day} receipt restores coverage."
        if next_po_day is not None and sim_after.total_unmet_units == 0
        else f"Monitor replenishment after day {horizon_days}."
    )
    exp_note = (
        f" {expiry_saved} of {cand.donor_expiring_unused_units} at-risk units in batch {cand.batch_code} "
        "are put to use before expiry."
        if expiry_saved > 0
        else ""
    )
    explanation = (
        f"{cand.facility_code} was selected because it can deliver {qty} units of batch {cand.batch_code} by day {eta} "
        f"(before {recipient_code}'s day-{shortage_day} shortage), while keeping {cand.facility_code}'s projected "
        f"minimum stock at {cand.donor_min_projected_stock - qty} units (above its {cand.donor_reserve_units}-unit "
        f"reserve).{exp_note} Projected unmet demand at {recipient_code} falls from {sim_before_unmet} to "
        f"{sim_after.total_unmet_units} units. {po_note}"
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
        timeline_before=timeline_before,
        timeline_after=sim_after.timeline,
    )


def evaluate_transfer_and_procurement(
    medicine_sku: str,
    medicine_storage_type: str,
    criticality: str,
    pack_size: int,
    min_shelf_life_days: int,
    recipient_facility_id: int,
    recipient_code: str,
    recipient_batches: list[SimBatch],
    recipient_demand: list[float],
    recipient_receipts: list[SimReceipt],
    recipient_reserve_units: int,
    recipient_lead_time_days: int,
    recipient_review_period_days: int,
    donor_candidates: list[DonorCandidate],
    horizon_days: int = 14,
) -> DecisionOutput:
    """Filter donor candidates against hard rules, rank deterministically, or escalate."""
    del criticality, recipient_facility_id  # Used by upstream caller/audit; preserved in signature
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
            reason_codes=[ReasonCode.NO_SHORTAGE_PROJECTED],
            explanation_text=f"{recipient_code} has sufficient projected coverage for {medicine_sku}.",
            rejected_alternatives=[],
            what_would_change="A demand spike or delayed inbound PO would trigger a shortage alert.",
            timeline_before=sim_before.timeline,
            timeline_after=sim_before.timeline,
        )

    shortage_day = sim_before.first_shortage_day
    gap_units = sim_before.gap_before_next_receipt if next_po_day is not None else sim_before.total_unmet_units
    packs_needed = max(1, math.ceil(gap_units / max(1, pack_size)))
    desired_transfer_qty = packs_needed * max(1, pack_size)

    feasible: list[dict] = []
    rejected: list[RejectedAlternative] = []
    if medicine_storage_type != "ambient":
        rejected.append(
            RejectedAlternative(
                facility_code="ALL",
                facility_name="Network",
                batch_code="ALL",
                reason_codes=[ReasonCode.SPECIAL_HANDLING_EXCLUDED],
                reason_text=f"{medicine_sku} requires {medicine_storage_type} handling, excluded in MVP.",
            )
        )
    else:
        for cand in donor_candidates:
            ok_opt, rej_opt = _evaluate_candidate(
                cand,
                recipient_code,
                shortage_day,
                pack_size,
                min_shelf_life_days,
                desired_transfer_qty,
                recipient_demand,
            )
            if ok_opt is not None:
                ok_opt["covers_full_gap"] = ok_opt["transfer_qty"] >= gap_units
                feasible.append(ok_opt)
            elif rej_opt is not None:
                rejected.append(rej_opt)

    if feasible:
        feasible.sort(
            key=lambda x: (
                not x["covers_full_gap"],
                -x["expiry_saved"],
                x["eta_day"],
                x["cand"].route_cost_per_pack,
                x["cand"].facility_code,
            )
        )
        return _build_transfer_decision(
            feasible[0],
            feasible[1:],
            rejected,
            recipient_code,
            recipient_batches,
            recipient_demand,
            recipient_receipts,
            shortage_day,
            gap_units,
            pack_size,
            horizon_days,
            next_po_day,
            sim_before.total_unmet_units,
            sim_before.timeline,
        )

    cover_window = min(horizon_days, recipient_lead_time_days + recipient_review_period_days)
    raw_order_needed = max(
        0.0,
        sum(recipient_demand[:cover_window])
        + recipient_reserve_units
        - sum(b.usable_qty for b in recipient_batches)
        - sum(r.quantity for r in recipient_receipts if r.arrival_day <= cover_window),
    )
    po_packs = max(1, math.ceil(raw_order_needed / max(1, pack_size))) if raw_order_needed > 0 else packs_needed
    procurement_qty = po_packs * max(1, pack_size)

    reason_codes: list[str] = [ReasonCode.NO_SAFE_TRANSFER_EXISTS, ReasonCode.ESCALATED_TO_PROCUREMENT]
    if any(ReasonCode.ARRIVES_AFTER_SHORTAGE in r.reason_codes for r in rejected):
        reason_codes.append(ReasonCode.ROUTE_DELAYED_PAST_SHORTAGE)
    if any(ReasonCode.DONOR_RESERVE_BREACH in r.reason_codes for r in rejected):
        reason_codes.append(ReasonCode.INSUFFICIENT_DONOR_RESERVE)

    explanation = (
        f"No safe cross-facility transfer exists for {recipient_code} before its day-{shortage_day} shortage "
        f"({gap_units}-unit uncovered gap). All candidate transfers were rejected by safety, reserve, expiry, or ETA "
        f"rules. Escalated to procurement for authorized review: proposed pack-rounded order of {procurement_qty} units "
        f"(note: standard replenishment lead time {recipient_lead_time_days}d will not prevent the immediate "
        f"day-{shortage_day} gap)."
    )
    what_would_change = (
        f"If an expedited route arrives before day {shortage_day} or a donor batch clears reserve and shelf-life "
        "checks, a safe transfer proposal can replace this escalation."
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
