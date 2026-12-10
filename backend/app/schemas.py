from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    """Base request schema forbidding unexpected fields."""

    model_config = ConfigDict(extra="forbid")


class DemoLoginRequest(StrictModel):
    """Request payload for issuing a short-lived signed demo role token."""

    role: str = Field(
        default="central_coordinator",
        pattern="^(central_coordinator|pharmacist|procurement_manager|doctor|viewer)$",
    )
    facility: str = Field(default="NETWORK", pattern="^(NETWORK|FAC-A|FAC-B|FAC-C)$")


class DemoTokenResponse(BaseModel):
    """Signed JWT demo token response."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    role: str
    facility: str
    is_simulated: bool = True


class SimulationRunRequest(StrictModel):
    """Parameters to execute a forecasting + FEFO simulation + rules run."""

    scenario: str = Field(
        default="worked_ending_1",
        pattern="^(worked_ending_1|worked_ending_2|network_forecast)$",
        description="worked_ending_1 | worked_ending_2 | network_forecast",
    )
    horizon_days: int = Field(default=14, ge=7, le=30)
    stress_demand_multiplier: float = Field(default=1.0, ge=0.5, le=3.0)
    supplier_delay_days: int = Field(default=0, ge=0, le=14)


class ApproveProposalRequest(StrictModel):
    """Request to approve and atomically reserve donor stock for a proposal."""

    revised_qty: int | None = Field(default=None, ge=1, le=100_000)
    idempotency_key: str | None = Field(default=None, max_length=128)
    note: str | None = Field(default=None, max_length=500)


class RejectProposalRequest(StrictModel):
    """Request to reject a proposal with a mandatory audit reason."""

    reason: str = Field(..., min_length=3, max_length=500)


class LifecycleActionRequest(StrictModel):
    """Request payload for dispatch, receive, or cancel lifecycle transitions."""

    idempotency_key: str | None = Field(default=None, max_length=128)
    note: str | None = Field(default=None, max_length=500)


class UpdateCriticalityRequest(StrictModel):
    """Request payload for clinical/pharmacy leads updating medicine criticality."""

    criticality: str = Field(..., pattern="^(critical|essential|standard)$")
    reason: str | None = Field(default=None, max_length=500)


class CSVImportResponse(BaseModel):
    """Validation and ingestion summary returned by POST /imports."""

    template_type: str
    rows_processed: int
    rows_inserted: int
    rows_updated: int
    warnings: list[str]
    errors: list[str]
    snapshot_fresh: bool


class HealthResponse(BaseModel):
    """Service liveness response."""

    status: str
    simulated: bool
    version: str
