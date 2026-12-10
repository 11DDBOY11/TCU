from datetime import datetime, date
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from .db import Base


class Medicine(Base):
    __tablename__ = "medicines"

    id = Column(Integer, primary_key=True, index=True)
    sku_code = Column(String(64), unique=True, nullable=False, index=True)
    medicine_identity = Column(String(128), nullable=False)
    strength = Column(String(64), nullable=False)
    dosage_form = Column(String(64), nullable=False)
    normalized_unit = Column(String(32), nullable=False)
    display_name = Column(String(200), nullable=False)
    criticality = Column(String(32), nullable=False, default="essential")  # critical, essential, standard
    storage_type = Column(String(32), nullable=False, default="ambient")  # ambient, cold_chain, controlled
    pack_size = Column(Integer, nullable=False, default=1)
    min_shelf_life_days = Column(Integer, nullable=False, default=14)
    unit_cost = Column(Float, nullable=False, default=10.0)

    __table_args__ = (
        UniqueConstraint(
            "medicine_identity",
            "strength",
            "dosage_form",
            "normalized_unit",
            name="uq_medicine_canonical_sku",
        ),
    )


class Facility(Base):
    __tablename__ = "facilities"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(32), unique=True, nullable=False, index=True)
    name = Column(String(128), nullable=False)
    facility_type = Column(String(64), nullable=False, default="Hospital Pharmacy")
    reserve_units_default = Column(Integer, nullable=False, default=20)
    reserve_days = Column(Integer, nullable=False, default=7)
    default_lead_time_days = Column(Integer, nullable=False, default=7)
    review_period_days = Column(Integer, nullable=False, default=7)
    last_snapshot_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class Batch(Base):
    __tablename__ = "batches"

    id = Column(Integer, primary_key=True, index=True)
    batch_code = Column(String(64), nullable=False, index=True)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    medicine_id = Column(Integer, ForeignKey("medicines.id"), nullable=False, index=True)
    quantity_on_hand = Column(Integer, nullable=False, default=0)
    quantity_reserved = Column(Integer, nullable=False, default=0)
    expiry_day = Column(Integer, nullable=False)  # relative day from simulation day 0 (e.g. day 12)
    expiry_date = Column(Date, nullable=False)
    status = Column(String(32), nullable=False, default="active")  # active, quarantined, recalled, damaged, expired
    storage_type = Column(String(32), nullable=False, default="ambient")
    received_date = Column(Date, nullable=False, default=date.today)
    snapshot_timestamp = Column(DateTime, nullable=False, default=datetime.utcnow)

    facility = relationship("Facility")
    medicine = relationship("Medicine")

    __table_args__ = (
        UniqueConstraint("batch_code", "facility_id", "medicine_id", name="uq_batch_facility_med"),
    )


class InventoryEvent(Base):
    __tablename__ = "inventory_events"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    medicine_id = Column(Integer, ForeignKey("medicines.id"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=True)
    event_type = Column(String(32), nullable=False)  # receipt, dispense, expiry, reserve, release, dispatch, receive, adjustment
    quantity_delta = Column(Integer, nullable=False)
    event_day = Column(Integer, nullable=False, default=0)
    reference_id = Column(String(64), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class DailyConsumption(Base):
    __tablename__ = "daily_consumption"

    id = Column(Integer, primary_key=True, index=True)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    medicine_id = Column(Integer, ForeignKey("medicines.id"), nullable=False, index=True)
    day_index = Column(Integer, nullable=False, index=True)
    record_date = Column(Date, nullable=False)
    observed_dispensing = Column(Float, nullable=True)  # None = missing report
    actual_demand = Column(Float, nullable=False)  # Simulator ground truth, NEVER fed into forecast model
    stockout_flag = Column(Boolean, nullable=False, default=False)
    missing_report = Column(Boolean, nullable=False, default=False)
    on_hand_eod = Column(Integer, nullable=False, default=0)


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id = Column(Integer, primary_key=True, index=True)
    po_number = Column(String(64), unique=True, nullable=False)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    medicine_id = Column(Integer, ForeignKey("medicines.id"), nullable=False, index=True)
    quantity = Column(Integer, nullable=False)
    order_day = Column(Integer, nullable=False, default=0)
    expected_arrival_day = Column(Integer, nullable=False)
    status = Column(String(32), nullable=False, default="confirmed")  # confirmed, proposed, received, cancelled
    is_emergency = Column(Boolean, nullable=False, default=False)
    unit_cost = Column(Float, nullable=False, default=10.0)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    facility = relationship("Facility")
    medicine = relationship("Medicine")


class Route(Base):
    __tablename__ = "routes"

    id = Column(Integer, primary_key=True, index=True)
    from_facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    to_facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    transit_days = Column(Integer, nullable=False, default=1)
    transfer_cost_per_pack = Column(Float, nullable=False, default=15.0)
    is_active = Column(Boolean, nullable=False, default=True)
    reliability_score = Column(Float, nullable=False, default=0.95)

    from_facility = relationship("Facility", foreign_keys=[from_facility_id])
    to_facility = relationship("Facility", foreign_keys=[to_facility_id])

    __table_args__ = (
        UniqueConstraint("from_facility_id", "to_facility_id", name="uq_route_pair"),
    )


class ForecastRun(Base):
    __tablename__ = "forecast_runs"

    id = Column(Integer, primary_key=True, index=True)
    snapshot_id = Column(String(64), nullable=False, index=True)
    rule_version = Column(String(32), nullable=False, default="rules-v1.0")
    forecast_version = Column(String(32), nullable=False, default="forecast-v1.0")
    model_name = Column(String(64), nullable=False)
    horizon_days = Column(Integer, nullable=False, default=14)
    mae_units = Column(Float, nullable=False, default=0.0)
    rmse_units = Column(Float, nullable=False, default=0.0)
    missed_stockouts = Column(Integer, nullable=False, default=0)
    false_alerts = Column(Integer, nullable=False, default=0)
    avg_warning_days = Column(Float, nullable=False, default=0.0)
    metrics_json = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class TransferProposal(Base):
    __tablename__ = "transfer_proposals"

    id = Column(Integer, primary_key=True, index=True)
    proposal_code = Column(String(64), unique=True, nullable=False, index=True)
    scenario_name = Column(String(64), nullable=False, default="worked_ending_1")
    snapshot_id = Column(String(64), nullable=False)
    rule_version = Column(String(32), nullable=False, default="rules-v1.0")
    forecast_version = Column(String(32), nullable=False, default="forecast-v1.0")

    medicine_id = Column(Integer, ForeignKey("medicines.id"), nullable=False)
    from_facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=True)
    to_facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=True)

    proposed_qty = Column(Integer, nullable=False, default=0)
    pack_size = Column(Integer, nullable=False, default=1)
    eta_day = Column(Integer, nullable=True)
    status = Column(String(32), nullable=False, default="Proposed")
    # Proposed, Approved/Reserved, In Transit, Received, Rejected, Cancelled, Escalated/Procurement
    action_type = Column(String(32), nullable=False, default="transfer")  # transfer, procurement, none
    criticality = Column(String(32), nullable=False, default="essential")

    first_shortage_day = Column(Integer, nullable=True)
    uncovered_gap_units = Column(Integer, nullable=False, default=0)
    donor_reserve_units = Column(Integer, nullable=False, default=0)
    donor_min_projected_units = Column(Integer, nullable=False, default=0)
    expiry_saved_units = Column(Integer, nullable=False, default=0)
    procurement_qty = Column(Integer, nullable=False, default=0)

    confidence = Column(String(32), nullable=False, default="high")  # high, low
    reason_codes_json = Column(Text, nullable=False, default="[]")
    explanation_text = Column(Text, nullable=False, default="")
    rejected_alternatives_json = Column(Text, nullable=False, default="[]")
    what_would_change = Column(Text, nullable=False, default="")
    timeline_before_json = Column(Text, nullable=False, default="[]")
    timeline_after_json = Column(Text, nullable=False, default="[]")

    approved_by = Column(String(64), nullable=True)
    rejection_reason = Column(Text, nullable=True)
    idempotency_key = Column(String(128), nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    medicine = relationship("Medicine")
    from_facility = relationship("Facility", foreign_keys=[from_facility_id])
    to_facility = relationship("Facility", foreign_keys=[to_facility_id])
    batch = relationship("Batch")


class StockReservation(Base):
    __tablename__ = "stock_reservations"

    id = Column(Integer, primary_key=True, index=True)
    proposal_id = Column(Integer, ForeignKey("transfer_proposals.id"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("batches.id"), nullable=False, index=True)
    facility_id = Column(Integer, ForeignKey("facilities.id"), nullable=False)
    medicine_id = Column(Integer, ForeignKey("medicines.id"), nullable=False)
    reserved_qty = Column(Integer, nullable=False)
    status = Column(String(32), nullable=False, default="active")  # active, dispatched, released
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id = Column(Integer, primary_key=True, index=True)
    entity_type = Column(String(64), nullable=False)
    entity_id = Column(String(64), nullable=False)
    action = Column(String(64), nullable=False)
    actor_role = Column(String(64), nullable=False)
    actor_facility = Column(String(32), nullable=True)
    reason = Column(Text, nullable=True)
    details_json = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
