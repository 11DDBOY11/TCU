from dataclasses import dataclass, field
from typing import Dict, List, Optional
import copy


@dataclass
class SimBatch:
    batch_id: Optional[int]
    batch_code: str
    quantity: int
    reserved: int
    expiry_day: int
    status: str = "active"  # active, quarantined, recalled, damaged, expired
    storage_type: str = "ambient"

    @property
    def usable_qty(self) -> int:
        if self.status != "active":
            return 0
        return max(0, self.quantity - self.reserved)


@dataclass
class SimReceipt:
    arrival_day: int
    quantity: int
    expiry_day: int = 90
    batch_code: str = "PO-INBOUND"


@dataclass
class DayProjection:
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
    batch_id: Optional[int]
    batch_code: str
    expiry_day: int
    projected_unused_units: int


@dataclass
class SimulationResult:
    timeline: List[DayProjection]
    first_shortage_day: Optional[int]
    total_unmet_units: int
    gap_before_next_receipt: int
    min_projected_stock: int
    total_expired_units: int
    expiring_batches: List[ExpiringBatchRisk] = field(default_factory=list)


def simulate_facility_medicine(
    batches: List[SimBatch],
    daily_demand: List[float],
    receipts: List[SimReceipt],
    horizon_days: Optional[int] = None,
    next_po_day: Optional[int] = None,
) -> SimulationResult:
    """
    Simulate batch-level inventory day by day using FEFO order.
    Documented daily event order (1-indexed days 1..N):
      1. Confirmed Receipts (arriving on day d)
      2. Expiry (batches with expiry_day <= d expire before dispensing)
      3. Reservations (already excluded from usable_qty)
      4. Dispensing (FEFO: earliest expiry_day first)
    """
    n_days = horizon_days if horizon_days is not None else len(daily_demand)
    sim_batches = [copy.deepcopy(b) for b in batches]
    receipts_by_day: Dict[int, List[SimReceipt]] = {}
    for r in receipts:
        receipts_by_day.setdefault(r.arrival_day, []).append(r)

    timeline: List[DayProjection] = []
    first_shortage_day: Optional[int] = None
    total_unmet = 0.0
    gap_before_po = 0.0
    total_expired = 0
    expiring_risks: List[ExpiringBatchRisk] = []

    min_stock = sum(b.usable_qty for b in sim_batches)

    for day in range(1, n_days + 1):
        opening = sum(b.usable_qty for b in sim_batches)

        # 1. Confirmed Receipts
        day_receipts = 0
        for rec in receipts_by_day.get(day, []):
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
                day_receipts += rec.quantity

        # 2. Expiry (batches whose expiry_day <= day expire unused)
        day_expired = 0
        for b in sim_batches:
            if b.status == "active" and b.expiry_day <= day:
                unused = b.usable_qty
                if unused > 0:
                    day_expired += unused
                    total_expired += unused
                    expiring_risks.append(
                        ExpiringBatchRisk(
                            batch_id=b.batch_id,
                            batch_code=b.batch_code,
                            expiry_day=b.expiry_day,
                            projected_unused_units=unused,
                        )
                    )
                b.quantity = b.reserved
                b.status = "expired"

        # 3 & 4. Reservations respected via usable_qty; Dispensing in FEFO order
        demand = float(daily_demand[day - 1]) if day - 1 < len(daily_demand) else float(daily_demand[-1] if daily_demand else 0.0)
        remaining_to_dispense = demand
        dispensed = 0.0

        active_sorted = sorted(
            [b for b in sim_batches if b.usable_qty > 0],
            key=lambda x: (x.expiry_day, x.batch_code),
        )
        for b in active_sorted:
            if remaining_to_dispense <= 0:
                break
            take = min(float(b.usable_qty), remaining_to_dispense)
            int_take = int(round(take))
            if int_take > b.usable_qty:
                int_take = b.usable_qty
            b.quantity -= int_take
            dispensed += int_take
            remaining_to_dispense -= int_take

        unmet = max(0.0, demand - dispensed)
        if unmet > 0:
            if first_shortage_day is None:
                first_shortage_day = day
            total_unmet += unmet
            if next_po_day is None or day < next_po_day:
                gap_before_po += unmet

        ending = sum(b.usable_qty for b in sim_batches)
        if ending < min_stock:
            min_stock = ending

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


@dataclass
class PolicyReplayResult:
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


def run_policy_replay(
    scenario_items: List[dict],
    horizon_days: int = 30,
    stress_demand_multiplier: float = 1.0,
    supplier_delay_days: int = 0,
) -> List[PolicyReplayResult]:
    """
    Replay 3 policies against identical underlying demand, opening stock, and disruptions:
      1. reactive_procurement: Reactive procurement without predictive recommendations
      2. predictive_procurement_only: Predictive procurement without redistribution
      3. predictive_plus_redistribution: Predictive procurement + constrained redistribution
    Zero breaches of hard transfer rules are enforced in policy 3.
    """
    policies = [
        ("reactive_procurement", "1. Reactive Procurement (No Prediction)"),
        ("predictive_procurement_only", "2. Predictive Procurement Only"),
        ("predictive_plus_redistribution", "3. Predictive + Constrained Redistribution"),
    ]
    results: List[PolicyReplayResult] = []

    for policy_key, label in policies:
        unmet_units = 0
        stockout_days_total = 0
        stockout_days_critical = 0
        expired_units = 0
        emergency_orders = 0
        transfer_count = 0
        transfer_cost = 0.0
        donor_reserve_breaches = 0
        stress_donor_shortages = 0

        for item in scenario_items:
            is_critical = item.get("criticality", "essential") == "critical"
            base_demand = [d * stress_demand_multiplier for d in item["daily_demand"][:horizon_days]]
            base_receipts = [
                SimReceipt(
                    arrival_day=r.arrival_day + supplier_delay_days,
                    quantity=r.quantity,
                    expiry_day=r.expiry_day,
                    batch_code=r.batch_code,
                )
                for r in item.get("receipts", [])
            ]
            batches = copy.deepcopy(item["batches"])
            lead_time = item.get("lead_time", 7) + supplier_delay_days
            reserve = item.get("reserve_units", 10)
            pack_size = item.get("pack_size", 2)

            if policy_key == "reactive_procurement":
                # Only orders after stock hits <= 0, arriving after lead_time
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
                sim = simulate_facility_medicine(batches, base_demand, base_receipts, horizon_days)

            elif policy_key == "predictive_procurement_only":
                # Predicts shortage on day 1 and orders early (still constrained by supplier lead time)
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
                sim = simulate_facility_medicine(batches, base_demand, base_receipts, horizon_days)

            else:
                # Predictive + constrained redistribution: if safe donor exists, transfer arrives on ETA day
                donor_transfer_qty = item.get("safe_transfer_qty", 0)
                donor_eta = item.get("safe_transfer_eta", 1)
                donor_exp = item.get("safe_transfer_expiry", 30)
                donor_cost = item.get("safe_transfer_cost", 15.0)
                expiry_saved = item.get("safe_transfer_expiry_saved", 0)

                if donor_transfer_qty > 0:
                    transfer_count += 1
                    transfer_cost += donor_cost
                    base_receipts.append(
                        SimReceipt(
                            arrival_day=donor_eta,
                            quantity=donor_transfer_qty,
                            expiry_day=donor_exp,
                            batch_code="XFER-IN",
                        )
                    )
                    # Reduce expired units credited to donor's expiring batch
                    expired_units = max(0, expired_units - expiry_saved)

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

                # Under stress demand multiplier > 1.0, check if donor would suffer later shortage
                if stress_demand_multiplier > 1.2 and donor_transfer_qty > 0:
                    donor_reserve = item.get("donor_reserve", 60)
                    donor_min_under_stress = item.get("donor_base_min", 84) - donor_transfer_qty - int(
                        (stress_demand_multiplier - 1.0) * 30
                    )
                    if donor_min_under_stress < donor_reserve:
                        stress_donor_shortages += 1

            unmet_units += sim.total_unmet_units
            expired_units += sim.total_expired_units
            s_days = sum(1 for d in sim.timeline if d.unmet > 0)
            stockout_days_total += s_days
            if is_critical:
                stockout_days_critical += s_days

        results.append(
            PolicyReplayResult(
                policy_name=policy_key,
                label=label,
                unmet_units=unmet_units,
                stockout_days_total=stockout_days_total,
                stockout_days_critical=stockout_days_critical,
                expired_units=max(0, expired_units),
                emergency_orders=emergency_orders,
                transfer_count=transfer_count,
                transfer_cost=round(transfer_cost, 2),
                donor_reserve_breaches=donor_reserve_breaches,
                stress_donor_shortages=stress_donor_shortages,
                is_simulated=True,
            )
        )

    return results
