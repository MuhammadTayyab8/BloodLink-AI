"""Business logic - no LLM in this file.

These functions are the "hands" the agents use through their tools, and they
hold the safety rules an agent can never override:
  * only blood-group-compatible donors are contacted
  * donors who gave blood in the last 90 days are never contacted
  * the same donor is never contacted twice for one request
  * wave size and number of waves are capped

The REST API, the agents, the MCP server and the monitor all call these same
functions, so there is exactly one implementation of every rule.
"""
import math
import threading
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app import whatsapp
from app.database import SessionLocal
from app.email_utils import (
    send_donor_outreach_email,
    send_requester_confirmation_email,
    send_requester_donor_update_email,
    send_donor_acceptance_confirmation_email,
    send_requester_fulfillment_summary_email,
    send_requester_escalation_email,
    send_requester_expired_email,
    send_html_email,
    get_base_html_template,
    tracking_link,
)
from app.models import (
    AILog, BloodRequest, Donor, DonorOutreach, Message, OutreachWave, SystemNotification,
    SystemSettings, TimelineEvent, VALID_BLOOD_GROUPS, VALID_URGENCIES, get_coordinates_for_location,
)
from app.time_utils import format_pkt, humanize_remaining, to_pkt, utcnow

DEFERRAL_DAYS = 90          # minimum days between two whole-blood donations
MAX_WAVE_SIZE = 20          # never contact more than this many donors in one wave
EXTRA_WAVES_FOR_AGENT = 2   # the coordinator may go this many waves beyond the max_waves setting

# One lock so two threads can never launch a wave for the same request at once.
_WAVE_LOCK = threading.Lock()

# Which donor can give to which recipient
BLOOD_COMPATIBILITY = {
    "O-": ["O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"],
    "O+": ["O+", "A+", "B+", "AB+"],
    "A-": ["A-", "A+", "AB-", "AB+"],
    "A+": ["A+", "AB+"],
    "B-": ["B-", "B+", "AB-", "AB+"],
    "B+": ["B+", "AB+"],
    "AB-": ["AB-", "AB+"],
    "AB+": ["AB+"],
}


# =============================== small helpers ===============================

def get_settings(db: Session) -> SystemSettings:
    settings = db.query(SystemSettings).first()
    if not settings:
        settings = SystemSettings()
        db.add(settings)
        db.commit()
        db.refresh(settings)
    return settings


def enabled_channels(settings: SystemSettings) -> set[str]:
    """{'email', 'whatsapp'} from the 'Email,WhatsApp' setting."""
    return {c.strip().lower() for c in (settings.preferred_channels or "").split(",") if c.strip()}


def add_timeline(db: Session, request_id: int, text: str) -> None:
    db.add(TimelineEvent(request_id=request_id, event_time=utcnow(), event_content=text))
    db.commit()


def notify_ops(db: Session, message: str, kind: str) -> None:
    db.add(SystemNotification(message=message, notification_type=kind, timestamp=utcnow()))
    db.commit()


def log_ai(db: Session, agent: str, action: str, request_id: Optional[int] = None, model: Optional[str] = None) -> None:
    db.add(AILog(agent_name=agent, action_taken=action[:2000], request_id=request_id, model=model, timestamp=utcnow()))
    db.commit()


def save_message(db: Session, channel: str, direction: str, contact: str, text: str,
                 donor_id: Optional[int] = None, request_id: Optional[int] = None,
                 status: str = "sent", error: Optional[str] = None) -> None:
    db.add(Message(channel=channel, direction=direction, contact=contact, text=text, donor_id=donor_id,
                   request_id=request_id, status=status, error=error, created_at=utcnow()))
    db.commit()


def send_whatsapp_text(db: Session, phone: str, text: str,
                       donor_id: Optional[int] = None, request_id: Optional[int] = None) -> bool:
    ok, error = whatsapp.send_text(phone, text)
    status = "simulated" if error == "simulated" else ("sent" if ok else "failed")
    save_message(db, "whatsapp", "out", whatsapp.normalize_phone(phone), text, donor_id, request_id,
                 status, None if ok else error)
    return ok


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    d_lat, d_lon = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = (math.sin(d_lat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2) ** 2)
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def distance_km(donor: Donor, location: str) -> float:
    target = get_coordinates_for_location(location)
    return round(_haversine_km(target["lat"], target["lon"], donor.latitude, donor.longitude), 1)


# ================================ matching ================================

def is_blood_compatible(donor_group: str, recipient_group: str) -> bool:
    return recipient_group.strip().upper() in BLOOD_COMPATIBILITY.get(donor_group.strip().upper(), [])


def donor_eligibility(donor: Donor) -> tuple[bool, str]:
    """Can this donor give blood today?"""
    if donor.last_donation_date:
        next_ok = donor.last_donation_date + timedelta(days=DEFERRAL_DAYS)
        if next_ok > date.today():
            return False, f"last donated on {donor.last_donation_date:%d %b %Y}; eligible again from {next_ok:%d %b %Y}"
    return True, ""


def find_donors(db: Session, blood_group: str, location: str,
                exclude_ids: set[int] = frozenset(), max_distance_km: Optional[float] = None) -> list[dict]:
    """Available, eligible, compatible donors sorted nearest first (exact group first on ties)."""
    result = []
    for donor in db.query(Donor).filter(Donor.is_available == True).all():  # noqa: E712
        if donor.id in exclude_ids or not is_blood_compatible(donor.blood_group, blood_group):
            continue
        if not donor_eligibility(donor)[0]:
            continue
        dist = distance_km(donor, location)
        if max_distance_km is not None and dist > max_distance_km:
            continue
        result.append({
            "id": donor.id, "name": donor.name, "email": donor.email, "phone": donor.phone,
            "blood_group": donor.blood_group, "location": donor.location, "distance_km": dist,
            "donation_count": donor.donation_count,
        })
    result.sort(key=lambda d: (d["distance_km"], d["blood_group"] != blood_group.upper()))
    return result


# ================================ requests ================================

def derive_urgency(urgency: str, needed_by: Optional[datetime], settings: SystemSettings) -> str:
    """A deadline within `emergency_threshold` hours always means Critical."""
    if needed_by is not None and (needed_by - utcnow()).total_seconds() / 3600 <= settings.emergency_threshold:
        return "Critical"
    return urgency


def response_window_minutes(request: BloodRequest, settings: SystemSettings) -> int:
    """How long to wait for replies to a wave: half for Critical, and never more
    than half the time left before the deadline (so another wave still fits)."""
    minutes = settings.response_timeout
    if request.urgency == "Critical":
        minutes //= 2
    if request.needed_by:
        minutes = min(minutes, (request.needed_by - utcnow()).total_seconds() / 60 / 2)
    return max(5, int(minutes))


def create_request(db: Session, *, patient_id: str, hospital: str, blood_group: str, units: int, urgency: str,
                   requester_email: Optional[str] = None, requester_phone: Optional[str] = None,
                   needed_by: Optional[datetime] = None, notes: Optional[str] = None,
                   source: str = "form", slip_summary: Optional[str] = None) -> BloodRequest:
    """Validate and save a new request (status 'Screening'). Raises ValueError on bad input."""
    blood_group = (blood_group or "").strip().upper()
    urgency = (urgency or "").strip().capitalize()
    if blood_group not in VALID_BLOOD_GROUPS:
        raise ValueError(f"Invalid blood group '{blood_group}'.")
    if urgency not in VALID_URGENCIES:
        raise ValueError(f"Invalid urgency '{urgency}'. Use Critical, High, Medium or Low.")
    if not 1 <= int(units) <= 10:
        raise ValueError("Units must be between 1 and 10.")
    if not (requester_email or requester_phone):
        raise ValueError("A requester email or phone number is needed for updates.")
    if needed_by and needed_by <= utcnow():
        raise ValueError("The needed-by time is in the past.")

    settings = get_settings(db)
    final_urgency = derive_urgency(urgency, needed_by, settings)
    now = utcnow()
    request = BloodRequest(
        patient_id=patient_id or f"PT-{now:%H%M%S}", hospital=hospital.strip(), blood_group=blood_group,
        units_required=int(units), units_confirmed=0, urgency=final_urgency, status="Screening",
        requester_email=requester_email or None, requester_phone=requester_phone or None,
        needed_by=needed_by, notes=notes or None, source=source, slip_summary=slip_summary, created_at=now,
    )
    db.add(request)
    db.commit()
    db.refresh(request)

    text = f"Request created via {source}"
    if needed_by:
        text += f", needed by {format_pkt(needed_by)}"
    if final_urgency != urgency:
        text += f" (urgency raised {urgency} → Critical: deadline within {settings.emergency_threshold} h)"
    add_timeline(db, request.id, text)
    notify_ops(db, f"New request #{request.id}: {units} × {blood_group} at {hospital}.", "Request Intake")

    if request.requester_email:
        send_requester_confirmation_email(request.requester_email, request.id, blood_group, request.hospital,
                                          request.units_required, final_urgency, now, needed_by)
    return request


def open_request(db: Session, request: BloodRequest, by: str) -> None:
    """Screening passed (or operator approved): allow outreach."""
    if request.status in ("Screening", "Under Review"):
        request.status = "Active"
        db.commit()
        add_timeline(db, request.id, f"Request opened for donor outreach ({by})")


def hold_for_review(db: Session, request: BloodRequest, reason: str) -> None:
    request.status = "Under Review"
    db.commit()
    add_timeline(db, request.id, f"Held for operator review: {reason}")
    notify_ops(db, f"Request #{request.id} needs review: {reason}", "Review")


def notify_requester(db: Session, request: BloodRequest, subject: str, text: str, email: bool = True) -> None:
    """Short update to the requester by email and (if they have a phone) WhatsApp."""
    if email and request.requester_email:
        body = f"<p>{text}</p><p><a href='{tracking_link(request.id)}'>View live tracker</a></p>"
        send_html_email(request.requester_email, subject, get_base_html_template(subject, body))
    channels = enabled_channels(get_settings(db))
    if request.requester_phone and "whatsapp" in channels:
        send_whatsapp_text(db, request.requester_phone, f"BloodLink AI #{request.id}: {text}", request_id=request.id)


def escalate(db: Session, request: BloodRequest, reason: str, by: str) -> bool:
    """Mark Critical, alert operators, tell the requester. Only once per request."""
    if request.escalated_at is not None:
        return False
    request.urgency = "Critical"
    request.escalated_at = utcnow()
    db.commit()
    add_timeline(db, request.id, f"Escalated to Critical by {by}: {reason}")
    notify_ops(db, f"Request #{request.id} escalated: {reason}", "Escalation")
    if request.requester_email:
        send_requester_escalation_email(request.requester_email, request.id, request.blood_group, request.hospital,
                                        request.units_confirmed, request.units_required, reason, request.needed_by)
    return True


def expire_request(db: Session, request: BloodRequest) -> None:
    request.status = "Expired"
    for wave in request.waves:
        for o in wave.outreaches:
            if o.status == "Pending":
                o.status = "No Response"
    db.commit()
    add_timeline(db, request.id, f"Deadline {format_pkt(request.needed_by)} passed with "
                                 f"{request.units_confirmed}/{request.units_required} units. Outreach stopped.")
    notify_ops(db, f"Request #{request.id} expired at its deadline.", "Escalation")
    if request.requester_email:
        send_requester_expired_email(request.requester_email, request.id, request.blood_group, request.hospital,
                                     request.units_confirmed, request.units_required, request.needed_by)


def request_snapshot(db: Session, request: BloodRequest) -> dict:
    """Everything an agent (or the UI) needs to understand a request right now."""
    settings = get_settings(db)
    now = utcnow()
    contacted = {o.donor_id for w in request.waves for o in w.outreaches}
    pool = find_donors(db, request.blood_group, request.hospital, exclude_ids=contacted)

    waves = []
    for w in sorted(request.waves, key=lambda w: w.wave_number):
        waves.append({
            "wave": w.wave_number,
            "launched": format_pkt(w.launched_at),
            "minutes_ago": int((now - w.launched_at).total_seconds() // 60),
            "reason": w.reason,
            "donors": [{
                "name": o.donor.name, "blood_group": o.donor.blood_group,
                "distance_km": distance_km(o.donor, request.hospital), "status": o.status,
                "can_come_at": format_pkt(o.available_at) if o.available_at else None,
                "note": o.note,
            } for o in w.outreaches],
        })

    recent = (db.query(AILog).filter(AILog.request_id == request.id)
              .order_by(AILog.timestamp.desc()).limit(5).all())
    return {
        "request_id": request.id,
        "status": request.status,
        "blood_group": request.blood_group,
        "hospital": request.hospital,
        "urgency": request.urgency,
        "units_required": request.units_required,
        "units_confirmed": request.units_confirmed,
        "units_still_needed": max(0, request.units_required - request.units_confirmed),
        "notes": request.notes,
        "created": format_pkt(request.created_at),
        "now": format_pkt(now),
        "needed_by": format_pkt(request.needed_by) if request.needed_by else "not given",
        "minutes_until_deadline": int((request.needed_by - now).total_seconds() // 60) if request.needed_by else None,
        "already_escalated": request.escalated_at is not None,
        "waves": waves,
        "uncontacted_eligible_donors": {
            "total": len(pool),
            "within_5_km": sum(d["distance_km"] <= 5 for d in pool),
            "within_10_km": sum(d["distance_km"] <= 10 for d in pool),
            "within_20_km": sum(d["distance_km"] <= 20 for d in pool),
            "nearest_km": pool[0]["distance_km"] if pool else None,
        },
        "rules": {
            "default_wave_size": max(1, (request.units_required - request.units_confirmed) * settings.wave_multiplier),
            "max_wave_size": MAX_WAVE_SIZE,
            "waves_allowed": settings.max_waves + EXTRA_WAVES_FOR_AGENT,
            "normal_reply_window_minutes": response_window_minutes(request, settings),
        },
        "recent_ai_decisions": [f"{format_pkt(l.timestamp)} {l.agent_name}: {l.action_taken}" for l in recent],
    }


# ================================ outreach waves ================================

def _contact_donor(db: Session, donor: Donor, request: BloodRequest, outreach: DonorOutreach,
                   wave: OutreachWave, respond_by: datetime, channels: set[str]) -> None:
    if "email" in channels:
        send_donor_outreach_email(
            donor.email, donor.name, request.id, wave.id, donor.id, request.blood_group, request.hospital,
            request.urgency, request.needed_by, wave.wave_number, respond_by, outreach_id=outreach.id,
        )
    if "whatsapp" in channels:
        deadline = format_pkt(request.needed_by) if request.needed_by else "as soon as possible"
        ok, error = whatsapp.send_template(donor.phone, [donor.name, request.blood_group, request.hospital, deadline])
        summary = (f"[template] {donor.name}: {request.blood_group} needed at {request.hospital} by {deadline}. "
                   f"Can you donate?")
        status = "simulated" if error == "simulated" else ("sent" if ok else "failed")
        save_message(db, "whatsapp", "out", whatsapp.normalize_phone(donor.phone), summary,
                     donor.id, request.id, status, None if ok else error)


def launch_wave(request_id: int, size: Optional[int] = None, max_distance_km: Optional[float] = None,
                reason: str = "", by: str = "Outreach", force: bool = False) -> dict:
    """Contact the next batch of nearest eligible donors. Safe to call any time.

    force=False: refuses while the previous wave is still waiting for replies.
    force=True : operator override (also skips the wave-count limit).
    """
    with _WAVE_LOCK:
        db = SessionLocal()
        try:
            request = db.query(BloodRequest).filter(BloodRequest.id == request_id).first()
            if not request:
                return {"status": "error", "message": f"Request #{request_id} not found."}
            if request.status != "Active":
                return {"status": "skipped", "message": f"Request is {request.status}, not Active."}
            needed = request.units_required - request.units_confirmed
            if needed <= 0:
                return {"status": "skipped", "message": "All units are already secured."}

            settings = get_settings(db)
            now = utcnow()
            window = response_window_minutes(request, settings)
            waves = sorted(request.waves, key=lambda w: w.wave_number)

            if waves and not force:
                waiting_until = waves[-1].launched_at + timedelta(minutes=window)
                pending = sum(o.status == "Pending" for o in waves[-1].outreaches)
                if now < waiting_until and pending:
                    return {"status": "wave_in_progress", "message":
                            f"Wave {waves[-1].wave_number} is still waiting for {pending} replies "
                            f"until {format_pkt(waiting_until)}."}
            if not force and len(waves) >= settings.max_waves + EXTRA_WAVES_FOR_AGENT:
                return {"status": "limit_reached", "message": f"Already sent {len(waves)} waves; escalate instead."}

            contacted = {o.donor_id for w in waves for o in w.outreaches}
            pool = find_donors(db, request.blood_group, request.hospital, contacted, max_distance_km)
            if not pool:
                where = f" within {max_distance_km} km" if max_distance_km else ""
                return {"status": "no_donors", "message": f"No uncontacted eligible donors left{where}."}

            size = size or needed * settings.wave_multiplier
            size = max(1, min(int(size), MAX_WAVE_SIZE))
            chosen = pool[:size]

            wave = OutreachWave(request_id=request.id, wave_number=len(waves) + 1, launched_at=now,
                                status="Completed", reason=reason or None)
            db.add(wave)
            db.commit()
            db.refresh(wave)

            respond_by = now + timedelta(minutes=window)
            request.next_review_at = respond_by
            db.commit()

            channels = enabled_channels(settings)
            for d in chosen:
                outreach = DonorOutreach(wave_id=wave.id, donor_id=d["id"], status="Pending")
                db.add(outreach)
                db.commit()
                donor = db.query(Donor).get(d["id"])
                _contact_donor(db, donor, request, outreach, wave, respond_by, channels)

            names = ", ".join(f"{d['name']} ({d['distance_km']} km)" for d in chosen)
            add_timeline(db, request.id, f"Wave {wave.wave_number} sent to {len(chosen)} donors by {by}; "
                                         f"replies expected by {format_pkt(respond_by)}")
            notify_ops(db, f"Wave {wave.wave_number} for request #{request.id}: {len(chosen)} donors.", "Wave Launch")
            log_ai(db, by, f"Wave {wave.wave_number} → {names}" + (f". Reason: {reason}" if reason else ""), request.id)
            return {"status": "success", "wave_number": wave.wave_number, "donors_contacted": len(chosen),
                    "replies_expected_by": format_pkt(respond_by)}
        except Exception as e:
            db.rollback()
            print(f"[wave] request {request_id} failed: {e}")
            return {"status": "error", "message": str(e)}
        finally:
            db.close()


def launch_wave_async(request_id: int, **kwargs) -> None:
    threading.Thread(target=launch_wave, args=(request_id,), kwargs=kwargs, daemon=True, name="redline-worker").start()


# ================================ donor responses ================================

def find_donor_by_phone(db: Session, phone: str) -> Optional[Donor]:
    target = whatsapp.normalize_phone(phone)
    for donor in db.query(Donor).all():
        if whatsapp.normalize_phone(donor.phone) == target:
            return donor
    return None


def find_open_outreach(db: Session, donor_id: int) -> Optional[DonorOutreach]:
    """The donor's most recent outreach that still matters (open request, or donation not yet verified)."""
    rows = (db.query(DonorOutreach).join(OutreachWave).join(BloodRequest)
            .filter(DonorOutreach.donor_id == donor_id)
            .order_by(DonorOutreach.id.desc()).all())
    for o in rows:
        if o.wave.request.status in ("Active", "Fulfilled") and o.verification_status is None:
            return o
    return None


def record_donor_response(db: Session, outreach: DonorOutreach, decision: str,
                          available_at: Optional[datetime] = None, note: Optional[str] = None,
                          via: str = "link") -> dict:
    """decision: 'accept', 'decline' or 'maybe'. Applies every rule and sends the emails."""
    decision = decision.lower().strip()
    request = outreach.wave.request
    donor = outreach.donor
    now = utcnow()
    if decision not in ("accept", "decline", "maybe"):
        return {"status": "error", "message": "decision must be accept, decline or maybe"}

    if decision == "accept":
        if outreach.status == "Accepted":
            return {"status": "unchanged", "message": "Already accepted."}
        ok, why = donor_eligibility(donor)
        if not ok:
            return {"status": "not_eligible", "message": f"Donor cannot donate yet: {why}."}
        if request.status != "Active":
            outreach.status, outreach.responded_at = "Not Needed", now
            db.commit()
            return {"status": "not_needed", "message": f"Request is already {request.status.lower()}; not needed."}

        outreach.status, outreach.responded_at = "Accepted", now
        outreach.available_at, outreach.note = available_at, note or outreach.note
        request.units_confirmed += 1
        db.commit()
        when = f", can come {format_pkt(available_at)}" if available_at else ""
        add_timeline(db, request.id, f"{donor.name} accepted via {via}{when} "
                                     f"({request.units_confirmed}/{request.units_required} units)")
        notify_ops(db, f"{donor.name} accepted request #{request.id}.", "Accept")

        send_donor_acceptance_confirmation_email(donor.email, donor.name, request.id, request.blood_group,
                                                 request.hospital, now, request.needed_by)
        if request.requester_email:
            send_requester_donor_update_email(request.requester_email, request.id, donor.name, request.blood_group,
                                              request.hospital, request.units_confirmed, request.units_required,
                                              now, request.needed_by)
        if request.requester_phone:
            notify_requester(db, request, f"Donor confirmed for request #{request.id}",
                             f"{donor.name} ({donor.phone}) will donate{when}. "
                             f"{request.units_confirmed}/{request.units_required} units secured.", email=False)

        if request.units_confirmed >= request.units_required:
            request.status, request.fulfilled_at = "Fulfilled", now
            db.commit()
            add_timeline(db, request.id, "All units secured. Request fulfilled.")
            notify_ops(db, f"Request #{request.id} fulfilled.", "Complete")
            donors = [{"name": o.donor.name, "blood_group": o.donor.blood_group, "phone": o.donor.phone}
                      for w in request.waves for o in w.outreaches if o.status == "Accepted"]
            if request.requester_email:
                send_requester_fulfillment_summary_email(request.requester_email, request.id, request.blood_group,
                                                         request.hospital, request.units_required, donors,
                                                         now, request.needed_by)
        return {"status": "accepted", "units_confirmed": request.units_confirmed,
                "units_required": request.units_required, "request_status": request.status}

    if decision == "decline":
        was_accepted = outreach.status == "Accepted"
        outreach.status, outreach.responded_at, outreach.note = "Declined", now, note or outreach.note
        if was_accepted:  # donor cancels after saying yes
            request.units_confirmed = max(0, request.units_confirmed - 1)
            if request.status == "Fulfilled":
                request.status, request.fulfilled_at = "Active", None
        request.next_review_at = now  # let the coordinator re-plan now
        db.commit()
        add_timeline(db, request.id, f"{donor.name} {'cancelled' if was_accepted else 'declined'} via {via}"
                                     + (f": {note}" if note else ""))
        notify_ops(db, f"{donor.name} {'cancelled' if was_accepted else 'declined'} request #{request.id}.", "Reject")
        return {"status": "declined", "was_accepted_before": was_accepted}

    # maybe: donor can come later / has a condition
    outreach.status, outreach.responded_at = "Maybe", now
    outreach.available_at, outreach.note = available_at, note
    request.next_review_at = now
    db.commit()
    when = f" at {format_pkt(available_at)}" if available_at else ""
    add_timeline(db, request.id, f"{donor.name} might donate{when}" + (f": {note}" if note else ""))
    return {"status": "maybe_recorded"}


def record_verification(db: Session, outreach: DonorOutreach, completed: bool, actor: str) -> str:
    """Donation done or not. The first answer is final (repeated clicks change nothing)."""
    request, donor = outreach.wave.request, outreach.donor
    if outreach.verification_status:
        return f"Already recorded as {outreach.verification_status}."
    now = utcnow()
    if completed:
        outreach.verification_status = "Completed"
        donor.donation_count += 1
        donor.last_donation_date = to_pkt(now).date()
        db.commit()
        add_timeline(db, request.id, f"Donation by {donor.name} confirmed by {actor.lower()}.")
        next_ok = donor.last_donation_date + timedelta(days=DEFERRAL_DAYS)
        return f"Thank you! {donor.name}'s donation is recorded. Eligible again from {next_ok:%d %b %Y}."

    outreach.verification_status = "Failed"
    request.units_confirmed = max(0, request.units_confirmed - 1)
    reopened = request.status == "Fulfilled"
    if reopened:
        request.status, request.fulfilled_at = "Active", None
    request.next_review_at = now
    db.commit()
    add_timeline(db, request.id, f"{donor.name} did not donate ({actor.lower()} reported). Units decremented."
                                 + (" Request reopened." if reopened else ""))
    notify_ops(db, f"Request #{request.id}: {donor.name} did not donate. Outreach resumes.", "Escalation")
    return "Understood. The request is active again and more donors will be contacted." if request.status == "Active" \
        else "Thank you for letting us know."


def describe_request_for_requester(db: Session, request: BloodRequest) -> str:
    """Plain-language status used by the intake agent's status tool."""
    replies: dict[str, int] = {}
    for w in request.waves:
        for o in w.outreaches:
            replies[o.status] = replies.get(o.status, 0) + 1
    deadline = f"needed by {format_pkt(request.needed_by)} ({humanize_remaining(request.needed_by)})" \
        if request.needed_by else "no deadline given"
    return (f"Request #{request.id}: {request.status}, {request.units_confirmed}/{request.units_required} units "
            f"of {request.blood_group} secured at {request.hospital}; {deadline}; "
            f"{len(request.waves)} waves sent; donor replies: {replies or 'none yet'}.")
