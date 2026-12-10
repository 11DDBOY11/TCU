import csv
import io
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session, joinedload

from .config import get_settings
from .db import Base, SessionLocal, engine, get_db
from .engines.forecasting import rolling_origin_backtest
from .engines.simulator import SimBatch, SimReceipt, run_policy_replay
from .errors import (
    AuthorizationFailure,
    DomainError,
    NotFoundError,
    ValidationFailure,
    domain_error_handler,
    http_exception_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)
from .logging_config import configure_logging, request_id_ctx
from .models import AuditEvent, Batch, DailyConsumption, Facility, Medicine, PurchaseOrder, Route, TransferProposal
from .schemas import (
    ApproveProposalRequest,
    CSVImportResponse,
    DemoLoginRequest,
    DemoTokenResponse,
    HealthResponse,
    LifecycleActionRequest,
    RejectProposalRequest,
    SimulationRunRequest,
    UpdateCriticalityRequest,
)
from .security import Actor, create_demo_token, enforce_rate_limit, get_actor, require_roles
from .seed import seed_database
from .services.csv_importer import import_csv_data
from .services.serializers import build_network_overview_payload, serialize_audit_event, serialize_proposal
from .services.workflow_service import (
    _load_consumption_df,
    approve_proposal,
    cancel_proposal,
    dispatch_proposal,
    receive_proposal,
    reject_proposal,
    run_simulation_and_generate_proposals,
)

settings = get_settings()
logger = configure_logging(settings.log_level)

Base.metadata.create_all(bind=engine)
_BACKTEST_CACHE: dict[tuple[int, int], dict[str, Any]] = {}


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """Seed synthetic network on first boot and pre-warm 7-day backtest cache."""
    db = SessionLocal()
    try:
        res = seed_database(db, reset=False)
        if res != "already_seeded" or db.query(TransferProposal).count() == 0:
            for sc in ("worked_ending_2", "network_forecast", "worked_ending_1"):
                run_simulation_and_generate_proposals(db, scenario=sc)
        row_count = db.query(DailyConsumption).count()
        if row_count > 0 and (7, row_count) not in _BACKTEST_CACHE:
            df = _load_consumption_df(db)
            if not df.empty:
                metrics = rolling_origin_backtest(df, horizon_days=7)
                _BACKTEST_CACHE[(7, row_count)] = {
                    "is_simulated": True,
                    "horizon_days": 7,
                    "models": [asdict(m) for m in metrics],
                }
        logger.info("Application startup complete")
    finally:
        db.close()
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Simulated multi-facility pharmacy operations decision-support platform: "
        "predictive stockout intelligence, FEFO expiry intelligence, constrained redistribution, "
        "and auditable procurement escalation."
    ),
    lifespan=lifespan,
)

app.add_exception_handler(DomainError, domain_error_handler)  # type: ignore[arg-type]
app.add_exception_handler(HTTPException, http_exception_handler)  # type: ignore[arg-type]
app.add_exception_handler(RequestValidationError, validation_exception_handler)  # type: ignore[arg-type]
app.add_exception_handler(Exception, unhandled_exception_handler)

cors_origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
if settings.render_external_url:
    cors_origins.append(settings.render_external_url.strip())

app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Demo-Role", "X-Demo-Facility"],
)


@app.middleware("http")
async def security_and_request_id_middleware(request: Request, call_next: Any) -> Response:
    """Attach request ID context, structured request log, and strict security headers."""
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    token = request_id_ctx.set(req_id)
    try:
        response: Response = await call_next(request)
    finally:
        request_id_ctx.reset(token)

    response.headers["X-Request-ID"] = req_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
    )
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if not request.url.path.startswith("/assets/"):
        response.headers["Cache-Control"] = "no-store"
    else:
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


@app.get("/health", response_model=HealthResponse, tags=["System"], summary="Service health check")
def health() -> HealthResponse:
    """Lightweight liveness endpoint for Render and container health checks."""
    return HealthResponse(status="ok", simulated=True, version=settings.app_version)


@app.post(
    "/auth/demo-login",
    response_model=DemoTokenResponse,
    tags=["Auth"],
    summary="Issue signed short-lived demo JWT",
)
def demo_login(
    req: DemoLoginRequest,
    _rl: None = Depends(enforce_rate_limit),
) -> DemoTokenResponse:
    """Issue a signed HS256 JWT for one of the simulated MVP stakeholder personas."""
    token, expires_in = create_demo_token(req.role, req.facility)
    return DemoTokenResponse(
        access_token=token,
        expires_in=expires_in,
        role=req.role,
        facility=req.facility,
    )


@app.get("/network/overview", tags=["Network"], summary="Get network inventory matrix & expiry risks")
def network_overview(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return full 12-SKU x 3-facility stock matrix, routes, and expiring batches."""
    facilities = db.query(Facility).order_by(Facility.code).all()
    medicines = db.query(Medicine).order_by(Medicine.sku_code).all()
    batches = db.query(Batch).all()
    pos = db.query(PurchaseOrder).filter(PurchaseOrder.status == "confirmed").all()
    routes = db.query(Route).options(joinedload(Route.from_facility), joinedload(Route.to_facility)).all()
    return build_network_overview_payload(facilities, medicines, batches, pos, routes)


@app.post(
    "/imports",
    response_model=CSVImportResponse,
    tags=["Ingestion"],
    summary="Validate and import operational CSV template",
)
async def upload_csv(
    template_type: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    _rl: None = Depends(enforce_rate_limit),
) -> dict[str, Any]:
    """Validate canonical SKUs, duplicates, formula injection, and snapshot freshness."""
    require_roles(
        actor,
        {"central_coordinator", "pharmacist", "procurement_manager"},
        "Current role cannot import inventory data.",
    )
    if file.filename and not file.filename.lower().endswith(".csv"):
        raise ValidationFailure("Uploaded file must have a .csv extension.")

    raw_bytes = await file.read()
    if len(raw_bytes) > settings.max_csv_bytes:
        raise HTTPException(status_code=413, detail="CSV file exceeds 5 MB limit.")
    try:
        raw = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationFailure("CSV file must be valid UTF-8 text.") from exc

    result = import_csv_data(db, template_type=template_type, raw_csv=raw)
    _BACKTEST_CACHE.clear()
    db.add(
        AuditEvent(
            entity_type="csv_import",
            entity_id=template_type,
            action="IMPORT_CSV",
            actor_role=actor.role,
            actor_facility=actor.facility,
            reason=f"Processed {result['rows_processed']} rows, errors={len(result['errors'])}",
        )
    )
    db.commit()
    return result


@app.patch("/medicines/{medicine_id}/criticality", tags=["Network"], summary="Update medicine clinical criticality")
def update_medicine_criticality(
    medicine_id: int,
    req: UpdateCriticalityRequest,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    _rl: None = Depends(enforce_rate_limit),
) -> dict[str, Any]:
    """Allow authorized clinical/pharmacy leads to set medicine criticality."""
    require_roles(
        actor,
        {"central_coordinator", "doctor"},
        "Only central_coordinator or doctor (clinical lead) can update medicine criticality.",
    )
    med = db.query(Medicine).filter(Medicine.id == medicine_id).first()
    if not med:
        raise NotFoundError("Medicine not found")
    old_crit = med.criticality
    med.criticality = req.criticality
    db.add(
        AuditEvent(
            entity_type="medicine",
            entity_id=str(med.id),
            action="UPDATE_CRITICALITY",
            actor_role=actor.role,
            actor_facility=actor.facility,
            reason=req.reason or f"Criticality changed from {old_crit} to {req.criticality}",
        )
    )
    db.commit()
    return {"id": med.id, "sku_code": med.sku_code, "criticality": med.criticality}


@app.post("/simulation/runs", tags=["Simulation"], summary="Run forecasting + FEFO simulation + rules")
def create_simulation_run(
    req: SimulationRunRequest,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    _rl: None = Depends(enforce_rate_limit),
) -> dict[str, Any]:
    """Execute a reproducible simulation run and generate transfer/procurement proposals."""
    require_roles(
        actor,
        {"central_coordinator", "procurement_manager"},
        "Only central_coordinator or procurement_manager demo roles may trigger simulation runs.",
    )
    return run_simulation_and_generate_proposals(
        db=db,
        scenario=req.scenario,
        horizon_days=req.horizon_days,
        stress_demand_multiplier=req.stress_demand_multiplier,
        supplier_delay_days=req.supplier_delay_days,
        actor_role=actor.role,
        actor_facility=actor.facility,
    )


@app.post("/demo/reset", tags=["Simulation"], summary="Reset demo database and re-seed scenarios")
def reset_demo(
    scenario: str = Query(default="worked_ending_1", pattern="^(worked_ending_1|worked_ending_2|network_forecast)$"),
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    _rl: None = Depends(enforce_rate_limit),
) -> dict[str, Any]:
    """Reset synthetic network and pre-seed all 3 demo scenarios."""
    require_roles(
        actor,
        {"central_coordinator", "procurement_manager"},
        "Only central_coordinator or procurement_manager demo roles may reset the demo.",
    )
    seed_database(db, reset=True)
    _BACKTEST_CACHE.clear()
    for sc in ("worked_ending_2", "network_forecast", "worked_ending_1"):
        if sc != scenario:
            run_simulation_and_generate_proposals(db, scenario=sc)
    res = run_simulation_and_generate_proposals(db, scenario=scenario)
    return {"reset": True, **res}


@app.get("/alerts", tags=["Proposals"], summary="List prioritized alerts and proposals")
def list_alerts(
    scenario: str | None = Query(default=None, pattern="^(worked_ending_1|worked_ending_2|network_forecast)$"),
    facility_code: str | None = Query(default=None, pattern="^[A-Z0-9-]+$"),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> dict[str, Any]:
    """List proposals scoped by role/facility and prioritized for clinical criticality."""
    q = (
        db.query(TransferProposal)
        .options(
            joinedload(TransferProposal.medicine),
            joinedload(TransferProposal.from_facility),
            joinedload(TransferProposal.to_facility),
            joinedload(TransferProposal.batch),
        )
        .order_by(TransferProposal.id.desc())
    )
    if scenario:
        q = q.filter(TransferProposal.scenario_name == scenario)
    proposals = q.all()

    if actor.role == "pharmacist" and actor.facility != "NETWORK":
        proposals = [
            p
            for p in proposals
            if (p.to_facility and p.to_facility.code == actor.facility)
            or (p.from_facility and p.from_facility.code == actor.facility)
        ]
    elif facility_code:
        proposals = [
            p
            for p in proposals
            if (p.to_facility and p.to_facility.code == facility_code)
            or (p.from_facility and p.from_facility.code == facility_code)
        ]

    crit_rank = {"critical": 0, "essential": 1, "standard": 2}
    proposals.sort(
        key=lambda p: (
            0 if p.action_type == "transfer" else 1,
            0 if (p.medicine and p.medicine.sku_code == "MED-X") else 1,
            crit_rank.get(p.criticality, 3),
            p.first_shortage_day or 999,
        )
    )
    total = len(proposals)
    sliced = proposals[offset : offset + limit]
    return {
        "is_simulated": True,
        "count": total,
        "limit": limit,
        "offset": offset,
        "alerts": [serialize_proposal(p) for p in sliced],
    }


@app.get("/proposals/{proposal_id}", tags=["Proposals"], summary="Get single proposal details")
def get_proposal(proposal_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Retrieve a single transfer or procurement proposal by ID."""
    prop = (
        db.query(TransferProposal)
        .options(
            joinedload(TransferProposal.medicine),
            joinedload(TransferProposal.from_facility),
            joinedload(TransferProposal.to_facility),
            joinedload(TransferProposal.batch),
        )
        .filter(TransferProposal.id == proposal_id)
        .first()
    )
    if not prop:
        raise NotFoundError("Proposal not found")
    return serialize_proposal(prop)


@app.post("/proposals/{proposal_id}/approve", tags=["Proposals"], summary="Approve and atomically reserve stock")
def api_approve_proposal(
    proposal_id: int,
    req: ApproveProposalRequest,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    _rl: None = Depends(enforce_rate_limit),
) -> dict[str, Any]:
    """Revalidate constraints and atomically reserve donor batch stock."""
    require_roles(
        actor,
        {"central_coordinator", "pharmacist", "procurement_manager"},
        "Current role cannot approve transfer/procurement proposals.",
    )
    prop = db.query(TransferProposal).filter(TransferProposal.id == proposal_id).first()
    if not prop:
        raise NotFoundError("Proposal not found")
    if actor.role == "pharmacist" and prop.from_facility and actor.facility != prop.from_facility.code:
        raise AuthorizationFailure(
            f"Pharmacist at {actor.facility} cannot approve donor stock release from {prop.from_facility.code}."
        )
    updated = approve_proposal(
        db=db,
        proposal_id=proposal_id,
        actor_role=actor.role,
        actor_facility=actor.facility,
        revised_qty=req.revised_qty,
        idempotency_key=req.idempotency_key,
        note=req.note,
    )
    return serialize_proposal(updated)


@app.post("/proposals/{proposal_id}/reject", tags=["Proposals"], summary="Reject proposal with audit reason")
def api_reject_proposal(
    proposal_id: int,
    req: RejectProposalRequest,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    _rl: None = Depends(enforce_rate_limit),
) -> dict[str, Any]:
    """Reject a proposal, release any reservation, and record the reason."""
    require_roles(
        actor,
        {"central_coordinator", "pharmacist", "procurement_manager"},
        "Current role cannot reject proposals.",
    )
    updated = reject_proposal(db, proposal_id, actor.role, actor.facility, req.reason)
    return serialize_proposal(updated)


@app.post("/proposals/{proposal_id}/dispatch", tags=["Proposals"], summary="Simulated dispatch (In Transit)")
def api_dispatch_proposal(
    proposal_id: int,
    req: LifecycleActionRequest,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    _rl: None = Depends(enforce_rate_limit),
) -> dict[str, Any]:
    """Deduct donor on-hand stock and mark transfer In Transit."""
    require_roles(
        actor,
        {"central_coordinator", "pharmacist", "procurement_manager"},
        "Current role cannot dispatch stock.",
    )
    prop = db.query(TransferProposal).filter(TransferProposal.id == proposal_id).first()
    if not prop:
        raise NotFoundError("Proposal not found")
    if actor.role == "pharmacist" and prop.from_facility and actor.facility != prop.from_facility.code:
        raise AuthorizationFailure("Only donor facility pharmacist or coordinator can dispatch.")
    updated = dispatch_proposal(db, proposal_id, actor.role, actor.facility, req.idempotency_key)
    return serialize_proposal(updated)


@app.post("/proposals/{proposal_id}/receive", tags=["Proposals"], summary="Confirm simulated receipt")
def api_receive_proposal(
    proposal_id: int,
    req: LifecycleActionRequest,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    _rl: None = Depends(enforce_rate_limit),
) -> dict[str, Any]:
    """Add transferred units to recipient inventory and mark Received."""
    require_roles(
        actor,
        {"central_coordinator", "pharmacist", "procurement_manager"},
        "Current role cannot receive stock.",
    )
    prop = db.query(TransferProposal).filter(TransferProposal.id == proposal_id).first()
    if not prop:
        raise NotFoundError("Proposal not found")
    if actor.role == "pharmacist" and prop.to_facility and actor.facility != prop.to_facility.code:
        raise AuthorizationFailure("Only recipient facility pharmacist or coordinator can confirm receipt.")
    updated = receive_proposal(db, proposal_id, actor.role, actor.facility, req.idempotency_key)
    return serialize_proposal(updated)


@app.post("/proposals/{proposal_id}/cancel", tags=["Proposals"], summary="Cancel proposal and release reserve")
def api_cancel_proposal(
    proposal_id: int,
    req: LifecycleActionRequest,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
    _rl: None = Depends(enforce_rate_limit),
) -> dict[str, Any]:
    """Cancel an un-dispatched proposal and release its donor stock reservation."""
    require_roles(
        actor,
        {"central_coordinator", "pharmacist", "procurement_manager"},
        "Current role cannot cancel proposals.",
    )
    updated = cancel_proposal(db, proposal_id, actor.role, actor.facility, req.note or "Cancelled by authorized staff")
    return serialize_proposal(updated)


@app.get("/evaluation/replay", tags=["Evaluation"], summary="Run 3-policy simulation replay")
def get_policy_replay(
    stress_demand_multiplier: float = Query(default=1.0, ge=0.5, le=2.5),
    supplier_delay_days: int = Query(default=0, ge=0, le=10),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Replay 3 policies against identical demand, opening stock, and disruptions."""
    med_x = db.query(Medicine).filter(Medicine.sku_code == "MED-X").first()
    fac_a = db.query(Facility).filter(Facility.code == "FAC-A").first()
    if not med_x or not fac_a:
        return {"is_simulated": True, "policies": []}

    scenario_items = [
        {
            "sku": "MED-X",
            "criticality": "critical",
            "batches": [SimBatch(batch_id=None, batch_code="A-01", quantity=5, reserved=0, expiry_day=60)],
            "daily_demand": [1.0, 1.0, 2.0, 2.0, 2.0, 2.0] + [2.0] * 24,
            "receipts": [SimReceipt(arrival_day=7, quantity=40, expiry_day=97, batch_code="PO-2026-X101")],
            "lead_time": 7,
            "reserve_units": 15,
            "pack_size": 2,
            "safe_transfer_qty": 6,
            "safe_transfer_eta": 1,
            "safe_transfer_expiry": 12,
            "safe_transfer_cost": 36.0,
            "safe_transfer_expiry_saved": 6,
            "donor_reserve": 60,
            "donor_base_min": 84,
        },
        {
            "sku": "MED-Y",
            "criticality": "essential",
            "batches": [SimBatch(batch_id=None, batch_code="YB-01", quantity=10, reserved=0, expiry_day=50)],
            "daily_demand": [2.0] * 30,
            "receipts": [SimReceipt(arrival_day=10, quantity=60, expiry_day=100, batch_code="PO-Y202")],
            "lead_time": 7,
            "reserve_units": 15,
            "pack_size": 10,
            "safe_transfer_qty": 10,
            "safe_transfer_eta": 1,
            "safe_transfer_expiry": 25,
            "safe_transfer_cost": 12.0,
            "safe_transfer_expiry_saved": 10,
            "donor_reserve": 20,
            "donor_base_min": 60,
        },
        {
            "sku": "MED-Z",
            "criticality": "critical",
            "batches": [SimBatch(batch_id=None, batch_code="ZB-01", quantity=15, reserved=0, expiry_day=45)],
            "daily_demand": [3.0] * 30,
            "receipts": [SimReceipt(arrival_day=9, quantity=50, expiry_day=99, batch_code="PO-Z303")],
            "lead_time": 7,
            "reserve_units": 15,
            "pack_size": 5,
            "safe_transfer_qty": 15,
            "safe_transfer_eta": 2,
            "safe_transfer_expiry": 18,
            "safe_transfer_cost": 48.0,
            "safe_transfer_expiry_saved": 15,
            "donor_reserve": 20,
            "donor_base_min": 80,
        },
    ]

    results = run_policy_replay(
        scenario_items=scenario_items,
        horizon_days=30,
        stress_demand_multiplier=stress_demand_multiplier,
        supplier_delay_days=supplier_delay_days,
    )
    return {
        "is_simulated": True,
        "note": "All improvements are simulated under identical opening stock, demand, and disruption assumptions.",
        "stress_demand_multiplier": stress_demand_multiplier,
        "supplier_delay_days": supplier_delay_days,
        "policies": [asdict(r) for r in results],
    }


@app.get("/evaluation/backtest", tags=["Evaluation"], summary="Rolling-origin forecast backtest")
def get_forecast_backtest(
    horizon_days: int = Query(default=7, ge=7, le=14),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compare trailing average, weekday baseline, and pooled GBM via rolling-origin validation."""
    row_count = db.query(DailyConsumption).count()
    cache_key = (horizon_days, row_count)
    if cache_key in _BACKTEST_CACHE:
        return _BACKTEST_CACHE[cache_key]

    df = _load_consumption_df(db)
    if df.empty:
        return {"is_simulated": True, "horizon_days": horizon_days, "models": []}
    metrics = rolling_origin_backtest(df, horizon_days=horizon_days)
    payload = {
        "is_simulated": True,
        "horizon_days": horizon_days,
        "models": [asdict(m) for m in metrics],
    }
    _BACKTEST_CACHE[cache_key] = payload
    return payload


@app.get("/audit", tags=["Audit"], summary="List immutable audit events")
def list_audit_events(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return paginated immutable audit log entries."""
    total = db.query(AuditEvent).count()
    events = db.query(AuditEvent).order_by(AuditEvent.id.desc()).offset(offset).limit(limit).all()
    return {
        "is_simulated": True,
        "count": total,
        "limit": limit,
        "offset": offset,
        "events": [serialize_audit_event(e) for e in events],
    }


@app.get("/exports/proposals.csv", tags=["Exports"], summary="Export proposals as CSV")
def export_proposals_csv(
    scenario: str | None = Query(default=None, pattern="^(worked_ending_1|worked_ending_2|network_forecast)$"),
    db: Session = Depends(get_db),
) -> Response:
    """Download transfer and procurement proposals as a UTF-8 CSV file."""
    q = db.query(TransferProposal).options(
        joinedload(TransferProposal.medicine),
        joinedload(TransferProposal.from_facility),
        joinedload(TransferProposal.to_facility),
        joinedload(TransferProposal.batch),
    )
    if scenario:
        q = q.filter(TransferProposal.scenario_name == scenario)
    rows = q.order_by(TransferProposal.id.desc()).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "proposal_code",
            "scenario",
            "medicine_sku",
            "criticality",
            "action_type",
            "from_facility",
            "to_facility",
            "batch_code",
            "proposed_qty",
            "eta_day",
            "first_shortage_day",
            "expiry_saved_units",
            "procurement_qty",
            "status",
        ]
    )
    for p in rows:
        writer.writerow(
            [
                p.proposal_code,
                p.scenario_name,
                p.medicine.sku_code if p.medicine else "",
                p.criticality,
                p.action_type,
                p.from_facility.code if p.from_facility else "",
                p.to_facility.code if p.to_facility else "",
                p.batch.batch_code if p.batch else "",
                p.proposed_qty,
                p.eta_day or "",
                p.first_shortage_day or "",
                p.expiry_saved_units,
                p.procurement_qty,
                p.status,
            ]
        )
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="proposals_export.csv"'},
    )


@app.get("/exports/audit.csv", tags=["Exports"], summary="Export immutable audit log as CSV")
def export_audit_csv(db: Session = Depends(get_db)) -> Response:
    """Download audit events as a UTF-8 CSV file."""
    events = db.query(AuditEvent).order_by(AuditEvent.id.desc()).limit(200).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["id", "created_at", "action", "entity_type", "entity_id", "actor_role", "actor_facility", "reason"]
    )
    for e in events:
        writer.writerow(
            [
                e.id,
                e.created_at.isoformat(),
                e.action,
                e.entity_type,
                e.entity_id,
                e.actor_role,
                e.actor_facility,
                e.reason,
            ]
        )
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="audit_export.csv"'},
    )


_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="spa")


class ApiPrefixMiddleware:
    """Strip '/api' prefix in production when FastAPI serves the built SPA."""

    def __init__(self, inner_app: Any) -> None:
        self.inner_app = inner_app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        """Rewrite `/api/*` paths to `/*` before FastAPI routing."""
        if scope["type"] == "http" and scope.get("path", "").startswith("/api/"):
            scope = dict(scope, path=scope["path"][4:])
        await self.inner_app(scope, receive, send)


asgi_app = ApiPrefixMiddleware(app)
