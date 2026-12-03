"""MCP server: lets any MCP client (Antigravity, Gemini CLI, Claude Desktop...) operate
the blood dispatcher, e.g. "show active requests" or "send another wave for #12".

It is a thin layer over app/services.py, so the same safety rules apply.

Two ways to use it:
  * Deployed: it is mounted inside the FastAPI app at  <BASE_API_URL>/mcp  (streamable HTTP)
  * Local:    uv run python -m app.mcp_server            (stdio)
"""
from typing import Optional

from mcp.server.fastmcp import FastMCP

from app import services
from app.database import SessionLocal
from app.models import BloodRequest
from app.time_utils import parse_user_datetime

# host="0.0.0.0" turns off localhost-only Host checks (needed behind Cloud Run).
# The HTTP endpoint is protected by MCP_API_KEY in fast_api_app.py instead.
mcp = FastMCP("bloodlink-ai", host="0.0.0.0", stateless_http=True, streamable_http_path="/")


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


if __name__ == "__main__":
    mcp.run()  # stdio transport
