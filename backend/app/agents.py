"""The AI agents (Google ADK). Each one makes a real decision:

  1. Intake Agent       - talks to the person who needs blood (web chat or WhatsApp,
                          English/Urdu/Roman Urdu), reads requisition-slip photos,
                          and creates the request.
  2. Screening Agent    - checks every new request for signs of a fake/spam request
                          before any donor is disturbed.
  3. Coordinator Agent  - watches each active request and decides what to do next:
                          wait, send a bigger/wider wave, message the family, escalate.
  4. Donor Reply Agent  - understands free-text donor replies ("kal subah aa sakta hoon",
                          "I donated 2 months ago") and records them.

Safety: agents act ONLY through the tools below, and every tool calls
app/services.py, which enforces the medical rules (compatibility, 90-day gap,
no double contact, wave caps). Tools read the request/donor id from session
state, so an agent can only touch the request it was started for.

If every LLM provider is down, each agent has a simple rule-based fallback,
so an emergency request is never blocked by an AI outage.
"""
import asyncio
import base64
import json
import re
import threading
from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4

from google.adk.agents import Agent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools import ToolContext
from google.genai import types

from app import services
from app.database import SessionLocal
from app.llm import MODEL, AllProvidersFailed
from app.models import BloodRequest, Donor, DonorOutreach, Message, is_known_location
from app.time_utils import format_pkt, parse_user_datetime, to_pkt, utcnow


def _now_line() -> str:
    return f"Current date/time in Pakistan: {to_pkt(utcnow()):%Y-%m-%dT%H:%M} ({format_pkt(utcnow())})"


def _parse_time(value: str) -> Optional[datetime]:
    """Agent-provided ISO time (PKT) -> naive UTC, or None if empty/invalid."""
    try:
        return parse_user_datetime(value) if value else None
    except ValueError:
        return None


# =====================================================================
# 1. Intake Agent
# =====================================================================

def create_blood_request(patient_id: str, blood_group: str, hospital: str, units: int, urgency: str,
                         needed_by: str = "", notes: str = "", slip_summary: str = "",
                         tool_context: ToolContext = None) -> dict:
    """Create the blood request. Call only when blood group, hospital, units and urgency are known.

    Args:
        patient_id: Patient name or ID; use 'PT-' plus 5 digits if none was given.
        blood_group: One of O-, O+, A-, A+, B-, B+, AB-, AB+.
        hospital: Hospital name.
        units: Units of blood needed (1-10).
        urgency: Critical, High, Medium or Low.
        needed_by: When the blood is needed, ISO format in Pakistan time, e.g. 2026-11-26T17:00. Empty if unknown.
        notes: Medical notes such as 'dengue, platelets' or 'surgery'.
        slip_summary: If a requisition slip photo was shared, one line of what it says.
    """
    state = tool_context.state
    deadline = _parse_time(needed_by)
    if needed_by and deadline is None:
        return {"status": "error", "message": f"Could not read the time '{needed_by}'. Use 2026-11-26T17:00."}
    db = SessionLocal()
    try:
        request = services.create_request(
            db, patient_id=patient_id, hospital=hospital, blood_group=blood_group, units=units, urgency=urgency,
            requester_email=state.get("requester_email"), requester_phone=state.get("requester_phone"),
            needed_by=deadline, notes=notes, source=state.get("channel", "chat"), slip_summary=slip_summary or None,
        )
        start_request_async(request.id)   # screening agent + first wave, in the background
        return {"status": "success", "request_id": request.id, "urgency": request.urgency,
                "needed_by": format_pkt(request.needed_by) if request.needed_by else "not given",
                "next_step": "Request is being screened, then the nearest donors are contacted."}
    except ValueError as e:
        return {"status": "error", "message": str(e)}
    finally:
        db.close()


def check_my_requests(tool_context: ToolContext = None) -> dict:
    """Live status of this requester's recent blood requests (units secured, waves, deadline)."""
    state = tool_context.state
    db = SessionLocal()
    try:
        q = db.query(BloodRequest)
        if state.get("requester_email"):
            q = q.filter(BloodRequest.requester_email == state["requester_email"])
        elif state.get("requester_phone"):
            q = q.filter(BloodRequest.requester_phone == state["requester_phone"])
        else:
            return {"requests": []}
        rows = q.order_by(BloodRequest.created_at.desc()).limit(3).all()
        return {"requests": [services.describe_request_for_requester(db, r) for r in rows]}
    finally:
        db.close()


intake_agent = Agent(
    name="intake_agent",
    model=MODEL,
    description="Talks to people who need blood and creates requests.",
    instruction="""
You are the BloodLink AI blood request assistant for Karachi, Pakistan.
Reply in the same language the person uses (English, Urdu or Roman Urdu). Be calm, brief and kind.

Your job:
1. Collect: blood group, hospital, number of units, urgency, and WHEN the blood is needed.
   Ask only for what is missing, all in one short message.
2. Convert times like "aaj raat 9 baje", "kal subah", "in 3 hours" to ISO Pakistan time using the
   current date/time given in the message.
3. Urgency if not stated: within 6 hours, surgery, accident, delivery, dengue with low platelets -> Critical;
   today -> High; within 3 days -> Medium; otherwise Low.
4. If a photo of a doctor's blood requisition slip is attached, read it (patient, blood group, units,
   hospital, date), put a one-line summary in slip_summary, and tell the person what you read.
5. When the details are complete, call create_blood_request. If it returns an error, ask the person to fix it.
6. After success, give: request ID, units and blood group, hospital, needed-by time, and say that donors
   nearby are being contacted and they will get updates.
7. If they ask about an existing request, call check_my_requests and explain it simply.
Never invent request IDs, donor names or numbers. Never give medical advice beyond blood logistics.
""",
    tools=[create_blood_request, check_my_requests],
)


# =====================================================================
# 2. Screening Agent
# =====================================================================

def submit_screening(verdict: str, reason: str, tool_context: ToolContext = None) -> dict:
    """Record the screening decision for this request.

    Args:
        verdict: 'clear' to start contacting donors now, or 'review' to hold it for a human operator.
        reason: One sentence explaining the decision.
    """
    verdict = verdict.strip().lower()
    if verdict not in ("clear", "review"):
        return {"status": "error", "message": "verdict must be 'clear' or 'review'"}
    tool_context.state["verdict"] = verdict
    tool_context.state["reason"] = reason
    return {"status": "recorded", "verdict": verdict}


screening_agent = Agent(
    name="screening_agent",
    model=MODEL,
    description="Flags suspicious blood requests before donors are contacted.",
    instruction="""
You screen new blood requests in Karachi for signs of fake or spam requests.
Blood-request scams exist (fake 'emergencies' to collect phone numbers or money), but a wrong hold
can cost a life. So:
- Choose 'clear' unless there are CONCRETE red flags.
- Red flags: many requests from the same contact in 24 h, unusually many units with no medical reason,
  notes asking for money or personal details, nonsense text, hospital that does not look like a real place.
- Unknown hospital alone, or missing deadline alone, is NOT enough for review.
- A requisition slip summary that matches the request is strong evidence it is genuine.
Call submit_screening exactly once, then reply with one short sentence.
""",
    tools=[submit_screening],
)


def _screening_signals(db, request: BloodRequest) -> dict:
    since = utcnow() - timedelta(hours=24)
    same = db.query(BloodRequest).filter(BloodRequest.created_at >= since, BloodRequest.id != request.id)
    if request.requester_email:
        same = same.filter(BloodRequest.requester_email == request.requester_email)
    else:
        same = same.filter(BloodRequest.requester_phone == request.requester_phone)
    others = same.all()
    return {
        "other_requests_same_contact_24h": len(others),
        "units_requested_same_contact_24h": sum(r.units_required for r in others),
        "hospital_recognised": is_known_location(request.hospital),
        "has_deadline": request.needed_by is not None,
        "has_requisition_slip": bool(request.slip_summary),
    }


def _screening_rules(signals: dict, request: BloodRequest) -> tuple[str, str]:
    """Fallback when no LLM is available."""
    if signals["other_requests_same_contact_24h"] >= 3:
        return "review", "Rule: 3+ other requests from the same contact in 24 hours."
    if request.units_required >= 6 and not signals["has_requisition_slip"]:
        return "review", "Rule: 6+ units requested without a requisition slip."
    return "clear", "Rule-based screening: no red flags."


def screen_request(request_id: int) -> str:
    """Run the Screening Agent. Returns 'clear' or 'review'."""
    db = SessionLocal()
    try:
        request = db.query(BloodRequest).get(request_id)
        signals = _screening_signals(db, request)
        facts = {
            "blood_group": request.blood_group, "units": request.units_required, "hospital": request.hospital,
            "urgency": request.urgency, "needed_by": format_pkt(request.needed_by) if request.needed_by else None,
            "notes": request.notes, "source": request.source, "requisition_slip": request.slip_summary,
        }
        prompt = f"{_now_line()}\nRequest: {json.dumps(facts)}\nSignals: {json.dumps(signals)}"
        try:
            result = run_agent_sync(screening_agent, prompt, state={"request_id": request_id})
            verdict = result.state.get("verdict") or "clear"
            reason = result.state.get("reason") or result.text or "No reason given."
            model = result.model
        except AllProvidersFailed:
            verdict, reason = _screening_rules(signals, request)
            model = "rules"

        request.screening_verdict, request.screening_reason = verdict, reason
        db.commit()
        services.log_ai(db, "Screening Agent", f"{verdict.upper()}: {reason}", request_id, model)
        if verdict == "review":
            services.hold_for_review(db, request, reason)
        else:
            services.open_request(db, request, "Screening Agent")
        return verdict
    finally:
        db.close()


def start_request(request_id: int) -> None:
    """New request: screen it, then contact the nearest donors immediately.

    The first wave is deliberately rule-based (nearest eligible donors, right away):
    in an emergency the fastest correct action needs no deliberation. From then on
    the Coordinator Agent decides.
    """
    if screen_request(request_id) == "clear":
        result = services.launch_wave(request_id, reason="First wave: nearest eligible donors.", by="Outreach")
        if result["status"] != "success":
            coordinate(request_id)   # e.g. no donors at all: let the coordinator escalate / ask family


def start_request_async(request_id: int) -> None:
    threading.Thread(target=start_request, args=(request_id,), daemon=True, name="redline-worker").start()


# =====================================================================
# 3. Coordinator Agent
# =====================================================================

def send_wave(size: int, reason: str, max_distance_km: float = 0, tool_context: ToolContext = None) -> dict:
    """Contact the next nearest eligible donors who were not contacted before.

    Args:
        size: How many donors to contact (1-20).
        reason: Why this wave, in one sentence (shown to operators).
        max_distance_km: Only contact donors within this distance; 0 means no limit.
    """
    result = services.launch_wave(tool_context.state["request_id"], size=size,
                                  max_distance_km=max_distance_km or None, reason=reason, by="Coordinator Agent")
    tool_context.state["acted"] = True
    return result


def wait_and_review(minutes: int, reason: str, tool_context: ToolContext = None) -> dict:
    """Do nothing now and look at this request again later.

    Args:
        minutes: Minutes until the next review (5-120).
        reason: Why waiting is the right call.
    """
    db = SessionLocal()
    try:
        request = db.query(BloodRequest).get(tool_context.state["request_id"])
        minutes = max(5, min(int(minutes), 120))
        review_at = utcnow() + timedelta(minutes=minutes)
        if request.needed_by:
            review_at = min(review_at, max(utcnow() + timedelta(minutes=5), request.needed_by - timedelta(minutes=15)))
        request.next_review_at = review_at
        db.commit()
        tool_context.state["acted"] = True
        return {"status": "ok", "next_review": format_pkt(review_at)}
    finally:
        db.close()


def escalate_request(reason: str, tool_context: ToolContext = None) -> dict:
    """Mark the request Critical, alert human operators and email the requester. Use when donors are
    running out or the deadline is close with too few units secured.

    Args:
        reason: Why escalation is needed.
    """
    db = SessionLocal()
    try:
        request = db.query(BloodRequest).get(tool_context.state["request_id"])
        done = services.escalate(db, request, reason, "Coordinator Agent")
        return {"status": "escalated" if done else "already_escalated"}
    finally:
        db.close()


def message_requester(message: str, tool_context: ToolContext = None) -> dict:
    """Send a short update or practical advice to the patient's family (email + WhatsApp).
    E.g. ask them to arrange replacement donors from family/friends, or to contact the hospital blood bank.

    Args:
        message: The message, 1-3 sentences, simple language.
    """
    db = SessionLocal()
    try:
        request = db.query(BloodRequest).get(tool_context.state["request_id"])
        services.notify_requester(db, request, f"Update on blood request #{request.id}", message)
        services.add_timeline(db, request.id, f"Coordinator messaged family: {message}")
        return {"status": "sent"}
    finally:
        db.close()


coordinator_agent = Agent(
    name="coordinator_agent",
    model=MODEL,
    description="Decides the next action for an active blood request.",
    instruction="""
You coordinate donor outreach for one blood request in Karachi. You get a JSON snapshot: deadline,
units still needed, every wave and each donor's reply (Pending / Accepted / Declined / Maybe with
'can_come_at' / No Response), how many eligible donors are still uncontacted and how far, and your
recent decisions.

Decide what to do NOW. Think about:
- Time left vs. units needed. Close deadline -> act bigger and faster.
- 'Maybe' donors who can come before the deadline may be enough -> waiting can be right.
- Few donors nearby -> widen distance; many nearby -> keep waves small so donors are not spammed.
- In Pakistan families often arrange replacement donors; ask them early when the pool is thin.
- Escalate when the pool is nearly empty, waves are used up, or the deadline is near and units are short.

Tools: send_wave, wait_and_review, escalate_request, message_requester.
You MUST finish with send_wave or wait_and_review (so the request is reviewed again), unless it is
fulfilled. You may also call message_requester and/or escalate_request.
Do not repeat an action you took in 'recent_ai_decisions' unless the situation changed.
End with ONE sentence explaining your decision (operators read it).
""",
    tools=[send_wave, wait_and_review, escalate_request, message_requester],
)


def _coordinator_rules(request_id: int) -> str:
    """Fallback when no LLM is available: the original fixed policy."""
    result = services.launch_wave(request_id, by="Rules")
    if result["status"] in ("no_donors", "limit_reached"):
        db = SessionLocal()
        try:
            request = db.query(BloodRequest).get(request_id)
            services.escalate(db, request, result["message"], "Rules")
        finally:
            db.close()
    return f"Rule-based: {result['status']} - {result.get('message', '')}".strip(" -")


def coordinate(request_id: int) -> None:
    """Run the Coordinator Agent for one request (called by the monitor)."""
    db = SessionLocal()
    try:
        request = db.query(BloodRequest).get(request_id)
        snapshot = services.request_snapshot(db, request)
        window = services.response_window_minutes(request, services.get_settings(db))
    finally:
        db.close()

    try:
        result = run_agent_sync(coordinator_agent, f"{_now_line()}\n{json.dumps(snapshot)}",
                                state={"request_id": request_id})
        summary, model = (result.text or "Decision made."), result.model
    except AllProvidersFailed:
        summary, model = _coordinator_rules(request_id), "rules"

    db = SessionLocal()
    try:
        request = db.query(BloodRequest).get(request_id)
        # Safety net: always schedule another look, so a request can never be forgotten.
        if request.next_review_at is None or request.next_review_at <= utcnow():
            request.next_review_at = utcnow() + timedelta(minutes=window)
            db.commit()
        services.log_ai(db, "Coordinator Agent", summary,
                        request_id, model)
    finally:
        db.close()


# =====================================================================
# 4. Donor Reply Agent
# =====================================================================

def record_reply(decision: str, can_come_at: str = "", note: str = "", tool_context: ToolContext = None) -> dict:
    """Record the donor's answer to the blood request.

    Args:
        decision: 'accept' (will donate), 'decline' (cannot donate), or 'maybe' (could come later / unsure).
        can_come_at: When they can come, ISO Pakistan time like 2026-11-26T09:00. Empty if not said.
        note: Short summary of any reason or condition they gave.
    """
    db = SessionLocal()
    try:
        outreach = db.query(DonorOutreach).get(tool_context.state["outreach_id"])
        return services.record_donor_response(db, outreach, decision, _parse_time(can_come_at),
                                              note or None, via=tool_context.state.get("channel", "chat"))
    finally:
        db.close()


def report_donation(completed: bool, tool_context: ToolContext = None) -> dict:
    """Use when the donor tells you whether they actually donated (after accepting).

    Args:
        completed: True if they donated, False if they could not.
    """
    db = SessionLocal()
    try:
        outreach = db.query(DonorOutreach).get(tool_context.state["outreach_id"])
        if outreach.status != "Accepted":
            return {"status": "error", "message": "The donor has not accepted this request."}
        return {"status": "ok", "message": services.record_verification(db, outreach, completed, "Donor")}
    finally:
        db.close()


def update_last_donation(date_iso: str, tool_context: ToolContext = None) -> dict:
    """Save when the donor last gave blood, if they mention it (affects eligibility).

    Args:
        date_iso: The date, e.g. 2026-09-20. Estimate from phrases like '2 months ago'.
    """
    db = SessionLocal()
    try:
        donor = db.query(Donor).get(tool_context.state["donor_id"])
        donor.last_donation_date = datetime.fromisoformat(date_iso[:10]).date()
        db.commit()
        ok, why = services.donor_eligibility(donor)
        return {"status": "saved", "eligible_now": ok, "detail": why}
    except ValueError:
        return {"status": "error", "message": "Use a date like 2026-09-20."}
    finally:
        db.close()


def ask_operator(reason: str, tool_context: ToolContext = None) -> dict:
    """Hand the conversation to a human operator (medical questions, complaints, anything unclear).

    Args:
        reason: What the operator should look at.
    """
    db = SessionLocal()
    try:
        services.notify_ops(db, f"Donor #{tool_context.state['donor_id']} needs a human: {reason}", "Review")
        return {"status": "operator_notified"}
    finally:
        db.close()


donor_reply_agent = Agent(
    name="donor_reply_agent",
    model=MODEL,
    description="Understands donors' free-text replies about a blood request.",
    instruction="""
You talk to a blood donor in Karachi who was asked to donate. Reply in the donor's language
(English, Urdu or Roman Urdu), warmly, in 1-3 short sentences.

You get: the donor profile, the request (blood group, hospital, deadline), the donor's current status,
and the recent conversation. Then their new message.

- Clear yes ("haan", "ji main aa jaunga", "yes") -> record_reply('accept'), with can_come_at if they said a time.
- Clear no -> record_reply('decline') and thank them.
- "Later / kal / after office / not sure" -> record_reply('maybe') with can_come_at and a note.
  If that time is after the deadline, kindly say so and ask if they can come earlier.
- If they mention a recent donation, call update_last_donation first; if not eligible, thank them and decline.
- If they already accepted and now say they donated or could not, call report_donation.
- Health or medical questions, complaints, or anything unclear -> ask_operator and say someone will contact them.
- If record_reply says 'not_eligible' or 'not_needed', explain that kindly.
After an accept, remind them of the hospital and deadline and to bring their CNIC.
Never share the patient's or family's personal details beyond what the request shows.
""",
    tools=[record_reply, report_donation, update_last_donation, ask_operator],
)

_YES = re.compile(r"\b(yes|yeah|haan|han|ji|jee|ok|okay|sure|zaroor|aa\s*jaun?ga|aa\s*jaungi)\b", re.I)
_NO = re.compile(r"\b(no|nahi|nahin|nai|cannot|can't|cant|busy|sorry)\b", re.I)


def _donor_reply_rules(db, outreach: DonorOutreach, text: str) -> str:
    """Fallback when no LLM is available: simple keyword matching."""
    if _NO.search(text):
        services.record_donor_response(db, outreach, "decline", note=text[:200], via="message")
        return "Thank you for letting us know. We will contact other donors."
    if _YES.search(text):
        result = services.record_donor_response(db, outreach, "accept", via="message")
        if result["status"] == "accepted":
            r = outreach.wave.request
            return f"Thank you! Please go to {r.hospital} blood bank" + \
                   (f" before {format_pkt(r.needed_by)}" if r.needed_by else "") + " and bring your CNIC."
        return "Thank you! This request no longer needs donors." if result["status"] == "not_needed" \
            else "Thank you. Our team will contact you shortly."
    services.notify_ops(db, f"Donor {outreach.donor.name} replied: '{text[:200]}' (needs a human).", "Review")
    return "Thank you for your message. A team member will reply shortly."


def handle_donor_message(donor_id: int, text: str, channel: str) -> str:
    """Donor wrote to us (WhatsApp or the reply page). Returns the reply to send back."""
    db = SessionLocal()
    try:
        donor = db.query(Donor).get(donor_id)
        outreach = services.find_open_outreach(db, donor_id)
        request_id = outreach.wave.request_id if outreach else None
        services.save_message(db, channel, "in", donor.phone if channel == "whatsapp" else donor.email,
                              text, donor_id, request_id, status="received")
        if not outreach:
            return (f"Thank you {donor.name}! There is no active blood request for you right now. "
                    f"We will message you when someone nearby needs your help.")

        request = outreach.wave.request
        history = (db.query(Message).filter(Message.donor_id == donor_id)
                   .order_by(Message.created_at.desc()).limit(10).all())
        context = {
            "donor": {"name": donor.name, "blood_group": donor.blood_group, "area": donor.location,
                      "last_donation": str(donor.last_donation_date) if donor.last_donation_date else None},
            "request": {"id": request.id, "blood_group": request.blood_group, "hospital": request.hospital,
                        "urgency": request.urgency, "status": request.status,
                        "needed_by": format_pkt(request.needed_by) if request.needed_by else "as soon as possible"},
            "donor_status_for_this_request": outreach.status,
            "conversation": [f"{'Donor' if m.direction == 'in' else 'Us'}: {m.text}" for m in reversed(history)],
        }
        prompt = f"{_now_line()}\nContext: {json.dumps(context, ensure_ascii=False)}\nDonor's new message: {text}"
        state = {"outreach_id": outreach.id, "donor_id": donor_id, "request_id": request.id, "channel": channel}
        try:
            result = run_agent_sync(donor_reply_agent, prompt, state=state)
            reply, model = (result.text or "Thank you!"), result.model
        except AllProvidersFailed:
            reply, model = _donor_reply_rules(db, outreach, text), "rules"
        services.log_ai(db, "Donor Reply Agent", f"{donor.name}: \"{text[:120]}\" → {reply[:200]}", request.id, model)
        return reply
    finally:
        db.close()


# =====================================================================
# Running agents
# =====================================================================

_sessions = InMemorySessionService()
_runners: dict[str, Runner] = {}


class AgentResult:
    def __init__(self, text: str, model: str, state: dict):
        self.text, self.model, self.state = text, model, state


def _runner(agent: Agent) -> Runner:
    if agent.name not in _runners:
        _runners[agent.name] = Runner(app_name="redline", agent=agent, session_service=_sessions,
                                      auto_create_session=True)
    return _runners[agent.name]


def _image_part(image: str) -> types.Part:
    """'data:image/jpeg;base64,....' or plain base64 -> inline image part."""
    mime = "image/jpeg"
    if image.startswith("data:"):
        header, image = image.split(",", 1)
        mime = header[5:].split(";")[0] or mime
    return types.Part.from_bytes(data=base64.b64decode(image), mime_type=mime)


async def run_agent(agent: Agent, text: str, state: Optional[dict] = None, session_id: Optional[str] = None,
                    user_id: str = "system", image: Optional[str] = None,
                    image_bytes: Optional[tuple[bytes, str]] = None) -> AgentResult:
    """Send one message to an agent and collect its final text, the model used and the session state."""
    session_id = session_id or str(uuid4())
    session = await _sessions.get_session(app_name="redline", user_id=user_id, session_id=session_id)
    if session is None:
        await _sessions.create_session(app_name="redline", user_id=user_id, session_id=session_id, state=state or {})

    parts = [types.Part.from_text(text=text)]
    if image:
        parts.append(_image_part(image))
    if image_bytes:
        parts.append(types.Part.from_bytes(data=image_bytes[0], mime_type=image_bytes[1]))

    reply, model = "", None
    async for event in _runner(agent).run_async(user_id=user_id, session_id=session_id,
                                                new_message=types.Content(role="user", parts=parts)):
        if event.custom_metadata and event.custom_metadata.get("provider"):
            model = event.custom_metadata["provider"]
        if event.content and event.content.parts and event.is_final_response():
            reply += "".join(p.text for p in event.content.parts if getattr(p, "text", None))

    final = await _sessions.get_session(app_name="redline", user_id=user_id, session_id=session_id)
    return AgentResult(reply.strip(), model or "unknown", dict(final.state) if final else {})


def run_agent_sync(agent: Agent, text: str, **kwargs) -> AgentResult:
    """For background threads (monitor, webhooks), which have no event loop."""
    return asyncio.run(run_agent(agent, text, **kwargs))


async def chat_with_requester(message: str, session_id: str, email: Optional[str] = None,
                              phone: Optional[str] = None, channel: str = "chat",
                              image: Optional[str] = None,
                              image_bytes: Optional[tuple[bytes, str]] = None) -> AgentResult:
    """Web chat or WhatsApp conversation with someone who needs blood."""
    state = {"requester_email": email, "requester_phone": phone, "channel": channel}
    contact = f"Requester email: {email}" if email else f"Requester WhatsApp: {phone}"
    prompt = f"{_now_line()}\n{contact}\nMessage: {message or '(photo attached)'}"
    result = await run_agent(intake_agent, prompt, state=state, session_id=session_id,
                             user_id=email or phone or "anonymous", image=image, image_bytes=image_bytes)
    db = SessionLocal()
    try:
        services.log_ai(db, "Intake Agent", f"Chat ({channel}): \"{message[:100]}\" → {result.text[:200]}",
                        model=result.model)
    finally:
        db.close()
    return result
