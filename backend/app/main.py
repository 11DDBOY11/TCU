import json
import os
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, Tuple
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session, joinedload

from .db import Base, SessionLocal, engine, get_db
from .engines.forecasting import rolling_origin_backtest
from .engines.simulator import SimBatch, SimReceipt, run_policy_replay
from .models import AuditEvent, Batch, DailyConsumption, Facility, Medicine, PurchaseOrder, Route, TransferProposal
from .schemas import (
    ApproveProposalRequest,
    CSVImportResponse,
    LifecycleActionRequest,
    RejectProposalRequest,
    SimulationRunRequest,
    UpdateCriticalityRequest,
)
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

Base.metadata.create_all(bind=engine)

_BACKTEST_CACHE: Dict[Tuple[int, int], dict] = {}
MAX_CSV_BYTES = 5 * 1024 * 1024  # 5 MB upload cap


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = SessionLocal()
    try:
        res = seed_database(db, reset=False)
        if res != "already_seeded" or db.query(TransferProposal).count() == 0:
            for sc in ("worked_ending_2", "network_forecast", "worked_ending_1"):
                run_simulation_and_generate_proposals(db, scenario=sc)
        # Pre-warm 7-day backtest cache so Evaluation tab loads instantly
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
    finally:
        db.close()
    yield


app = FastAPI(
    title="Last-Mile Pharmacy Operations Decision-Support MVP",
    version="1.0.0",
    description="Simulated multi-facility pharmacy stockout prediction, FEFO expiry intelligence, and safe redistribution workflow.",
    lifespan=lifespan,
)

cors_origins = [
    o.strip()
    for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
    if o.strip()
]
render_url = os.getenv("RENDER_EXTERNAL_URL")
if render_url:
    cors_origins.append(render_url.strip())

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "X-Demo-Role", "X-Demo-Facility"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Attach strict HTTP security headers to every response."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
    )
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, _exc: Exception):
    # Never leak internal stack traces or DB details to clients
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred. Please retry or contact an administrator."},
    )


def get_actor(
    x_demo_role: str = Header(default="central_coordinator"),
    x_demo_facility: str = Header(default="NETWORK"),
) -> dict:
    allowed_roles = {"central_coordinator", "pharmacist", "procurement_manager", "doctor", "viewer"}
    if x_demo_role not in allowed_roles:
        raise HTTPException(status_code=403, detail=f"Invalid demo role '{x_demo_role}'.")
    return {"role": x_demo_role, "facility": x_demo_facility}


def _require_simulation_role(actor: dict):
    if actor["role"] not in ("central_coordinator", "procurement_manager"):
        raise HTTPException(
            status_code=403,
            detail="Only central_coordinator or procurement_manager demo roles may trigger simulation runs.",
        )


@app.get("/health")
def health():
    """Health check endpoint."""
    return {"status": "ok", "simulated": True}


@app.get("/network/overview")
def network_overview(db: Session = Depends(get_db)):
    """Return full network inventory snapshot, routes, and expiring batches."""
    facilities = db.query(Facility).order_by(Facility.code).all()
    medicines = db.query(Medicine).order_by(Medicine.sku_code).all()
    batches = db.query(Batch).all()
    pos = db.query(PurchaseOrder).filter(PurchaseOrder.status == "confirmed").all()
    routes = db.query(Route).options(joinedload(Route.from_facility), joinedload(Route.to_facility)).all()
    return build_network_overview_payload(facilities, medicines, batches, pos, routes)


@app.post("/imports", response_model=CSVImportResponse)
async def upload_csv(
    template_type: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    actor: dict = Depends(get_actor),
):
    if actor["role"] in ("viewer", "doctor"):
        raise HTTPException(status_code=403, detail="Current role cannot import inventory data.")
    raw_bytes = await file.read()
    if len(raw_bytes) > MAX_CSV_BYTES:
        raise HTTPException(status_code=413, detail="CSV file exceeds 5 MB limit.")
    try:
        raw = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="CSV file must be valid UTF-8 text.")
    result = import_csv_data(db, template_type=template_type, raw_csv=raw)
    _BACKTEST_CACHE.clear()
    db.add(
        AuditEvent(
            entity_type="csv_import",
            entity_id=template_type,
            action="IMPORT_CSV",
            actor_role=actor["role"],
            actor_facility=actor["facility"],
            reason=f"Processed {result['rows_processed']} rows, errors={len(result['errors'])}",
        )
    )
    db.commit()
    return result


@app.patch("/medicines/{medicine_id}/criticality")
def update_medicine_criticality(
    medicine_id: int,
    req: UpdateCriticalityRequest,
    db: Session = Depends(get_db),
    actor: dict = Depends(get_actor),
):
    if actor["role"] not in ("central_coordinator", "doctor"):
        raise HTTPException(
            status_code=403,
            detail="Only central_coordinator or doctor (clinical lead) can update medicine criticality.",
        )
    med = db.query(Medicine).filter(Medicine.id == medicine_id).first()
    if not med:
        raise HTTPException(status_code=404, detail="Medicine not found")
    old_crit = med.criticality
    med.criticality = req.criticality
    db.add(
        AuditEvent(
            entity_type="medicine",
            entity_id=str(med.id),
            action="UPDATE_CRITICALITY",
            actor_role=actor["role"],
            actor_facility=actor["facility"],
            reason=req.reason or f"Criticality changed from {old_crit} to {req.criticality}",
        )
    )
    db.commit()
    return {"id": med.id, "sku_code": med.sku_code, "criticality": med.criticality}


@app.post("/simulation/runs")
def create_simulation_run(
    req: SimulationRunRequest,
    db: Session = Depends(get_db),
    actor: dict = Depends(get_actor),
):
    _require_simulation_role(actor)
    return run_simulation_and_generate_proposals(
        db=db,
        scenario=req.scenario,
        horizon_days=req.horizon_days,
        stress_demand_multiplier=req.stress_demand_multiplier,
        supplier_delay_days=req.supplier_delay_days,
        actor_role=actor["role"],
        actor_facility=actor["facility"],
    )


@app.post("/demo/reset")
def reset_demo(
    scenario: str = Query(default="worked_ending_1"),
    db: Session = Depends(get_db),
    actor: dict = Depends(get_actor),
):
    _require_simulation_role(actor)
    seed_database(db, reset=True)
    for sc in ("worked_ending_2", "network_forecast", "worked_ending_1"):
        if sc != scenario:
            run_simulation_and_generate_proposals(db, scenario=sc)
    res = run_simulation_and_generate_proposals(db, scenario=scenario)
    return {"reset": True, **res}


@app.get("/alerts")
def list_alerts(
    scenario: Optional[str] = Query(default=None, pattern="^(worked_ending_1|worked_ending_2|network_forecast)$"),
    facility_code: Optional[str] = Query(default=None, pattern="^[A-Z0-9-]+$"),
    db: Session = Depends(get_db),
    actor: dict = Depends(get_actor),
):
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

    # Facility permission scoping: pharmacists see proposals where their facility is donor or recipient
    if actor["role"] == "pharmacist" and actor["facility"] != "NETWORK":
        proposals = [
            p
            for p in proposals
            if (p.to_facility and p.to_facility.code == actor["facility"])
            or (p.from_facility and p.from_facility.code == actor["facility"])
        ]
    elif facility_code:
        proposals = [
            p
            for p in proposals
            if (p.to_facility and p.to_facility.code == facility_code)
            or (p.from_facility and p.from_facility.code == facility_code)
        ]

    # Prioritize actionable transfers & critical MED-X hero scenario at the top
    crit_rank = {"critical": 0, "essential": 1, "standard": 2}
    proposals.sort(
        key=lambda p: (
            0 if p.action_type == "transfer" else 1,
            0 if (p.medicine and p.medicine.sku_code == "MED-X") else 1,
            crit_rank.get(p.criticality, 3),
            p.first_shortage_day or 999,
        )
    )

    return {
        "is_simulated": True,
        "count": len(proposals),
        "alerts": [serialize_proposal(p) for p in proposals],
    }


@app.get("/proposals/{proposal_id}")
def get_proposal(proposal_id: int, db: Session = Depends(get_db)):
    prop = db.query(TransferProposal).filter(TransferProposal.id == proposal_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Proposal not found")
    return serialize_proposal(prop)


@app.post("/proposals/{proposal_id}/approve")
def api_approve_proposal(
    proposal_id: int,
    req: ApproveProposalRequest,
    db: Session = Depends(get_db),
    actor: dict = Depends(get_actor),
):
    if actor["role"] in ("viewer", "doctor"):
        raise HTTPException(status_code=403, detail="Current role cannot approve transfer/procurement proposals.")
    prop = db.query(TransferProposal).filter(TransferProposal.id == proposal_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if actor["role"] == "pharmacist" and prop.from_facility and actor["facility"] != prop.from_facility.code:
        raise HTTPException(
            status_code=403,
            detail=f"Pharmacist at {actor['facility']} cannot approve donor stock release from {prop.from_facility.code}.",
        )
    updated = approve_proposal(
        db=db,
        proposal_id=proposal_id,
        actor_role=actor["role"],
        actor_facility=actor["facility"],
        revised_qty=req.revised_qty,
        idempotency_key=req.idempotency_key,
        note=req.note,
    )
    return serialize_proposal(updated)


@app.post("/proposals/{proposal_id}/reject")
def api_reject_proposal(
    proposal_id: int,
    req: RejectProposalRequest,
    db: Session = Depends(get_db),
    actor: dict = Depends(get_actor),
):
    if actor["role"] in ("viewer", "doctor"):
        raise HTTPException(status_code=403, detail="Current role cannot reject proposals.")
    updated = reject_proposal(
        db=db,
        proposal_id=proposal_id,
        actor_role=actor["role"],
        actor_facility=actor["facility"],
        reason=req.reason,
    )
    return serialize_proposal(updated)


@app.post("/proposals/{proposal_id}/dispatch")
def api_dispatch_proposal(
    proposal_id: int,
    req: LifecycleActionRequest,
    db: Session = Depends(get_db),
    actor: dict = Depends(get_actor),
):
    if actor["role"] in ("viewer", "doctor"):
        raise HTTPException(status_code=403, detail="Current role cannot dispatch stock.")
    prop = db.query(TransferProposal).filter(TransferProposal.id == proposal_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if actor["role"] == "pharmacist" and prop.from_facility and actor["facility"] != prop.from_facility.code:
        raise HTTPException(status_code=403, detail="Only donor facility pharmacist or coordinator can dispatch.")
    updated = dispatch_proposal(
        db=db,
        proposal_id=proposal_id,
        actor_role=actor["role"],
        actor_facility=actor["facility"],
        idempotency_key=req.idempotency_key,
    )
    return serialize_proposal(updated)


@app.post("/proposals/{proposal_id}/receive")
def api_receive_proposal(
    proposal_id: int,
    req: LifecycleActionRequest,
    db: Session = Depends(get_db),
    actor: dict = Depends(get_actor),
):
    if actor["role"] in ("viewer", "doctor"):
        raise HTTPException(status_code=403, detail="Current role cannot receive stock.")
    prop = db.query(TransferProposal).filter(TransferProposal.id == proposal_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Proposal not found")
    if actor["role"] == "pharmacist" and prop.to_facility and actor["facility"] != prop.to_facility.code:
        raise HTTPException(status_code=403, detail="Only recipient facility pharmacist or coordinator can confirm receipt.")
    updated = receive_proposal(
        db=db,
        proposal_id=proposal_id,
        actor_role=actor["role"],
        actor_facility=actor["facility"],
        idempotency_key=req.idempotency_key,
    )
    return serialize_proposal(updated)


@app.post("/proposals/{proposal_id}/cancel")
def api_cancel_proposal(
    proposal_id: int,
    req: LifecycleActionRequest,
    db: Session = Depends(get_db),
    actor: dict = Depends(get_actor),
):
    if actor["role"] in ("viewer", "doctor"):
        raise HTTPException(status_code=403, detail="Current role cannot cancel proposals.")
    updated = cancel_proposal(
        db=db,
        proposal_id=proposal_id,
        actor_role=actor["role"],
        actor_facility=actor["facility"],
        reason=req.note or "Cancelled by authorized staff",
    )
    return serialize_proposal(updated)


@app.get("/evaluation/replay")
def get_policy_replay(
    stress_demand_multiplier: float = Query(default=1.0, ge=0.5, le=2.5),
    supplier_delay_days: int = Query(default=0, ge=0, le=10),
    db: Session = Depends(get_db),
):
    """Replay 3 policies against the same simulated demand, opening stock, and disruptions."""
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


@app.get("/evaluation/backtest")
def get_forecast_backtest(
    horizon_days: int = Query(default=7, ge=7, le=14),
    db: Session = Depends(get_db),
):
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


@app.get("/audit")
def list_audit_events(limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)):
    events = db.query(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit).all()
    return {
        "is_simulated": True,
        "events": [serialize_audit_event(e) for e in events],
    }


_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="spa")


class ApiPrefixMiddleware:
    """Strip '/api' prefix in production when FastAPI serves the built SPA."""

    def __init__(self, inner_app):
        self.inner_app = inner_app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path", "").startswith("/api/"):
            scope = dict(scope, path=scope["path"][4:])
        await self.inner_app(scope, receive, send)


asgi_app = ApiPrefixMiddleware(app)

