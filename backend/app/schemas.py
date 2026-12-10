from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class SimulationRunRequest(BaseModel):
    scenario: str = Field(
        default="worked_ending_1",
        pattern="^(worked_ending_1|worked_ending_2|network_forecast)$",
        description="worked_ending_1 | worked_ending_2 | network_forecast",
    )
    horizon_days: int = Field(default=14, ge=7, le=30)
    stress_demand_multiplier: float = Field(default=1.0, ge=0.5, le=3.0)
    supplier_delay_days: int = Field(default=0, ge=0, le=14)


class ApproveProposalRequest(BaseModel):
    revised_qty: Optional[int] = Field(default=None, ge=1, le=100000)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    note: Optional[str] = Field(default=None, max_length=500)


class RejectProposalRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class LifecycleActionRequest(BaseModel):
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    note: Optional[str] = Field(default=None, max_length=500)


class UpdateCriticalityRequest(BaseModel):
    criticality: str = Field(..., pattern="^(critical|essential|standard)$")
    reason: Optional[str] = Field(default=None, max_length=500)


class CSVImportResponse(BaseModel):
    template_type: str
    rows_processed: int
    rows_inserted: int
    rows_updated: int
    warnings: List[str]
    errors: List[str]
    snapshot_fresh: bool
