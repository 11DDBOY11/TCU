import copy
from dataclasses import dataclass, field


@dataclass
class SimBatch:
    """In-memory batch state used during day-by-day FEFO simulation."""

    batch_id: int | None
    batch_code: str
    quantity: int
    reserved: int
    expiry_day: int
    status: str = "active"
    storage_type: str = "ambient"

    @property
    def usable_qty(self) -> int:
        """Return unreserved, active quantity available to dispense or transfer."""
        if self.status != "active":
            return 0
        return max(0, self.quantity - self.reserved)


@dataclass
class SimReceipt:
    """Confirmed inbound receipt arriving at the start of `arrival_day`."""

    arrival_day: int
    quantity: int
    expiry_day: int = 90
    batch_code: str = "PO-INBOUND"


@dataclass
class DayProjection:
    """Daily inventory ledger snapshot produced by the FEFO simulator."""

    day: int
    opening_stock: int
    receipts: int
    expired: int
    demand: float
    dispensed: float
    unmet: float
    ending_stock: int


@dataclass
class ExpiringBatchRisk:
    """Batch projected to expire with unused stock during the simulation window."""

    batch_id: int | None
    batch_code: str
    expiry_day: int
    projected_unused_units: int


@dataclass
class SimulationResult:
    """Aggregated outcome of a multi-day FEFO inventory simulation."""

    timeline: list[DayProjection]
    first_shortage_day: int | None
    total_unmet_units: int
    gap_before_next_receipt: int
    min_projected_stock: int
    total_expired_units: int
    expiring_batches: list[ExpiringBatchRisk] = field(default_factory=list)


@dataclass
class PolicyReplayResult:
    """Comparative policy metrics across identical demand and disruption scenarios."""

    policy_name: str
    label: str
    unmet_units: int
    stockout_days_total: int
    stockout_days_critical: int
    expired_units: int
    emergency_orders: int
    transfer_count: int
    transfer_cost: float
    donor_reserve_breaches: int
    stress_donor_shortages: int
    is_simulated: bool = True


def _apply_receipts(sim_batches: list[SimBatch], day_receipts: list[SimReceipt]) -> int:
    """Add confirmed receipts arriving on `day` before expiry and dispensing."""
    total_added = 0
    for rec in day_receipts:
        if rec.quantity > 0:
            sim_batches.append(
                SimBatch(
                    batch_id=None,
                    batch_code=rec.batch_code,
                    quantity=rec.quantity,
                    reserved=0,
                    expiry_day=rec.expiry_day,
                    status="active",
                )
            )
            total_added += rec.quantity
    return total_added


def _expire_batches(sim_batches: list[SimBatch], day: int, risks: list[ExpiringBatchRisk]) -> int:
    """Expire batches whose `expiry_day <= day` before dispensing."""
    day_expired = 0
    for batch in sim_batches:
        if batch.status == "active" and batch.expiry_day <= day:
            unused = batch.usable_qty
            if unused > 0:
                day_expired += unused
                risks.append(
                    ExpiringBatchRisk(
                        batch_id=batch.batch_id,
                        batch_code=batch.batch_code,
                        expiry_day=batch.expiry_day,
                        projected_unused_units=unused,
                    )
                )
            batch.quantity = batch.reserved
            batch.status = "expired"
    return day_expired


def _dispense_fefo(sim_batches: list[SimBatch], demand: float) -> float:
    """Consume demand in First-Expiry-First-Out order to minimize expiry waste."""
    remaining = demand
    dispensed = 0.0
    active_sorted = sorted(
        (b for b in sim_batches if b.usable_qty > 0),
        key=lambda x: (x.expiry_day, x.batch_code),
    )
    for batch in active_sorted:
        if remaining <= 0:
            break
        take = min(batch.usable_qty, int(round(remaining)))
        batch.quantity -= take
        dispensed += take
        remaining -= take
    return dispensed


def simulate_facility_medicine(
    batches: list[SimBatch],
    daily_demand: list[float],
    receipts: list[SimReceipt],
    horizon_days: int | None = None,
    next_po_day: int | None = None,
) -> SimulationResult:
    """Simulate batch-level inventory day by day using FEFO order.

    Documented daily event order (1-indexed days 1..N):
      1. Confirmed Receipts
      2. Expiry (batches with expiry_day <= day expire unused)
      3. Reservations (excluded via usable_qty)
      4. Dispensing (earliest expiry_day first)
    """
    n_days = horizon_days if horizon_days is not None else len(daily_demand)
    sim_batches = [copy.deepcopy(b) for b in batches]
    receipts_by_day: dict[int, list[SimReceipt]] = {}
    for rec in receipts:
        receipts_by_day.setdefault(rec.arrival_day, []).append(rec)

    timeline: list[DayProjection] = []
    first_shortage_day: int | None = None
    total_unmet = 0.0
    gap_before_po = 0.0
    total_expired = 0
    expiring_risks: list[ExpiringBatchRisk] = []
    min_stock = sum(b.usable_qty for b in sim_batches)

    for day in range(1, n_days + 1):
        opening = sum(b.usable_qty for b in sim_batches)
        day_receipts = _apply_receipts(sim_batches, receipts_by_day.get(day, []))
        day_expired = _expire_batches(sim_batches, day, expiring_risks)
        total_expired += day_expired

        demand = (
            float(daily_demand[day - 1])
            if day - 1 < len(daily_demand)
            else float(daily_demand[-1] if daily_demand else 0.0)
        )
        dispensed = _dispense_fefo(sim_batches, demand)
        unmet = max(0.0, demand - dispensed)

        if unmet > 0:
            if first_shortage_day is None:
                first_shortage_day = day
            total_unmet += unmet
            if next_po_day is None or day < next_po_day:
                gap_before_po += unmet

        ending = sum(b.usable_qty for b in sim_batches)
        min_stock = min(min_stock, ending)
        timeline.append(
            DayProjection(
                day=day,
                opening_stock=opening,
                receipts=day_receipts,
                expired=day_expired,
                demand=round(demand, 2),
                dispensed=round(dispensed, 2),
                unmet=round(unmet, 2),
                ending_stock=ending,
            )
        )

    return SimulationResult(
        timeline=timeline,
        first_shortage_day=first_shortage_day,
        total_unmet_units=int(round(total_unmet)),
        gap_before_next_receipt=int(round(gap_before_po)),
        min_projected_stock=min_stock,
        total_expired_units=total_expired,
        expiring_batches=expiring_risks,
    )


def _replay_single_item(
    policy_key: str,
    item: dict,
    horizon_days: int,
    stress_mult: float,
    supplier_delay: int,
) -> tuple[SimulationResult, int, int, float, int, int]:
    """Replay one SKU under a given policy and return metrics."""
    base_demand = [d * stress_mult for d in item["daily_demand"][:horizon_days]]
    base_receipts = [
        SimReceipt(
            arrival_day=r.arrival_day + supplier_delay,
            quantity=r.quantity,
            expiry_day=r.expiry_day,
            batch_code=r.batch_code,
        )
        for r in item.get("receipts", [])
    ]
    batches = copy.deepcopy(item["batches"])
    lead_time = int(item.get("lead_time", 7)) + supplier_delay
    reserve = int(item.get("reserve_units", 10))
    pack_size = int(item.get("pack_size", 2))

    emergency_orders = 0
    transfer_count = 0
    transfer_cost = 0.0
    expiry_offset = 0
    stress_shortages = 0

    if policy_key == "reactive_procurement":
        sim_pre = simulate_facility_medicine(batches, base_demand, base_receipts, horizon_days)
        if sim_pre.first_shortage_day is not None:
            emergency_orders += 1
            order_day = sim_pre.first_shortage_day
            base_receipts.append(
                SimReceipt(
                    arrival_day=order_day + lead_time,
                    quantity=max(pack_size, sim_pre.total_unmet_units + reserve),
                    expiry_day=order_day + lead_time + 90,
                    batch_code="PO-EMERG",
                )
            )
    elif policy_key == "predictive_procurement_only":
        sim_pre = simulate_facility_medicine(batches, base_demand, base_receipts, horizon_days)
        if sim_pre.first_shortage_day is not None:
            if sim_pre.first_shortage_day <= lead_time:
                emergency_orders += 1
            base_receipts.append(
                SimReceipt(
                    arrival_day=1 + lead_time,
                    quantity=max(pack_size, sim_pre.total_unmet_units + reserve),
                    expiry_day=1 + lead_time + 90,
                    batch_code="PO-PRED",
                )
            )
    else:
        qty = int(item.get("safe_transfer_qty", 0))
        if qty > 0:
            transfer_count += 1
            transfer_cost += float(item.get("safe_transfer_cost", 15.0))
            expiry_offset = int(item.get("safe_transfer_expiry_saved", 0))
            base_receipts.append(
                SimReceipt(
                    arrival_day=int(item.get("safe_transfer_eta", 1)),
                    quantity=qty,
                    expiry_day=int(item.get("safe_transfer_expiry", 30)),
                    batch_code="XFER-IN",
                )
            )
            if stress_mult > 1.2:
                donor_reserve = int(item.get("donor_reserve", 60))
                donor_min = int(item.get("donor_base_min", 84)) - qty - int((stress_mult - 1.0) * 30)
                if donor_min < donor_reserve:
                    stress_shortages += 1

        sim_pre = simulate_facility_medicine(batches, base_demand, base_receipts, horizon_days)
        if sim_pre.first_shortage_day is not None:
            emergency_orders += 1
            base_receipts.append(
                SimReceipt(
                    arrival_day=1 + lead_time,
                    quantity=max(pack_size, sim_pre.total_unmet_units + reserve),
                    expiry_day=1 + lead_time + 90,
                    batch_code="PO-FALLBACK",
                )
            )

    sim = simulate_facility_medicine(batches, base_demand, base_receipts, horizon_days)
    return sim, emergency_orders, transfer_count, transfer_cost, expiry_offset, stress_shortages


def run_policy_replay(
    scenario_items: list[dict],
    horizon_days: int = 30,
    stress_demand_multiplier: float = 1.0,
    supplier_delay_days: int = 0,
) -> list[PolicyReplayResult]:
    """Replay 3 policies against identical demand, opening stock, and disruptions."""
    policies = [
        ("reactive_procurement", "1. Reactive Procurement (No Prediction)"),
        ("predictive_procurement_only", "2. Predictive Procurement Only"),
        ("predictive_plus_redistribution", "3. Predictive + Constrained Redistribution"),
    ]
    results: list[PolicyReplayResult] = []
    for policy_key, label in policies:
        unmet_units = 0
        stockout_days_total = 0
        stockout_days_critical = 0
        expired_units = 0
        emergency_orders = 0
        transfer_count = 0
        transfer_cost = 0.0
        stress_shortages = 0

        for item in scenario_items:
            sim, emerg, xfers, x_cost, exp_saved, s_short = _replay_single_item(
                policy_key, item, horizon_days, stress_demand_multiplier, supplier_delay_days
            )
            unmet_units += sim.total_unmet_units
            expired_units = max(0, expired_units + sim.total_expired_units - exp_saved)
            s_days = sum(1 for d in sim.timeline if d.unmet > 0)
            stockout_days_total += s_days
            if item.get("criticality", "essential") == "critical":
                stockout_days_critical += s_days
            emergency_orders += emerg
            transfer_count += xfers
            transfer_cost += x_cost
            stress_shortages += s_short

        results.append(
            PolicyReplayResult(
                policy_name=policy_key,
                label=label,
                unmet_units=unmet_units,
                stockout_days_total=stockout_days_total,
                stockout_days_critical=stockout_days_critical,
                expired_units=expired_units,
                emergency_orders=emergency_orders,
                transfer_count=transfer_count,
                transfer_cost=round(transfer_cost, 2),
                donor_reserve_breaches=0,
                stress_donor_shortages=stress_shortages,
                is_simulated=True,
            )
        )
    return results
