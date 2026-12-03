"""REST API + webhooks. Run with:  uv run uvicorn app.fast_api_app:app --reload

Sections:
  1. Dashboard        2. Requests        3. Donors          4. Settings
  5. Activity feeds   6. Requester chat  7. Email links     8. Donor reply page
  9. WhatsApp webhook 10. Monitor / health / MCP
"""
import asyncio
import threading
from contextlib import asynccontextmanager
from datetime import timedelta
from html import escape
from typing import Optional
from uuid import uuid4

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import agents, config, services, whatsapp
from app.auth import create_access_token, require_admin, verify_admin_credentials
from app.database import SessionLocal, get_db, init_db
from app.email_utils import MOCK_EMAIL_INBOX, verify_link
from app.llm import AllProvidersFailed
from app.mcp_server import mcp
from app.models import (
    AILog, BloodRequest, BloodRequestCreate, ChatMessageRequest, Donor, DonorCreate, DonorOutreach,
    DonorResponse, DonorUpdate, Message, OutreachWave, SettingsUpdate, SystemNotification,
    get_coordinates_for_location,
)
from app.scheduler import run_monitor_tick, start_monitor, stop_monitor
from app.time_utils import format_pkt, parse_user_datetime, to_pkt, utcnow
import hmac
from urllib.parse import parse_qs



mcp_http_app = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    start_monitor()
    async with mcp.session_manager.run():
        yield
    stop_monitor()


app = FastAPI(title="BloodLink AI Blood Dispatcher API", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def _iso(dt):
    """Stored UTC -> ISO string with 'Z' so browsers show the right local time."""
    return dt.isoformat() + "Z" if dt else None


def _get_request_or_404(db: Session, request_id: int) -> BloodRequest:
    request = db.query(BloodRequest).get(request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Request not found")
    return request


# ============================== 0. Authentication ==============================

class LoginRequest(BaseModel):
    email: str
    password: str


@app.post("/api/auth/login")
def login(body: LoginRequest):
    if not verify_admin_credentials(body.email, body.password):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token, expires_at = create_access_token(body.email.strip())
    return {"access_token": token, "token_type": "bearer", "email": body.email.strip(), "expires_at": expires_at}


@app.get("/api/auth/me")
def auth_me(admin_email: str = Depends(require_admin)):
    return {"email": admin_email}


# ============================== 1. Dashboard ==============================

@app.get("/api/dashboard")
def get_dashboard_data(db: Session = Depends(get_db), _: str = Depends(require_admin)):
    all_requests = db.query(BloodRequest).all()
    outreaches = db.query(DonorOutreach).all()
    count = lambda status: sum(r.status == status for r in all_requests)  # noqa: E731
    replies = lambda status: sum(o.status == status for o in outreaches)  # noqa: E731

    total, fulfilled = len(all_requests), count("Fulfilled")
    responded = replies("Accepted") + replies("Declined") + replies("Maybe")
    today = to_pkt(utcnow()).date()

    def avg_minutes(deltas):
        mins = [d.total_seconds() / 60 for d in deltas if d.total_seconds() >= 0]
        return f"{sum(mins) / len(mins):.1f} Min" if mins else "—"

    trends = []
    for i in range(6, -1, -1):
        day = today - timedelta(days=i)
        trends.append({"date": day.strftime("%b %d"),
                       "requests": sum(to_pkt(r.created_at).date() == day for r in all_requests)})

    demand: dict[str, int] = {}
    hospitals: dict[str, int] = {}
    for r in all_requests:
        demand[r.blood_group] = demand.get(r.blood_group, 0) + r.units_required
        hospitals[r.hospital] = hospitals.get(r.hospital, 0) + 1
    agent_perf = db.query(AILog.agent_name, func.count(AILog.id)).group_by(AILog.agent_name).all()

    return {
        "kpis": {
            "active_requests": count("Active"),
            "confirmed_donors": replies("Accepted"),
            "success_rate": f"{round(fulfilled / total * 100, 1) if total else 100.0}%",
            "average_match_time": avg_minutes([min(w.launched_at for w in r.waves) - r.created_at
                                               for r in all_requests if r.waves]),
            "units_secured_today": sum(r.units_confirmed for r in all_requests
                                       if to_pkt(r.created_at).date() == today),
            "total_donors_contacted": len(outreaches),
            "response_rate": f"{round(responded / len(outreaches) * 100, 1) if outreaches else 0.0}%",
            "pending_responses": replies("Pending"),
            "average_fulfillment_time": avg_minutes([r.fulfilled_at - r.created_at
                                                     for r in all_requests if r.fulfilled_at]),
            "under_review": count("Under Review"),
        },
        "active_emergency_requests": [
            {"id": r.id, "urgency": r.urgency, "blood_group": r.blood_group, "hospital": r.hospital,
             "units_required": r.units_required, "units_confirmed": r.units_confirmed, "needed_by": _iso(r.needed_by)}
            for r in all_requests if r.status == "Active" and r.urgency in ("Critical", "High")
        ],
        "analytics": {
            "request_trends": trends,
            "blood_group_demand": [{"blood_group": g, "units": u} for g, u in demand.items()],
            "donor_response_rate": {"Accepted": replies("Accepted"), "Declined": replies("Declined"),
                                    "Maybe": replies("Maybe"), "Pending": replies("Pending")},
            "fulfillment_rate": {s: count(s) for s in ("Fulfilled", "Active", "Under Review", "Canceled", "Expired")},
            "hospital_distribution": [{"hospital": h, "count": c} for h, c in hospitals.items()],
            "ai_agent_performance": [{"agent_name": n, "count": c} for n, c in agent_perf],
        },
    }


# ============================== 2. Requests ==============================

def _request_dict(r: BloodRequest) -> dict:
    return {
        "id": r.id, "patient_id": r.patient_id, "hospital": r.hospital, "blood_group": r.blood_group,
        "units_required": r.units_required, "units_confirmed": r.units_confirmed, "urgency": r.urgency,
        "status": r.status, "notes": r.notes, "source": r.source, "slip_summary": r.slip_summary,
        "requester_email": r.requester_email, "requester_phone": r.requester_phone,
        "screening_verdict": r.screening_verdict, "screening_reason": r.screening_reason,
        "created_at": _iso(r.created_at), "needed_by": _iso(r.needed_by), "fulfilled_at": _iso(r.fulfilled_at),
        "escalated_at": _iso(r.escalated_at), "next_review_at": _iso(r.next_review_at),
    }


def _message_dict(m: Message) -> dict:
    return {"id": m.id, "channel": m.channel, "direction": m.direction, "contact": m.contact,
            "donor_id": m.donor_id, "request_id": m.request_id, "text": m.text, "status": m.status,
            "error": m.error, "created_at": _iso(m.created_at)}


@app.post("/api/requests")
def create_request(body: BloodRequestCreate, email: Optional[str] = Query(None), db: Session = Depends(get_db)):
    try:
        request = services.create_request(
            db, patient_id=body.patient_id, hospital=body.hospital, blood_group=body.blood_group,
            units=body.units_required, urgency=body.urgency, requester_email=email,
            requester_phone=body.requester_phone, needed_by=parse_user_datetime(body.needed_by),
            notes=body.notes, source="form",
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    agents.start_request_async(request.id)   # Screening Agent, then first wave
    return _request_dict(request)


@app.get("/api/requests")
def list_requests(hospital: Optional[str] = None, status: Optional[str] = None,
                  blood_group: Optional[str] = None, db: Session = Depends(get_db),
                  _: str = Depends(require_admin)):
    q = db.query(BloodRequest)
    if hospital:
        q = q.filter(BloodRequest.hospital.contains(hospital))
    if status:
        q = q.filter(BloodRequest.status == status)
    if blood_group:
        q = q.filter(BloodRequest.blood_group == blood_group)
    return [_request_dict(r) for r in q.order_by(BloodRequest.created_at.desc()).all()]


def _build_request_detail(db: Session, request: BloodRequest, public: bool = False) -> dict:
    """Assemble full operator detail or sanitized public tracking view for a request."""
    counts = {"Accepted": 0, "Pending": 0, "Declined": 0, "Maybe": 0, "No Response": 0}
    waves = []
    for wave in sorted(request.waves, key=lambda w: w.wave_number):
        donors = []
        for o in wave.outreaches:
            counts[o.status] = counts.get(o.status, 0) + 1
            donors.append({
                "donor_id": o.donor_id,
                "donor_name": o.donor.name,
                "blood_group": o.donor.blood_group,
                "phone": o.donor.phone if (not public or o.status == "Accepted") else "",
                "status": o.status,
                "distance_km": services.distance_km(o.donor, request.hospital),
                "responded_at": _iso(o.responded_at),
                "available_at": _iso(o.available_at),
                "note": o.note,
                "verification_status": o.verification_status,
            })
        waves.append({"wave_number": wave.wave_number, "launched_at": _iso(wave.launched_at),
                      "reason": wave.reason, "donors": donors})

    timeline = sorted(request.timeline, key=lambda t: t.event_time)
    decisions = (db.query(AILog).filter(AILog.request_id == request.id)
                 .order_by(AILog.timestamp.desc()).limit(30).all())
    req_data = _request_dict(request)
    if public:
        req_data["requester_email"] = None
        req_data["requester_phone"] = None

    detail = {
        "request": req_data,
        "timeline": [{"id": t.id, "event_time": _iso(t.event_time), "event_content": t.event_content}
                     for t in timeline],
        "progress_percentage": round(request.units_confirmed / request.units_required * 100)
        if request.units_required else 100,
        "live_donor_status": counts,
        "waves": waves,
        "ai_decisions": [{"id": d.id, "agent_name": d.agent_name, "action_taken": d.action_taken,
                          "model": d.model, "timestamp": _iso(d.timestamp)} for d in decisions],
    }
    if not public:
        messages = (db.query(Message).filter(Message.request_id == request.id)
                    .order_by(Message.created_at.asc()).limit(100).all())
        detail["messages"] = [_message_dict(m) for m in messages]
    return detail


@app.get("/api/track/{request_id}")
def get_public_tracking_details(request_id: int, db: Session = Depends(get_db)):
    """Public live tracking view for a single blood request."""
    request = _get_request_or_404(db, request_id)
    return _build_request_detail(db, request, public=True)


@app.get("/api/requests/{request_id}")
def get_request_details(request_id: int, db: Session = Depends(get_db), _: str = Depends(require_admin)):
    request = _get_request_or_404(db, request_id)
    return _build_request_detail(db, request, public=False)


@app.post("/api/requests/{request_id}/wave")
def launch_next_wave(request_id: int, db: Session = Depends(get_db), _: str = Depends(require_admin)):
    request = _get_request_or_404(db, request_id)
    if request.status != "Active":
        raise HTTPException(status_code=400, detail="Outreach can only be sent for active requests.")
    # Operator override: no waiting for the reply window, no wave limit
    services.launch_wave_async(request_id, force=True, by="Operator", reason="Manual wave from dashboard")
    return {"status": "success", "message": "Next wave queued"}


@app.post("/api/requests/{request_id}/approve")
def approve_request(request_id: int, db: Session = Depends(get_db), _: str = Depends(require_admin)):
    """Operator approves a request the Screening Agent held for review."""
    request = _get_request_or_404(db, request_id)
    if request.status != "Under Review":
        raise HTTPException(status_code=400, detail="Only requests under review can be approved.")
    services.open_request(db, request, "Operator approval")
    services.launch_wave_async(request_id, by="Outreach", reason="First wave after operator approval.")
    return {"status": "success", "message": "Approved. Contacting donors."}


@app.post("/api/requests/{request_id}/cancel")
def cancel_request(request_id: int, db: Session = Depends(get_db), _: str = Depends(require_admin)):
    request = _get_request_or_404(db, request_id)
    request.status = "Canceled"
    db.commit()
    services.add_timeline(db, request_id, "Request canceled by operator")
    return {"status": "success", "message": "Request canceled."}


@app.post("/api/requests/{request_id}/fulfill")
def fulfill_request(request_id: int, db: Session = Depends(get_db), _: str = Depends(require_admin)):
    request = _get_request_or_404(db, request_id)
    request.status, request.fulfilled_at = "Fulfilled", utcnow()
    db.commit()
    services.add_timeline(db, request_id, "Marked as fulfilled by operator")
    services.notify_ops(db, f"Request #{request_id} marked as fulfilled.", "Complete")
    return {"status": "success", "message": "Request fulfilled."}


@app.post("/api/requests/{request_id}/escalate")
def escalate_request(request_id: int, db: Session = Depends(get_db), _: str = Depends(require_admin)):
    request = _get_request_or_404(db, request_id)
    request.escalated_at = None  # an operator can always escalate again
    services.escalate(db, request, "Escalated manually by operator", "Operator")
    return {"status": "success", "message": "Request escalated to Critical."}


# ============================== 3. Donors ==============================

def _donor_dict(d: Donor, distance: float = 0.0) -> dict:
    return {"id": d.id, "name": d.name, "email": d.email, "phone": d.phone, "blood_group": d.blood_group,
            "location": d.location, "distance_km": distance, "is_available": d.is_available,
            "donation_count": d.donation_count, "last_donation_date": d.last_donation_date}


@app.post("/api/donors", response_model=DonorResponse)
def add_donor(donor: DonorCreate, db: Session = Depends(get_db), _: str = Depends(require_admin)):
    coords = get_coordinates_for_location(donor.location)
    db_donor = Donor(name=donor.name, email=donor.email, phone=donor.phone, blood_group=donor.blood_group,
                     location=donor.location, latitude=donor.latitude or coords["lat"],
                     longitude=donor.longitude or coords["lon"], is_available=donor.is_available, donation_count=0)
    db.add(db_donor)
    db.commit()
    db.refresh(db_donor)
    return db_donor


@app.get("/api/donors")
def list_donors(blood_group: Optional[str] = None, hospital_location: Optional[str] = None,
                db: Session = Depends(get_db), _: str = Depends(require_admin)):
    q = db.query(Donor)
    if blood_group:
        q = q.filter(Donor.blood_group == blood_group)
    donors = q.all()
    if hospital_location:
        result = [_donor_dict(d, services.distance_km(d, hospital_location)) for d in donors]
        return sorted(result, key=lambda x: x["distance_km"])
    return [_donor_dict(d) for d in donors]


@app.put("/api/donors/{donor_id}", response_model=DonorResponse)
def update_donor(donor_id: int, donor: DonorUpdate, db: Session = Depends(get_db), _: str = Depends(require_admin)):
    db_donor = db.query(Donor).get(donor_id)
    if not db_donor:
        raise HTTPException(status_code=404, detail="Donor not found")
    data = donor.model_dump(exclude_unset=True)
    if data.get("location"):
        coords = get_coordinates_for_location(data["location"])
        db_donor.latitude, db_donor.longitude = coords["lat"], coords["lon"]
    for key, value in data.items():
        setattr(db_donor, key, value)
    db.commit()
    db.refresh(db_donor)
    return db_donor


# ============================== 4. Settings ==============================

@app.get("/api/settings")
def get_settings(db: Session = Depends(get_db), _: str = Depends(require_admin)):
    settings = services.get_settings(db)
    return {c.name: getattr(settings, c.name) for c in settings.__table__.columns} | {
        "whatsapp_live": whatsapp.is_configured(),
        "email_live": bool(config.SMTP_USERNAME and config.SMTP_PASSWORD),
        "llm_providers": [p["model"] for p in config.LLM_PROVIDERS],
    }


@app.put("/api/settings")
def update_settings(body: SettingsUpdate, db: Session = Depends(get_db), _: str = Depends(require_admin)):
    settings = services.get_settings(db)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(settings, key, value)
    db.commit()
    return get_settings(db)


# ============================== 5. Activity feeds ==============================

@app.get("/api/notifications")
def get_notifications(db: Session = Depends(get_db), _: str = Depends(require_admin)):
    rows = db.query(SystemNotification).order_by(SystemNotification.timestamp.desc()).limit(50).all()
    return [{"id": n.id, "message": n.message, "notification_type": n.notification_type,
             "timestamp": _iso(n.timestamp), "is_read": n.is_read} for n in rows]


@app.get("/api/notifications/emails")
def get_sent_emails(_: str = Depends(require_admin)):
    """Copy of every email sent (or simulated) since the server started."""
    return MOCK_EMAIL_INBOX


@app.get("/api/notifications/whatsapp")
def get_whatsapp_messages(db: Session = Depends(get_db), _: str = Depends(require_admin)):
    rows = (db.query(Message).filter(Message.channel == "whatsapp")
            .order_by(Message.created_at.desc()).limit(100).all())
    return [_message_dict(m) for m in rows]


@app.get("/api/messages")
def get_messages(db: Session = Depends(get_db), _: str = Depends(require_admin)):
    """All conversations (WhatsApp + reply page), newest first."""
    return [_message_dict(m) for m in db.query(Message).order_by(Message.created_at.desc()).limit(200).all()]


@app.get("/api/ai-logs")
def get_ai_logs(db: Session = Depends(get_db), _: str = Depends(require_admin)):
    rows = db.query(AILog).order_by(AILog.timestamp.desc()).limit(100).all()
    return [{"id": l.id, "agent_name": l.agent_name, "action_taken": l.action_taken, "request_id": l.request_id,
             "model": l.model, "timestamp": _iso(l.timestamp)} for l in rows]


# ============================== 6. Requester chat ==============================

@app.post("/api/chat")
async def chat_intake(body: ChatMessageRequest):
    session_id = body.sessionId or str(uuid4())
    try:
        result = await agents.chat_with_requester(body.message, session_id, email=body.email, image=body.image)
        reply = result.text or "Could you share the blood group, hospital, units needed and when it is needed?"
        return {"status": "success", "reply": reply, "sessionId": session_id, "model": result.model}
    except AllProvidersFailed:
        return {"status": "error", "sessionId": session_id,
                "reply": "Our AI assistant is busy right now. Please use the Request Form tab - "
                         "your request will still be processed immediately."}


# ============================== 7. Links in emails ==============================

def _page(title: str, body_html: str, color: str = "#4a5568", status_code: int = 200) -> HTMLResponse:
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0"><title>{escape(title)}</title>
    <style>
      body {{ font-family: system-ui, sans-serif; background: #f7fafc; padding: 48px 16px; color: #2d3748; }}
      .card {{ max-width: 520px; margin: 0 auto; background: #fff; padding: 32px; border-radius: 14px;
              box-shadow: 0 4px 14px rgba(0,0,0,.08); border: 1px solid #e2e8f0; }}
      h1 {{ font-size: 22px; margin-top: 0; }} small {{ color: #718096; }}
      textarea {{ width: 100%; box-sizing: border-box; padding: 12px; border-radius: 10px; border: 1px solid #cbd5e0;
                 font: inherit; min-height: 90px; }}
      button {{ margin-top: 12px; background: #e53e3e; color: #fff; border: 0; padding: 12px 22px;
               border-radius: 10px; font-weight: 600; cursor: pointer; }}
      .bubble {{ background: #f7fafc; border: 1px solid #e2e8f0; border-radius: 12px; padding: 12px 14px; margin: 14px 0; }}
    </style></head>
    <body><div class="card"><h1 style="color:{color}">{escape(title)}</h1>{body_html}
    <p><small>{format_pkt(utcnow())}</small></p></div></body></html>"""
    return HTMLResponse(html, status_code=status_code)


@app.get("/api/interactions/outreach-response", response_class=HTMLResponse)
def handle_outreach_response(status: str, request_id: int, wave_id: int, donor_id: int,
                             token: Optional[str] = None, db: Session = Depends(get_db)):
    if not verify_link(token, "outreach", request_id, wave_id, donor_id):
        return _page("Invalid link", "<p>This link is invalid or was changed.</p>", "#e53e3e", 403)
    if status not in ("Accepted", "Declined"):
        return _page("Invalid response", "<p>Unknown response.</p>", "#e53e3e", 400)
    outreach = db.query(DonorOutreach).filter(DonorOutreach.wave_id == wave_id,
                                              DonorOutreach.donor_id == donor_id).first()
    if not outreach or outreach.wave.request_id != request_id:
        return _page("Not found", "<p>This request link has expired.</p>", "#e53e3e", 404)
    if outreach.status in ("Accepted", "Declined", "Not Needed"):
        return _page("Already answered", f"<p>You already answered: <b>{escape(outreach.status)}</b>.</p>")

    result = services.record_donor_response(db, outreach, "accept" if status == "Accepted" else "decline",
                                            via="email")
    request, donor = outreach.wave.request, outreach.donor
    if result["status"] == "accepted":
        deadline = f" before <b>{format_pkt(request.needed_by)}</b>" if request.needed_by else " as soon as possible"
        return _page(f"Thank you, {donor.name}!",
                     f"<p>Please go to <b>{escape(request.hospital)}</b> blood bank{deadline} and bring your CNIC.</p>"
                     f"<p>The family has your contact number. A confirmation email is on its way.</p>", "#38a169")
    if result["status"] in ("not_eligible", "not_needed"):
        return _page("Thank you!", f"<p>{escape(result['message'])}</p>", "#38a169")
    return _page("Response recorded", f"<p>Thank you for letting us know, {escape(donor.name)}. "
                                      f"We will contact other donors.</p>")


@app.get("/api/interactions/verification-response", response_class=HTMLResponse)
def handle_verification_response(actor: str, status: str, request_id: int, donor_id: int,
                                 token: Optional[str] = None, db: Session = Depends(get_db)):
    if not verify_link(token, "verify", actor, request_id, donor_id):
        return _page("Invalid link", "<p>This link is invalid or was changed.</p>", "#e53e3e", 403)
    if actor not in ("Donor", "Requester") or status not in ("Completed", "Failed"):
        return _page("Invalid response", "<p>Unknown response.</p>", "#e53e3e", 400)
    outreach = (db.query(DonorOutreach).join(OutreachWave)
                .filter(OutreachWave.request_id == request_id, DonorOutreach.donor_id == donor_id,
                        DonorOutreach.status == "Accepted").first())
    if not outreach:
        return _page("Not found", "<p>No accepted donation found for this link.</p>", "#e53e3e", 404)
    message = services.record_verification(db, outreach, status == "Completed", actor)
    return _page("Thank you", f"<p>{escape(message)}</p>")


# ============================== 8. Donor reply page ==============================
# Linked from outreach emails: the donor types anything ("kal 10 baje aa sakta hoon")
# and the Donor Reply Agent handles it - the same agent as for WhatsApp.

def _check_reply_link(db: Session, outreach_id: int, token: Optional[str]) -> DonorOutreach:
    if not verify_link(token, "reply", outreach_id):
        raise HTTPException(status_code=403, detail="Invalid link")
    outreach = db.query(DonorOutreach).get(outreach_id)
    if not outreach:
        raise HTTPException(status_code=404, detail="Not found")
    return outreach


def _reply_form(outreach_id: int, token: str, conversation: str = "") -> str:
    return f"""{conversation}
    <form method="post" action="/api/donor-reply/{outreach_id}?token={escape(token)}">
      <textarea name="message" required placeholder="e.g. Haan main kal subah 9 baje aa sakta hoon"></textarea>
      <button type="submit">Send</button>
    </form>"""


@app.get("/api/donor-reply/{outreach_id}", response_class=HTMLResponse)
def donor_reply_page(outreach_id: int, token: Optional[str] = None, db: Session = Depends(get_db)):
    outreach = _check_reply_link(db, outreach_id, token)
    r = outreach.wave.request
    deadline = f" by <b>{format_pkt(r.needed_by)}</b>" if r.needed_by else ""
    intro = (f"<p>Hi {escape(outreach.donor.name)}, <b>{escape(r.blood_group)}</b> blood is needed at "
             f"<b>{escape(r.hospital)}</b>{deadline}. Write your answer in English or Urdu - "
             f"our assistant will understand.</p>")
    return _page("Reply to blood request", intro + _reply_form(outreach_id, token), "#e53e3e")


@app.post("/api/donor-reply/{outreach_id}", response_class=HTMLResponse)
async def donor_reply_submit(outreach_id: int, token: Optional[str] = None, message: str = Form(...),
                             db: Session = Depends(get_db)):
    outreach = _check_reply_link(db, outreach_id, token)
    donor_id, donor_email, request_id = outreach.donor_id, outreach.donor.email, outreach.wave.request_id
    try:
        reply = await asyncio.to_thread(agents.handle_donor_message, donor_id, message.strip()[:1000], "web")
    except Exception as e:
        print(f"[donor-reply] {e}")
        reply = "Thank you! A team member will contact you shortly."
    services.save_message(db, "web", "out", donor_email, reply, donor_id, request_id)
    bubbles = (f"<div class='bubble'><b>You:</b> {escape(message)}</div>"
               f"<div class='bubble'><b>BloodLink AI:</b> {escape(reply)}</div>")
    return _page("Reply to blood request", _reply_form(outreach_id, token, bubbles), "#e53e3e")


# ============================== 9. WhatsApp webhook ==============================

@app.get("/api/whatsapp/webhook")
def whatsapp_verify(request: Request):
    """Meta calls this once when you save the webhook URL in the developer console."""
    p = request.query_params
    if p.get("hub.mode") == "subscribe" and p.get("hub.verify_token") == config.WHATSAPP_VERIFY_TOKEN:
        return PlainTextResponse(p.get("hub.challenge", ""))
    raise HTTPException(status_code=403, detail="Verification failed")


def handle_whatsapp_message(msg: dict) -> str:
    """Donor -> Donor Reply Agent. Anyone else -> Intake Agent (they may need blood).
    Sends the reply on WhatsApp and also returns it."""
    phone, text = msg["phone"], (msg.get("text") or "").strip()
    with SessionLocal() as db:
        donor = services.find_donor_by_phone(db, phone)
        donor_id = donor.id if donor else None

    try:
        if donor_id:
            reply = agents.handle_donor_message(donor_id, text, "whatsapp")
        else:
            with SessionLocal() as db:
                services.save_message(db, "whatsapp", "in", phone, text or "[photo]", status="received")
            image = whatsapp.download_media(msg["image_id"]) if msg.get("image_id") else None
            result = asyncio.run(agents.chat_with_requester(text, f"wa-{phone}", phone=phone,
                                                            channel="whatsapp", image_bytes=image))
            reply = result.text
    except AllProvidersFailed:
        reply = "Sorry, our assistant is busy. Please try again in a minute."
    except Exception as e:
        print(f"[whatsapp] failed to handle message from {phone}: {e}")
        reply = "Sorry, something went wrong. A team member will contact you."

    if reply:
        with SessionLocal() as db:
            services.send_whatsapp_text(db, phone, reply, donor_id)
    return reply


@app.post("/api/whatsapp/webhook")
async def whatsapp_receive(request: Request):
    raw = await request.body()
    if not whatsapp.signature_is_valid(raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=403, detail="Bad signature")
    # Answer Meta immediately; the agents work in background threads.
    for msg in whatsapp.parse_incoming(await request.json()):
        threading.Thread(target=handle_whatsapp_message, args=(msg,), daemon=True, name="redline-worker").start()
    return {"status": "ok"}


@app.post("/api/whatsapp/simulate")
async def whatsapp_simulate(phone: str = Form(...), text: str = Form(...), _: str = Depends(require_admin)):
    """Demo/test helper: pretend `phone` sent `text` on WhatsApp. Works without a Meta account."""
    if whatsapp.is_configured():
        # With real WhatsApp on, faking messages would let anyone answer for a donor.
        raise HTTPException(status_code=403, detail="Simulation is only available when WhatsApp is not configured.")
    reply = await asyncio.to_thread(handle_whatsapp_message, {"phone": whatsapp.normalize_phone(phone), "text": text})
    return {"reply": reply}


# ============================== 10. Monitor, health, MCP ==============================

@app.post("/api/monitor/tick")
def monitor_tick(_: str = Depends(require_admin)):
    """Run one monitor pass now (also usable from Cloud Scheduler)."""
    return run_monitor_tick()


@app.get("/health")
def health():
    return {"status": "ok", "time": format_pkt(utcnow()), "whatsapp_live": whatsapp.is_configured(),
            "llm_providers": len(config.LLM_PROVIDERS)}


class _McpAuth:
    """Allows MCP access with either:
       - Header:       Authorization: Bearer <MCP_API_KEY>
       - Query param:  /mcp/?key=<MCP_API_KEY>
    """

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or {})
            auth = headers.get(b"authorization", b"").decode()
            qs = parse_qs(scope.get("query_string", b"").decode())
            key_param = (qs.get("key") or qs.get("api_key") or [""])[0]

            expected = config.MCP_API_KEY or ""
            ok = bool(expected) and (
                hmac.compare_digest(auth, f"Bearer {expected}")
                or hmac.compare_digest(key_param, expected)
            )
            if not ok:
                await JSONResponse(
                    {"error": "MCP disabled or wrong API key"}, status_code=401
                )(scope, receive, send)
                return
        await self.inner(scope, receive, send)


app.mount("/mcp", _McpAuth(mcp_http_app))
