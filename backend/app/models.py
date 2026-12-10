from datetime import UTC, date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class Medicine(Base):
    """Canonical medicine SKU catalog."""

    __tablename__ = "medicines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    sku_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    medicine_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    strength: Mapped[str] = mapped_column(String(64), nullable=False)
    dosage_form: Mapped[str] = mapped_column(String(64), nullable=False)
    normalized_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    criticality: Mapped[str] = mapped_column(String(32), nullable=False, default="essential")
    storage_type: Mapped[str] = mapped_column(String(32), nullable=False, default="ambient")
    pack_size: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    min_shelf_life_days: Mapped[int] = mapped_column(Integer, nullable=False, default=14)
    unit_cost: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)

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
    """Pharmacy facility participating in the supply network."""

    __tablename__ = "facilities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    facility_type: Mapped[str] = mapped_column(String(64), nullable=False, default="Hospital Pharmacy")
    reserve_units_default: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    reserve_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    default_lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    review_period_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    last_snapshot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class Batch(Base):
    """Lot-level stock batch with expiry and reservation tracking."""

    __tablename__ = "batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    batch_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    facility_id: Mapped[int] = mapped_column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    medicine_id: Mapped[int] = mapped_column(Integer, ForeignKey("medicines.id"), nullable=False, index=True)
    quantity_on_hand: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quantity_reserved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expiry_day: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", index=True)
    storage_type: Mapped[str] = mapped_column(String(32), nullable=False, default="ambient")
    received_date: Mapped[date] = mapped_column(Date, nullable=False, default=date.today)
    snapshot_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    facility: Mapped[Facility] = relationship("Facility")
    medicine: Mapped[Medicine] = relationship("Medicine")

    __table_args__ = (
        UniqueConstraint("batch_code", "facility_id", "medicine_id", name="uq_batch_facility_med"),
        Index("ix_batches_fac_med_status_exp", "facility_id", "medicine_id", "status", "expiry_day"),
    )


class InventoryEvent(Base):
    """Append-only inventory movement ledger."""

    __tablename__ = "inventory_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    facility_id: Mapped[int] = mapped_column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    medicine_id: Mapped[int] = mapped_column(Integer, ForeignKey("medicines.id"), nullable=False, index=True)
    batch_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("batches.id"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    event_day: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reference_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class DailyConsumption(Base):
    """Historical daily dispensing and simulator ground-truth demand."""

    __tablename__ = "daily_consumption"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    facility_id: Mapped[int] = mapped_column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    medicine_id: Mapped[int] = mapped_column(Integer, ForeignKey("medicines.id"), nullable=False, index=True)
    day_index: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    record_date: Mapped[date] = mapped_column(Date, nullable=False)
    observed_dispensing: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual_demand: Mapped[float] = mapped_column(Float, nullable=False)
    stockout_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    missing_report: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    on_hand_eod: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (Index("ix_consumption_fac_med_day", "facility_id", "medicine_id", "day_index"),)


class PurchaseOrder(Base):
    """Inbound supplier purchase orders."""

    __tablename__ = "purchase_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    po_number: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    facility_id: Mapped[int] = mapped_column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    medicine_id: Mapped[int] = mapped_column(Integer, ForeignKey("medicines.id"), nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    order_day: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expected_arrival_day: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="confirmed", index=True)
    is_emergency: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    unit_cost: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    facility: Mapped[Facility] = relationship("Facility")
    medicine: Mapped[Medicine] = relationship("Medicine")


class Route(Base):
    """Inter-facility transfer route with transit time and cost."""

    __tablename__ = "routes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    from_facility_id: Mapped[int] = mapped_column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    to_facility_id: Mapped[int] = mapped_column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    transit_days: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    transfer_cost_per_pack: Mapped[float] = mapped_column(Float, nullable=False, default=15.0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reliability_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.95)

    from_facility: Mapped[Facility] = relationship("Facility", foreign_keys=[from_facility_id])
    to_facility: Mapped[Facility] = relationship("Facility", foreign_keys=[to_facility_id])

    __table_args__ = (UniqueConstraint("from_facility_id", "to_facility_id", name="uq_route_pair"),)


class ForecastRun(Base):
    """Versioned forecast execution metadata."""

    __tablename__ = "forecast_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    snapshot_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False, default="rules-v1.0")
    forecast_version: Mapped[str] = mapped_column(String(32), nullable=False, default="forecast-v1.0")
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False, default=14)
    mae_units: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    rmse_units: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    missed_stockouts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    false_alerts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_warning_days: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    metrics_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class TransferProposal(Base):
    """Explainable redistribution or procurement proposal."""

    __tablename__ = "transfer_proposals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    proposal_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    scenario_name: Mapped[str] = mapped_column(String(64), nullable=False, default="worked_ending_1", index=True)
    snapshot_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False, default="rules-v1.0")
    forecast_version: Mapped[str] = mapped_column(String(32), nullable=False, default="forecast-v1.0")

    medicine_id: Mapped[int] = mapped_column(Integer, ForeignKey("medicines.id"), nullable=False, index=True)
    from_facility_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("facilities.id"), nullable=True)
    to_facility_id: Mapped[int] = mapped_column(Integer, ForeignKey("facilities.id"), nullable=False, index=True)
    batch_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("batches.id"), nullable=True)

    proposed_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pack_size: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    eta_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="Proposed", index=True)
    action_type: Mapped[str] = mapped_column(String(32), nullable=False, default="transfer")
    criticality: Mapped[str] = mapped_column(String(32), nullable=False, default="essential")

    first_shortage_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uncovered_gap_units: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    donor_reserve_units: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    donor_min_projected_units: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expiry_saved_units: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    procurement_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    confidence: Mapped[str] = mapped_column(String(32), nullable=False, default="high")
    reason_codes_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    explanation_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rejected_alternatives_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    what_would_change: Mapped[str] = mapped_column(Text, nullable=False, default="")
    timeline_before_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    timeline_after_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    medicine: Mapped[Medicine] = relationship("Medicine")
    from_facility: Mapped[Facility | None] = relationship("Facility", foreign_keys=[from_facility_id])
    to_facility: Mapped[Facility] = relationship("Facility", foreign_keys=[to_facility_id])
    batch: Mapped[Batch | None] = relationship("Batch")

    __table_args__ = (Index("ix_proposals_scenario_status", "scenario_name", "status"),)


class StockReservation(Base):
    """Atomic stock reservation tied to an approved transfer proposal."""

    __tablename__ = "stock_reservations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    proposal_id: Mapped[int] = mapped_column(Integer, ForeignKey("transfer_proposals.id"), nullable=False, index=True)
    batch_id: Mapped[int] = mapped_column(Integer, ForeignKey("batches.id"), nullable=False, index=True)
    facility_id: Mapped[int] = mapped_column(Integer, ForeignKey("facilities.id"), nullable=False)
    medicine_id: Mapped[int] = mapped_column(Integer, ForeignKey("medicines.id"), nullable=False)
    reserved_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class AuditEvent(Base):
    """Append-only immutable audit log."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_facility: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    details_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)
