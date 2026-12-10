from datetime import UTC, datetime, timedelta

from conftest import TestingSessionLocal, test_engine
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import event

from app.db import db_session
from app.engines.simulator import SimBatch, SimReceipt, simulate_facility_medicine
from app.logging_config import JsonFormatter
from app.main import app
from app.security import InMemoryRateLimiter, create_demo_token, decode_demo_token
from app.services.csv_importer import import_csv_data, sanitize_csv_cell


@given(
    q1=st.integers(min_value=0, max_value=100),
    q2=st.integers(min_value=0, max_value=100),
    demand=st.lists(st.integers(min_value=0, max_value=15), min_size=5, max_size=14),
    receipt_qty=st.integers(min_value=0, max_value=50),
)
@settings(max_examples=30, deadline=None)
def test_property_fefo_conservation_and_non_negative(q1: int, q2: int, demand: list[int], receipt_qty: int) -> None:
    """Property: stock never negative and units conserved."""
    batches = [
        SimBatch(batch_id=1, batch_code="B-EARLY", quantity=q1, reserved=0, expiry_day=4),
        SimBatch(batch_id=2, batch_code="B-LATE", quantity=q2, reserved=0, expiry_day=30),
    ]
    receipts = [SimReceipt(arrival_day=3, quantity=receipt_qty, expiry_day=40, batch_code="PO-PROP")]
    sim = simulate_facility_medicine(
        batches=batches,
        daily_demand=[float(d) for d in demand],
        receipts=receipts,
        horizon_days=len(demand),
    )

    opening = q1 + q2
    total_rec = sum(d.receipts for d in sim.timeline)
    total_disp = sum(int(round(d.dispensed)) for d in sim.timeline)
    total_exp = sum(d.expired for d in sim.timeline)
    ending = sim.timeline[-1].ending_stock

    assert all(d.ending_stock >= 0 for d in sim.timeline)
    assert opening + total_rec - total_disp - total_exp == ending


@given(raw=st.text(max_size=40))
@settings(max_examples=30, deadline=None)
def test_property_csv_formula_sanitization(raw: str) -> None:
    """Property: sanitized CSV cells never start with spreadsheet formula triggers."""
    cleaned = sanitize_csv_cell(raw)
    if cleaned:
        assert cleaned[0] not in ("=", "+", "-", "@", "\t", "\r")


def test_jwt_demo_login_and_auth_failures() -> None:
    client = TestClient(app)
    r_login = client.post("/auth/demo-login", json={"role": "pharmacist", "facility": "FAC-B"})
    assert r_login.status_code == 200
    token = r_login.json()["access_token"]
    actor = decode_demo_token(token)
    assert actor.role == "pharmacist"
    assert actor.facility == "FAC-B"

    # Tampered token rejected
    r_bad = client.get("/alerts", headers={"Authorization": "Bearer invalid.jwt.token"})
    assert r_bad.status_code == 403
    assert r_bad.json()["error"]["code"] == "FORBIDDEN"

    # Valid Bearer token works
    r_ok = client.get("/alerts?limit=5&offset=0", headers={"Authorization": f"Bearer {token}"})
    assert r_ok.status_code == 200
    assert r_ok.headers.get("content-security-policy")
    assert r_ok.headers.get("x-request-id")

    # Invalid role rejected
    assert client.post("/auth/demo-login", json={"role": "admin", "facility": "NETWORK"}).status_code == 422
    tok, ttl = create_demo_token("doctor", "FAC-A")
    assert ttl > 0
    assert decode_demo_token(tok).role == "doctor"


def test_rate_limiter_and_json_logger() -> None:
    limiter = InMemoryRateLimiter(max_requests_per_minute=2)
    limiter.check("1.2.3.4")
    limiter.check("1.2.3.4")
    try:
        limiter.check("1.2.3.4")
        raise AssertionError("Expected RateLimitExceeded")
    except Exception as exc:
        assert "Rate limit" in str(exc)
    limiter.reset()

    import logging

    fmt = JsonFormatter()
    rec = logging.LogRecord("tcu", logging.INFO, "", 1, "hello", (), None)
    assert '"hello"' in fmt.format(rec)


def test_query_count_bounded_no_n_plus_one() -> None:
    """Verify /network/overview and /alerts execute bounded SQL queries (no N+1)."""
    client = TestClient(app)
    queries: list[str] = []

    def _count_queries(_conn, _cursor, statement, _params, _context, _executemany):
        queries.append(statement)

    event.listen(test_engine, "before_cursor_execute", _count_queries)
    try:
        queries.clear()
        assert client.get("/network/overview").status_code == 200
        assert len(queries) <= 8

        queries.clear()
        assert client.get("/alerts?scenario=worked_ending_1").status_code == 200
        assert len(queries) <= 8
    finally:
        event.remove(test_engine, "before_cursor_execute", _count_queries)


def test_exports_reject_reset_and_audit_endpoints() -> None:
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert (
        client.post("/demo/reset?scenario=worked_ending_1", headers={"X-Demo-Role": "central_coordinator"}).status_code
        == 200
    )

    alerts = client.get("/alerts?scenario=worked_ending_1&limit=5&offset=0").json()["alerts"]
    pid = alerts[0]["id"]
    assert client.get(f"/proposals/{pid}").status_code == 200
    assert client.get("/proposals/999999").status_code == 404

    # Reject flow
    r_rej = client.post(
        f"/proposals/{pid}/reject",
        json={"reason": "Insufficient staff"},
        headers={"X-Demo-Role": "central_coordinator"},
    )
    assert r_rej.status_code == 200
    assert r_rej.json()["status"] == "Rejected"

    assert client.get("/audit?limit=10&offset=0").status_code == 200
    assert client.get("/exports/proposals.csv?scenario=worked_ending_1").status_code == 200
    assert client.get("/exports/audit.csv").status_code == 200


def test_csv_importer_edge_cases_and_db_session() -> None:
    client = TestClient(app)
    # Non-.csv upload rejected
    r_ext = client.post(
        "/imports",
        data={"template_type": "batches"},
        files={"file": ("evil.txt", b"a,b\n1,2\n", "text/plain")},
        headers={"X-Demo-Role": "central_coordinator", "X-Demo-Facility": "NETWORK"},
    )
    assert r_ext.status_code == 400

    db = TestingSessionLocal()
    assert import_csv_data(db, "unknown", "")["errors"]
    assert import_csv_data(db, "batches", "")["errors"]
    assert import_csv_data(db, "batches", "bad_col\n1\n")["errors"]

    stale_ts = (datetime.now(UTC) - timedelta(hours=48)).isoformat()
    stale_csv = (
        "batch_code,facility_code,medicine_identity,strength,dosage_form,normalized_unit,quantity_on_hand,expiry_date,status,storage_type,snapshot_timestamp\n"
        f"B-17,FAC-B,Amoxicillin-Clavulanate,625mg,Tablet,tablet,20,2027-06-01,active,ambient,{stale_ts}\n"
    )
    res_stale = import_csv_data(db, "batches", stale_csv)
    assert res_stale["rows_updated"] == 1
    assert res_stale["snapshot_fresh"] is False

    bad_batches = (
        "batch_code,facility_code,medicine_identity,strength,dosage_form,normalized_unit,quantity_on_hand,expiry_date,status,storage_type\n"
        ",FAC-A,Amoxicillin-Clavulanate,625mg,Tablet,tablet,10,2027-01-01,active,ambient\n"
        "X1,FAC-A,Amoxicillin-Clavulanate,625mg,Tablet,tablet,-5,2027-01-01,active,ambient\n"
        "X2,FAC-A,Amoxicillin-Clavulanate,625mg,Tablet,tablet,5,not-a-date,active,ambient\n"
        "X3,NO-FAC,Amoxicillin-Clavulanate,625mg,Tablet,tablet,5,2027-01-01,active,ambient\n"
        "X4,FAC-A,UnknownMed,10mg,Tablet,tablet,5,2027-01-01,active,ambient\n"
    )
    res_bad = import_csv_data(db, "batches", bad_batches)
    assert len(res_bad["errors"]) == 5
    db.close()

    with db_session() as s:
        assert s is not None
