"""Monitor loop: runs every MONITOR_INTERVAL_SECONDS in a background thread.

Each tick:
  1. Requests past their deadline           -> Expired, requester informed.
  2. Requests stuck in Screening (> 3 min)  -> opened anyway (never block an emergency).
  3. Active requests whose review time came -> the Coordinator Agent decides what to do.
  4. Donors who accepted a while ago        -> verification emails ("did the donation happen?").

All state is in the database, so a restart loses nothing. Single process only:
on Cloud Run use --min-instances=1 --no-cpu-throttling (see README).
"""
import threading
from datetime import timedelta

from app import config, services
from app.agents import coordinate
from app.database import SessionLocal
from app.email_utils import send_donor_verification_email, send_requester_verification_email
from app.models import BloodRequest, DonorOutreach, OutreachWave
from app.time_utils import utcnow

_tick_lock = threading.Lock()
_stop = threading.Event()


def run_monitor_tick() -> dict:
    """One pass. Returns what it did (also used by POST /api/monitor/tick and the tests)."""
    if not _tick_lock.acquire(blocking=False):
        return {"status": "busy"}
    summary = {"expired": [], "reviewed": [], "verifications_sent": 0}
    try:
        _expire_overdue(summary)
        _unstick_screening()
        _review_due_requests(summary)
        _send_due_verifications(summary)
    except Exception as e:
        print(f"[monitor] tick failed: {e}")
        summary["error"] = str(e)
    finally:
        _tick_lock.release()
    return summary


def _expire_overdue(summary: dict) -> None:
    db = SessionLocal()
    try:
        overdue = db.query(BloodRequest).filter(
            BloodRequest.status.in_(["Active", "Screening", "Under Review"]),
            BloodRequest.needed_by.isnot(None),
            BloodRequest.needed_by < utcnow(),
        ).all()
        for request in overdue:
            services.expire_request(db, request)
            services.log_ai(db, "Monitor", f"Expired request #{request.id}: deadline passed", request.id, "rules")
            summary["expired"].append(request.id)
    finally:
        db.close()


def _unstick_screening() -> None:
    db = SessionLocal()
    try:
        stuck = db.query(BloodRequest).filter(
            BloodRequest.status == "Screening",
            BloodRequest.created_at < utcnow() - timedelta(minutes=3),
        ).all()
        for request in stuck:
            services.open_request(db, request, "Monitor (screening timed out)")
            request.next_review_at = utcnow()   # coordinator will send the first wave
            db.commit()
    finally:
        db.close()


def _review_due_requests(summary: dict) -> None:
    db = SessionLocal()
    try:
        due = db.query(BloodRequest).filter(BloodRequest.status == "Active").all()
        due_ids = []
        for r in due:
            if r.units_confirmed >= r.units_required:
                continue
            if not r.waves and r.next_review_at is None:
                # First wave not sent yet (e.g. crash during start): do it now, no deliberation needed.
                if utcnow() - r.created_at > timedelta(minutes=1):
                    result = services.launch_wave(r.id, reason="First wave (monitor safety net).", by="Monitor")
                    if result["status"] != "success":
                        due_ids.append(r.id)
                continue
            if r.next_review_at is None or r.next_review_at <= utcnow():
                # Silent donors of finished waves count as "No Response"
                settings = services.get_settings(db)
                window = timedelta(minutes=services.response_window_minutes(r, settings))
                for w in r.waves:
                    if w.launched_at + window <= utcnow():
                        for o in w.outreaches:
                            if o.status == "Pending":
                                o.status = "No Response"
                db.commit()
                due_ids.append(r.id)
    finally:
        db.close()

    for request_id in due_ids:
        coordinate(request_id)          # the Coordinator Agent decides
        summary["reviewed"].append(request_id)


def _send_due_verifications(summary: dict) -> None:
    db = SessionLocal()
    try:
        settings = services.get_settings(db)
        cutoff = utcnow() - timedelta(minutes=settings.follow_up_delay)
        due = (db.query(DonorOutreach).join(OutreachWave)
               .filter(DonorOutreach.status == "Accepted",
                       DonorOutreach.verification_sent_at.is_(None),
                       DonorOutreach.responded_at <= cutoff)
               .all())
        for o in due:
            request, donor = o.wave.request, o.donor
            send_donor_verification_email(donor.email, donor.name, request.id, donor.id,
                                          hospital=request.hospital, accepted_at=o.responded_at)
            if request.requester_email:
                send_requester_verification_email(request.requester_email, request.id, donor.id,
                                                  donor.name, accepted_at=o.responded_at)
            if "whatsapp" in services.enabled_channels(settings):
                services.send_whatsapp_text(db, donor.phone,
                                            f"Assalam o Alaikum {donor.name}, did you donate blood for request "
                                            f"#{request.id} at {request.hospital}? Reply YES or NO.",
                                            donor.id, request.id)
            o.verification_sent_at = utcnow()
            db.commit()
            services.add_timeline(db, request.id, f"Verification requested for {donor.name}'s donation")
            summary["verifications_sent"] += 1
    finally:
        db.close()


def _loop() -> None:
    print(f"[monitor] running every {config.MONITOR_INTERVAL_SECONDS}s")
    while not _stop.wait(config.MONITOR_INTERVAL_SECONDS):
        result = run_monitor_tick()
        if result.get("expired") or result.get("reviewed") or result.get("verifications_sent"):
            print(f"[monitor] {result}")


def start_monitor() -> None:
    if config.DISABLE_MONITOR:
        print("[monitor] disabled (DISABLE_MONITOR). Call POST /api/monitor/tick from Cloud Scheduler.")
        return
    threading.Thread(target=_loop, daemon=True, name="monitor").start()


def stop_monitor() -> None:
    _stop.set()
