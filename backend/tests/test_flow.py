"""End-to-end tests. Run:  uv run pytest -q

No real LLM, email or WhatsApp is used:
  * without providers, agents use their rule-based fallbacks
  * a scripted fake LLM checks that ADK really executes the agents' tools
    and that the provider fallback chain works.
"""
import os
import re
import tempfile
import threading
import time
from datetime import date, timedelta

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["DISABLE_MONITOR"] = "1"
os.environ["LINK_SIGNING_SECRET"] = "test-secret"
os.environ["MCP_API_KEY"] = "test-mcp-key"
os.environ["ADMIN_EMAIL"] = ""
os.environ["ADMIN_PASSWORD"] = ""
os.environ["LLM_PROVIDERS"] = "[]"
for key in ("SMTP_USERNAME", "SMTP_PASSWORD", "WHATSAPP_TOKEN", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
    os.environ[key] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from google.adk.models.llm_response import LlmResponse  # noqa: E402
from google.genai import types  # noqa: E402

from app import agents, llm, services  # noqa: E402
from app.database import SessionLocal, reset_database  # noqa: E402
from app.email_utils import MOCK_EMAIL_INBOX  # noqa: E402
from app.fast_api_app import app  # noqa: E402
from app.models import BloodRequest, Donor, DonorOutreach, OutreachWave, get_coordinates_for_location  # noqa: E402
from app.scheduler import run_monitor_tick  # noqa: E402
from app.time_utils import utcnow  # noqa: E402

client = TestClient(app).__enter__()   # runs startup (creates tables)


@pytest.fixture(autouse=True)
def demo_donors():
    for t in threading.enumerate():      # let background work from the previous test finish
        if t.name == "redline-worker":
            t.join(timeout=15)
    MOCK_EMAIL_INBOX.clear()
    reset_database()
    db = SessionLocal()
    for i, (group, area) in enumerate([("O-", "korangi"), ("O+", "clifton"), ("O+", "malir"), ("A+", "dha"),
                                       ("O+", "saddar"), ("O-", "dha"), ("O+", "korangi"), ("O+", "liaquatabad")]):
        c = get_coordinates_for_location(area)
        db.add(Donor(name=f"Donor{i}", email=f"d{i}@example.com", phone=f"0300000000{i}", blood_group=group,
                     location=area, latitude=c["lat"], longitude=c["lon"]))
    db.add(Donor(name="Recent", email="r@example.com", phone="03111111111", blood_group="O-", location="dha",
                 last_donation_date=date.today() - timedelta(days=10)))
    db.commit()
    db.close()
    llm.MODEL._providers = []          # no LLM unless a test installs a fake one
    yield


def wait_for(fn, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        value = fn()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError("condition not met in time")


def create(units=2, urgency="Medium", minutes_ahead=90, **extra):
    needed = (utcnow() + timedelta(minutes=minutes_ahead)).isoformat() + "Z"
    r = client.post("/api/requests?email=family@example.com", json={
        "patient_id": "P1", "hospital": "Indus Hospital", "blood_group": "O+", "units_required": units,
        "urgency": urgency, "needed_by": needed, **extra})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def detail(rid):
    return client.get(f"/api/requests/{rid}").json()


def wait_wave1(rid):
    """Wave 1 is sent in the background; wait until every donor in it was contacted."""
    wait_for(lambda: any("Wave 1 sent" in t["event_content"] for t in detail(rid)["timeline"]))
    return detail(rid)   # fresh read: everything written before the timeline entry is now visible


def link_path(html, status):
    url = re.search(rf'href="([^"]+status={status})"', html).group(1).replace("&amp;", "&")
    return url.split("8000", 1)[1]


# ------------------------------------------------------------------ request lifecycle

def test_validation_rejects_bad_input():
    r = client.post("/api/requests?email=a@b.c", json={"patient_id": "P", "hospital": "X", "blood_group": "Z+",
                                                       "units_required": 1, "urgency": "High"})
    assert r.status_code == 422
    past = (utcnow() - timedelta(hours=1)).isoformat() + "Z"
    r = client.post("/api/requests?email=a@b.c", json={"patient_id": "P", "hospital": "X", "blood_group": "O+",
                                                       "units_required": 1, "urgency": "High", "needed_by": past})
    assert r.status_code == 422


def test_new_request_is_screened_then_first_wave_sent():
    rid = create()
    d = wait_wave1(rid)
    assert d["request"]["urgency"] == "Critical"                  # deadline within 2 h
    assert d["request"]["screening_verdict"] == "clear"
    assert d["request"]["created_at"].endswith("Z")
    names = [x["donor_name"] for x in d["waves"][0]["donors"]]
    assert len(names) == 6 and "Recent" not in names              # 2 units x 3, recent donor excluded
    assert any(a["agent_name"] == "Screening Agent" and a["model"] == "rules" for a in d["ai_decisions"])
    # first wave was also sent on WhatsApp (simulated) as a template
    assert any(m["channel"] == "whatsapp" and m["status"] == "simulated" for m in d["messages"])


def test_screening_holds_suspicious_request_until_operator_approves():
    rid = create(units=7)                                         # rule: 6+ units without a slip
    wait_for(lambda: detail(rid)["request"]["status"] == "Under Review")
    assert detail(rid)["waves"] == []
    assert client.post(f"/api/requests/{rid}/approve").status_code == 200
    wait_wave1(rid)


def test_signed_links_accept_and_cannot_be_forged():
    rid = create()
    wait_wave1(rid)
    mail = next(m for m in reversed(MOCK_EMAIL_INBOX) if f"request_id={rid}&" in m["body"] and "Accepted" in m["body"])
    assert "Please reply by" in mail["body"] and "Reply with a message" in mail["body"]
    path = link_path(mail["body"], "Accepted")
    assert client.get(re.sub(r"token=\w+", "token=forged", path)).status_code == 403
    assert "Thank you" in client.get(path).text
    assert "Already answered" in client.get(path).text
    assert detail(rid)["request"]["units_confirmed"] == 1


def test_donor_free_text_reply_on_whatsapp_uses_fallback_rules_without_llm():
    rid = create()
    d = wait_wave1(rid)
    phone = d["waves"][0]["donors"][0]["phone"]
    r = client.post("/api/whatsapp/simulate", data={"phone": phone, "text": "haan main aa jaunga"})
    assert "Thank you" in r.json()["reply"]
    assert detail(rid)["request"]["units_confirmed"] == 1


def test_monitor_reviews_due_request_and_never_recontacts_donors():
    rid = create()
    wait_wave1(rid)
    db = SessionLocal()
    request = db.query(BloodRequest).get(rid)
    request.waves[0].launched_at = utcnow() - timedelta(hours=1)
    request.next_review_at = utcnow() - timedelta(minutes=1)
    db.commit()
    db.close()
    summary = run_monitor_tick()
    assert rid in summary["reviewed"]
    d = detail(rid)
    assert len(d["waves"]) == 2
    first = {x["donor_name"] for x in d["waves"][0]["donors"]}
    assert not first & {x["donor_name"] for x in d["waves"][1]["donors"]}
    assert all(x["status"] == "No Response" for x in d["waves"][0]["donors"])


def test_verification_once_and_expiry():
    rid = create()
    wait_wave1(rid)
    db = SessionLocal()
    outreach = db.query(DonorOutreach).join(OutreachWave).filter(OutreachWave.request_id == rid).first()
    services.record_donor_response(db, outreach, "accept")
    outreach.responded_at = utcnow() - timedelta(hours=3)
    donor_id = outreach.donor_id
    db.commit()
    db.close()
    assert run_monitor_tick()["verifications_sent"] == 1
    assert run_monitor_tick()["verifications_sent"] == 0
    mail = next(m for m in reversed(MOCK_EMAIL_INBOX) if "actor=Requester" in m["body"] and f"request_id={rid}&" in m["body"])
    path = link_path(mail["body"], "Completed")
    client.get(path)
    client.get(path)
    with SessionLocal() as db:
        assert db.query(Donor).get(donor_id).donation_count == 1
        db.query(BloodRequest).get(rid).needed_by = utcnow() - timedelta(minutes=1)
        db.commit()
    assert rid in run_monitor_tick()["expired"]


def test_mcp_endpoint_requires_api_key():
    assert client.post("/mcp/", json={}).status_code == 401


# ------------------------------------------------------------------ real agent behaviour (fake LLM)

class FakeProvider:
    """Stands in for an LLM provider: returns scripted responses, or fails."""

    def __init__(self, name, script=None, fail=False):
        self.model, self.vision, self.blocked = name, False, False
        self.script, self.fail, self.calls = list(script or []), fail, 0
        self.llm = self

    def available(self):
        return not self.blocked

    def block(self, _error):
        self.blocked = True

    async def generate_content_async(self, request, stream=False):
        self.calls += 1
        if self.fail:
            raise RuntimeError("429 rate limit exceeded")
        yield self.script.pop(0)


def tool_call(name, **args):
    return LlmResponse(content=types.Content(role="model", parts=[
        types.Part(function_call=types.FunctionCall(name=name, args=args))]))


def text(value):
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=value)]))


def test_coordinator_agent_decides_via_tools_and_falls_back_across_providers():
    rid = create(units=1, minutes_ahead=600)
    wait_wave1(rid)
    broken = FakeProvider("gemini/broken", fail=True)
    working = FakeProvider("groq/fake", script=[
        tool_call("wait_and_review", minutes=20, reason="Two donors said maybe for this evening."),
        text("Waiting 20 minutes: maybe-donors can arrive before the deadline."),
    ])
    llm.MODEL._providers = [broken, working]

    agents.coordinate(rid)

    assert broken.calls == 1 and working.calls == 2              # failed over from Gemini to Groq
    d = detail(rid)
    decision = next(a for a in d["ai_decisions"] if a["agent_name"] == "Coordinator Agent")
    assert decision["model"] == "groq/fake" and "Waiting 20 minutes" in decision["action_taken"]
    assert len(d["waves"]) == 1                                   # it chose to wait, not to spam donors


def test_donor_reply_agent_records_maybe_with_time():
    rid = create(units=1, minutes_ahead=600)
    d = wait_wave1(rid)
    phone = d["waves"][0]["donors"][0]["phone"]
    llm.MODEL._providers = [FakeProvider("gemini/fake", script=[
        tool_call("record_reply", decision="maybe", can_come_at="2030-01-01T18:00", note="after office"),
        text("Shukriya! Hum ne note kar liya ke aap shaam 6 baje aa sakte hain."),
    ])]
    reply = client.post("/api/whatsapp/simulate", data={"phone": phone, "text": "office ke baad 6 baje aa sakta hoon"})
    assert "Shukriya" in reply.json()["reply"]
    donor = detail(rid)["waves"][0]["donors"][0]
    assert donor["status"] == "Maybe" and donor["note"] == "after office" and donor["available_at"]


def test_intake_agent_creates_request_from_chat_with_requester_email_from_session():
    llm.MODEL._providers = [FakeProvider("gemini/fake", script=[
        tool_call("create_blood_request", patient_id="PT-12345", blood_group="b+", hospital="Aga Khan Hospital",
                  units=1, urgency="High", needed_by="2030-01-01T17:00", notes="surgery"),
        text("Request #1 created: 1 unit B+ at Aga Khan Hospital."),
    ])]
    r = client.post("/api/chat", json={"message": "B+ chahiye Aga Khan mein kal 5 baje", "email": "fam@example.com"})
    body = r.json()
    assert body["status"] == "success" and body["model"] == "gemini/fake"
    with SessionLocal() as db:
        request = db.query(BloodRequest).order_by(BloodRequest.id.desc()).first()
        assert request.requester_email == "fam@example.com"     # taken from session, not from the LLM
        assert request.blood_group == "B+" and request.source == "chat"


def test_mcp_endpoint_lists_tools_with_key():
    r = client.post("/mcp/", headers={"Authorization": "Bearer test-mcp-key",
                                      "Accept": "application/json, text/event-stream"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    assert r.status_code == 200, r.text
    assert "send_outreach_wave" in r.text and "list_active_requests" in r.text


def test_admin_auth_and_public_tracking(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAIL", "bloodlinkadmin@tayyab.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "tayyabBloodLink")

    # Protected operator endpoints reject unauthenticated callers
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/requests").status_code == 401
    assert client.get("/api/donors").status_code == 401

    # Public intake & tracking work without auth
    rid = create()
    wait_for(lambda: any("Wave 1 sent" in t["event_content"]
                         for t in client.get(f"/api/track/{rid}").json().get("timeline", [])))
    track = client.get(f"/api/track/{rid}")
    assert track.status_code == 200
    body = track.json()
    assert body["request"]["id"] == rid
    assert body["request"]["requester_email"] is None
    assert body["waves"][0]["donors"][0]["phone"] == ""

    # Wrong credentials fail
    bad = client.post("/api/auth/login", json={"email": "bloodlinkadmin@tayyab.com", "password": "wrong"})
    assert bad.status_code == 401

    # Valid credentials issue a working Bearer token
    ok = client.post("/api/auth/login", json={"email": "bloodlinkadmin@tayyab.com", "password": "tayyabBloodLink"})
    assert ok.status_code == 200
    token = ok.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/auth/me", headers=headers).status_code == 200
    assert client.get("/api/dashboard", headers=headers).status_code == 200
    assert client.get(f"/api/requests/{rid}", headers=headers).status_code == 200

