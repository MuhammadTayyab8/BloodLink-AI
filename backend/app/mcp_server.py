"""MCP server: lets any MCP client (Antigravity, Gemini CLI, Claude Desktop...) operate
the blood dispatcher, e.g. "show active requests" or "send another wave for #12".

It is a thin layer over app/services.py, so the same safety rules apply.

Two ways to use it:
  * Deployed: it is mounted inside the FastAPI app at  <BASE_API_URL>/mcp  (streamable HTTP)
  * Local:    uv run python -m app.mcp_server            (stdio)
"""
import re
from typing import Optional

from mcp.server.fastmcp import FastMCP

from app import services
from app.database import SessionLocal
from app.time_utils import parse_user_datetime

from datetime import datetime
from sqlalchemy import func
from app.models import AILog, BloodRequest, Donor, DonorCreate, DonorOutreach, OutreachWave


# host="0.0.0.0" turns off localhost-only Host checks (needed behind Cloud Run).
# The HTTP endpoint is protected by MCP_API_KEY in fast_api_app.py instead.
mcp = FastMCP("bloodlink-ai", host="0.0.0.0", stateless_http=True, streamable_http_path="/")


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _valid_email(email: str) -> bool:
    return bool(email and _EMAIL_RE.match(email.strip()))


@mcp.tool()
def search_donors(blood_group: str, location: str, limit: int = 10) -> dict:
    """Eligible, compatible donors near a hospital/area in Karachi, nearest first.

    Args:
        blood_group: Blood group the patient needs, e.g. 'O-'.
        location: Hospital or area, e.g. 'Indus Hospital'.
        limit: Max donors to return.
    """
    db = SessionLocal()
    try:
        donors = services.find_donors(db, blood_group, location)
        return {"total_eligible": len(donors), "donors": donors[:limit]}
    finally:
        db.close()


@mcp.tool()
def list_active_requests() -> list[dict]:
    """All requests that are still being worked on (Screening, Under Review, Active)."""
    db = SessionLocal()
    try:
        rows = (db.query(BloodRequest)
                .filter(BloodRequest.status.in_(["Screening", "Under Review", "Active"]))
                .order_by(BloodRequest.created_at.desc()).all())
        return [{"id": r.id, "summary": services.describe_request_for_requester(db, r)} for r in rows]
    finally:
        db.close()


@mcp.tool()
def get_request(request_id: int) -> dict:
    """Full live snapshot of one request: waves, every donor's reply, remaining donor pool, AI decisions."""
    db = SessionLocal()
    try:
        request = db.query(BloodRequest).get(request_id)
        return services.request_snapshot(db, request) if request else {"error": "not found"}
    finally:
        db.close()


@mcp.tool()
def create_blood_request(requester_email: str, blood_group: str, hospital: str, units: int, urgency: str,
                         needed_by: str = "", notes: str = "", patient_id: str = "") -> dict:
    """Create a blood request. It is screened automatically, then donors are contacted.

    Args:
        requester_email: Where updates are sent.
        blood_group: O-, O+, A-, A+, B-, B+, AB- or AB+.
        hospital: Hospital name.
        units: 1-10.
        urgency: Critical, High, Medium or Low.
        needed_by: ISO time in Pakistan time, e.g. 2026-11-26T17:00 (optional).
        notes: Medical notes (optional).
        patient_id: Patient name/ID (optional).
    """
    from app.agents import start_request_async  # imported here to keep the MCP server light at startup

    db = SessionLocal()
    try:
        request = services.create_request(
            db, patient_id=patient_id, hospital=hospital, blood_group=blood_group, units=units, urgency=urgency,
            requester_email=requester_email, needed_by=parse_user_datetime(needed_by), notes=notes, source="mcp",
        )
        start_request_async(request.id)
        return {"status": "success", "request_id": request.id}
    except ValueError as e:
        return {"status": "error", "message": str(e)}
    finally:
        db.close()


@mcp.tool()
def send_outreach_wave(request_id: int, size: Optional[int] = None, reason: str = "Requested via MCP") -> dict:
    """Contact the next nearest donors for a request (never re-contacts anyone).

    Args:
        request_id: The request.
        size: Number of donors (default: units still needed x wave multiplier, max 20).
        reason: Why, for the audit log.
    """
    return services.launch_wave(request_id, size=size, reason=reason, by="MCP operator")


@mcp.tool()
def escalate_request(request_id: int, reason: str) -> dict:
    """Mark a request Critical, alert operators and email the requester.

    Args:
        request_id: The request.
        reason: Why.
    """
    db = SessionLocal()
    try:
        request = db.query(BloodRequest).get(request_id)
        if not request:
            return {"error": "not found"}
        return {"escalated": services.escalate(db, request, reason, "MCP operator")}
    finally:
        db.close()


def _row(obj) -> dict:
    """Any SQLAlchemy row -> plain JSON-safe dict (no need to know the fields)."""
    out = {}
    for c in obj.__table__.columns:
        v = getattr(obj, c.name)
        out[c.name] = v.isoformat() if isinstance(v, datetime) else v
    return out


# ---------------- Donors ----------------

@mcp.tool()
def create_donor(name: str, blood_group: str, location: str, phone: str, email: str) -> dict:
    """Register a new donor. All fields are required.

    Args:
        name: Donor full name.
        blood_group: O-, O+, A-, A+, B-, B+, AB- or AB+.
        location: Area in Karachi, e.g. 'Gulshan-e-Iqbal'.
        phone: WhatsApp number, e.g. 03001234567.
        email: Donor email (required), e.g. ali@example.com.
    """
    if not _valid_email(email):
        return {"status": "error", "message": "A valid email is required."}

    db = SessionLocal()
    try:
        # NOTE: adjust field names to match your DonorCreate model
        data = DonorCreate(name=name, blood_group=blood_group, location=location,
                           phone=phone, email=email.strip())
        donor = Donor(**data.model_dump())
        db.add(donor)
        db.commit()
        db.refresh(donor)
        return {"status": "success", "donor": _row(donor)}
    except Exception as e:
        db.rollback()
        return {"status": "error", "message": str(e)}
    finally:
        db.close()


@mcp.tool()
def update_donor(donor_id: int, email: str, name: str = "", blood_group: str = "",
                 location: str = "", phone: str = "") -> dict:
    """Update a donor. Email is required; other fields are changed only if passed.

    Args:
        donor_id: The donor to update.
        email: Donor email (required), e.g. ali@example.com.
        name: New name (optional).
        blood_group: New blood group (optional).
        location: New area (optional).
        phone: New WhatsApp number (optional).
    """
    if not _valid_email(email):
        return {"status": "error", "message": "A valid email is required."}

    db = SessionLocal()
    try:
        donor = db.query(Donor).get(donor_id)
        if not donor:
            return {"status": "error", "message": "donor not found"}
        changes = {"name": name, "blood_group": blood_group, "location": location,
                   "phone": phone, "email": email.strip()}
        for field, value in changes.items():
            if value and hasattr(donor, field):
                setattr(donor, field, value)
        db.commit()
        return {"status": "success", "donor": _row(donor)}
    except Exception as e:
        db.rollback()
        return {"status": "error", "message": str(e)}
    finally:
        db.close()


@mcp.tool()
def get_donor(donor_id: int) -> dict:
    """One donor's profile plus how many times we contacted them."""
    db = SessionLocal()
    try:
        donor = db.query(Donor).get(donor_id)
        if not donor:
            return {"error": "not found"}
        contacted = db.query(func.count(DonorOutreach.id)).filter(
            DonorOutreach.donor_id == donor_id).scalar()
        return {"donor": _row(donor), "times_contacted": contacted}
    finally:
        db.close()


@mcp.tool()
def list_donors(blood_group: str = "", limit: int = 20) -> dict:
    """List registered donors, optionally filtered by blood group (e.g. 'O-')."""
    db = SessionLocal()
    try:
        q = db.query(Donor)
        if blood_group:
            q = q.filter(Donor.blood_group == blood_group)
        total = q.count()
        rows = q.order_by(Donor.id.desc()).limit(limit).all()
        return {"total": total, "donors": [_row(d) for d in rows]}
    finally:
        db.close()


# ---------------- Requests ----------------

@mcp.tool()
def list_requests(status: str = "", limit: int = 20) -> list[dict]:
    """All requests (any status). Optional status filter: Screening, Under Review, Active, Fulfilled..."""
    db = SessionLocal()
    try:
        q = db.query(BloodRequest)
        if status:
            q = q.filter(BloodRequest.status == status)
        return [_row(r) for r in q.order_by(BloodRequest.created_at.desc()).limit(limit).all()]
    finally:
        db.close()


@mcp.tool()
def list_waves(request_id: int) -> list[dict]:
    """Every outreach wave sent for a request, with the donors contacted in each."""
    db = SessionLocal()
    try:
        waves = db.query(OutreachWave).filter(OutreachWave.request_id == request_id).all()
        return [_row(w) for w in waves]
    finally:
        db.close()


# ---------------- Monitoring ----------------

@mcp.tool()
def dashboard_stats() -> dict:
    """Quick overview: requests per status and total donors."""
    db = SessionLocal()
    try:
        by_status = dict(db.query(BloodRequest.status, func.count(BloodRequest.id))
                         .group_by(BloodRequest.status).all())
        return {
            "requests_by_status": by_status,
            "total_requests": sum(by_status.values()),
            "total_donors": db.query(func.count(Donor.id)).scalar(),
        }
    finally:
        db.close()


@mcp.tool()
def recent_ai_activity(limit: int = 15) -> list[dict]:
    """Latest AI decisions/audit log entries (what the agent did and why)."""
    db = SessionLocal()
    try:
        return [_row(r) for r in db.query(AILog).order_by(AILog.id.desc()).limit(limit).all()]
    finally:
        db.close()


if __name__ == "__main__":
    mcp.run()  # stdio transport
