"""Email sending + HTML templates.

All user-supplied text is HTML-escaped and all dates are shown in PKT.
Without SMTP credentials, emails are only stored in MOCK_EMAIL_INBOX
(visible at GET /api/notifications/emails).
"""
import hmac
import hashlib
import smtplib
from html import escape
from email.message import EmailMessage
from datetime import datetime
from typing import Optional

from app import config
from app.time_utils import utcnow, format_pkt, humanize_remaining

MOCK_EMAIL_INBOX: list[dict] = []
BASE_API_URL = config.BASE_API_URL


# --- Signed links ---------------------------------------------------------------
# Accept/decline/verify links change real data, so each carries an HMAC token.
# Without it anyone could change donor_id in the URL and answer for someone else.

def sign_link(*parts) -> str:
    msg = ":".join(str(p) for p in parts).encode()
    return hmac.new(config.LINK_SIGNING_SECRET.encode(), msg, hashlib.sha256).hexdigest()[:32]


def verify_link(token: Optional[str], *parts) -> bool:
    return bool(token) and hmac.compare_digest(token, sign_link(*parts))


def tracking_link(request_id: int) -> str:
    return f"{config.FRONTEND_URL}/track/{request_id}"


def reply_link(outreach_id: int) -> str:
    """Page where a donor can type a free-text reply that the Donor Reply Agent reads."""
    return f"{BASE_API_URL}/api/donor-reply/{outreach_id}?token={sign_link('reply', outreach_id)}"


def get_base_html_template(title: str, content: str) -> str:
    """Returns a beautiful HTML template using modern typography and HSL colors."""
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>{title}</title>
        <style>
            body {{
                font-family: 'Outfit', 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
                background-color: #f7fafc;
                margin: 0;
                padding: 0;
                color: #2d3748;
            }}
            .container {{
                max-width: 600px;
                margin: 40px auto;
                background: #ffffff;
                border-radius: 16px;
                box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.05), 0 8px 10px -6px rgba(0, 0, 0, 0.05);
                overflow: hidden;
                border: 1px solid #edf2f7;
            }}
            .header {{
                background: linear-gradient(135deg, #e53e3e 0%, #b83280 100%);
                padding: 30px 40px;
                text-align: center;
                color: #ffffff;
            }}
            .header h1 {{
                margin: 0;
                font-size: 26px;
                font-weight: 700;
                letter-spacing: -0.5px;
            }}
            .content {{
                padding: 40px;
                line-height: 1.7;
                font-size: 16px;
            }}
            .card {{
                background-color: #f7fafc;
                border-radius: 12px;
                padding: 24px;
                margin: 24px 0;
                border: 1px solid #e2e8f0;
            }}
            .card-title {{
                font-weight: 700;
                color: #e53e3e;
                margin-top: 0;
                margin-bottom: 16px;
                font-size: 18px;
            }}
            .card-row {{
                display: flex;
                justify-content: space-between;
                margin-bottom: 10px;
                border-bottom: 1px dashed #edf2f7;
                padding-bottom: 8px;
            }}
            .card-row:last-child {{
                border-bottom: none;
                padding-bottom: 0;
                margin-bottom: 0;
            }}
            .label {{
                font-weight: 600;
                color: #718096;
            }}
            .value {{
                color: #2d3748;
                font-weight: 700;
            }}
            .btn-group {{
                margin-top: 32px;
                text-align: center;
                display: flex;
                justify-content: center;
                gap: 16px;
            }}
            .btn {{
                display: inline-block;
                padding: 14px 28px;
                font-size: 15px;
                font-weight: 700;
                text-decoration: none;
                border-radius: 10px;
                transition: transform 0.2s, box-shadow 0.2s;
            }}
            .btn-primary {{
                background: linear-gradient(135deg, #e53e3e 0%, #c53030 100%);
                color: #ffffff !important;
                box-shadow: 0 4px 14px 0 rgba(229, 62, 62, 0.4);
            }}
            .btn-secondary {{
                background-color: #edf2f7;
                color: #4a5568 !important;
                border: 1px solid #cbd5e0;
            }}
            .footer {{
                background-color: #f7fafc;
                padding: 24px 40px;
                text-align: center;
                font-size: 13px;
                color: #a0aec0;
                border-top: 1px solid #edf2f7;
            }}
            .footer a {{
                color: #e53e3e;
                text-decoration: none;
                font-weight: 600;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>BloodLink AI Dispatcher</h1>
            </div>
            <div class="content">
                {content}
            </div>
            <div class="footer">
                Sent {format_pkt(utcnow())}<br>
                This is an automated request by BloodLink AI Blood Donation Network.<br>
                Need help? Just reply to this email.
            </div>
        </div>
    </body>
    </html>
    """



MOCK_EMAIL_INBOX = []


def send_html_email(to_email: str, subject: str, html_body: str) -> bool:
    """Send an HTML email over SMTP (SSL). Always keeps a copy in the mock inbox."""
    MOCK_EMAIL_INBOX.append({
        "id": len(MOCK_EMAIL_INBOX) + 1,
        "to": to_email,
        "subject": subject,
        "body": html_body,
        "sent_at": utcnow().isoformat() + "Z",
    })
    if not to_email:
        return False
    if not config.SMTP_USERNAME or not config.SMTP_PASSWORD:
        print(f"[email simulated] to {to_email}: {subject}")
        return True
    try:
        msg = EmailMessage()
        msg["From"] = config.SMTP_SENDER
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.add_alternative(html_body, subtype="html")
        with smtplib.SMTP_SSL(config.SMTP_SERVER, config.SMTP_PORT) as smtp:
            smtp.login(config.SMTP_USERNAME, config.SMTP_PASSWORD)
            smtp.send_message(msg)
        return True
    except Exception as e:
        print(f"[email] failed to send to {to_email}: {e}")
        return False


# --- High-Level Templates ---
# All user-supplied text (names, hospital, notes) is HTML-escaped. All dates are
# rendered in PKT via app.time_utils.format_pkt.

def _row(label: str, value: str, style: str = "") -> str:
    style_attr = f' style="{style}"' if style else ""
    return (
        f'<div class="card-row"><span class="label">{label}</span>'
        f'<span class="value"{style_attr}>{value}</span></div>'
    )


def _deadline_rows(needed_by: Optional[datetime]) -> str:
    if not needed_by:
        return ""
    return _row(
        "Needed by:",
        f"{format_pkt(needed_by)}<br><small>({humanize_remaining(needed_by)})</small>",
        "color: #e53e3e;",
    )


def _buttons(*links) -> str:
    html = "".join(
        f'<a href="{href}" class="btn {cls}">{label}</a>' for href, label, cls in links
    )
    return f'<div class="btn-group">{html}</div>'


def send_donor_outreach_email(donor_email: str, donor_name: str, request_id: int, wave_id: int, donor_id: int,
                              blood_group: str, hospital: str, urgency: str,
                              needed_by: Optional[datetime] = None, wave_number: Optional[int] = None,
                              respond_by: Optional[datetime] = None, outreach_id: Optional[int] = None) -> bool:
    """Outreach email to a matched donor with signed Accept/Decline links."""
    subject = f"🚨 {urgency.upper()}: {blood_group} blood needed at {hospital}"
    if needed_by:
        subject += f" by {format_pkt(needed_by, with_weekday=False)}"

    token = sign_link("outreach", request_id, wave_id, donor_id)
    base = (f"{BASE_API_URL}/api/interactions/outreach-response?request_id={request_id}"
            f"&wave_id={wave_id}&donor_id={donor_id}&token={token}")

    rows = [
        _row("Request:", f"#{request_id}" + (f" · Wave {wave_number}" if wave_number else "")),
        _row("Hospital:", escape(hospital)),
        _row("Required Group:", escape(blood_group), "color: #e53e3e; font-size: 18px;"),
        _row("Urgency:", escape(urgency), "color: #e53e3e;"),
        _deadline_rows(needed_by),
    ]
    if respond_by:
        rows.append(_row("Please reply by:", format_pkt(respond_by)))

    content = f"""
    <p>Hello <strong>{escape(donor_name)}</strong>,</p>
    <p>A patient urgently needs <strong>{escape(blood_group)}</strong> blood and your profile is a compatible match nearby.</p>
    <div class="card"><h3 class="card-title">Blood request details</h3>{''.join(rows)}</div>
    <p>Can you donate? If we don't hear back in time, our agent will contact the next group of donors.</p>
    {_buttons((base + "&status=Accepted", "Yes, I can donate", "btn-primary"),
              (base + "&status=Declined", "No, I am unavailable", "btn-secondary"))}
    {f'<p style="text-align:center;margin-top:20px;">Can only come later, or have a question? <a href="{reply_link(outreach_id)}">Reply with a message</a> (English or Urdu).</p>' if outreach_id else ""}
    """
    return send_html_email(donor_email, subject, get_base_html_template(subject, content))


def send_requester_confirmation_email(requester_email: str, request_id: int, blood_group: str, hospital: str,
                                      units: int, urgency: Optional[str] = None,
                                      created_at: Optional[datetime] = None,
                                      needed_by: Optional[datetime] = None) -> bool:
    """Confirmation to the requester with a live tracking link."""
    subject = f"🩸 Request #{request_id} received — {blood_group} at {hospital}"
    rows = [
        _row("Request ID:", f"#{request_id}"),
        _row("Submitted:", format_pkt(created_at or utcnow())),
        _row("Hospital:", escape(hospital)),
        _row("Blood Group:", escape(blood_group)),
        _row("Units Needed:", f"{units} unit(s)"),
    ]
    if urgency:
        rows.append(_row("Urgency:", escape(urgency)))
    rows.append(_deadline_rows(needed_by))

    content = f"""
    <p>Hello,</p>
    <p>Your blood request has been received. Our agents are matching compatible donors near the hospital and contacting them in waves. You will get an email each time a donor confirms.</p>
    <div class="card"><h3 class="card-title">Request Summary</h3>{''.join(rows)}</div>
    <p>Track live progress here:</p>
    {_buttons((tracking_link(request_id), "View Live Progress Tracker", "btn-primary"))}
    """
    return send_html_email(requester_email, subject, get_base_html_template(subject, content))


def send_requester_donor_update_email(requester_email: str, request_id: int, donor_name: str, blood_group: str,
                                      hospital: str, units_confirmed: int, units_required: int,
                                      accepted_at: Optional[datetime] = None,
                                      needed_by: Optional[datetime] = None) -> bool:
    """Email update when a donor accepts a request."""
    subject = f"✅ Donor confirmed for Request #{request_id} ({units_confirmed}/{units_required} units)"
    rows = [
        _row("Donor:", escape(donor_name)),
        _row("Confirmed at:", format_pkt(accepted_at or utcnow())),
        _row("Blood Group:", escape(blood_group)),
        _row("Hospital:", escape(hospital)),
        _row("Units Secured:", f"{units_confirmed} / {units_required}"),
        _deadline_rows(needed_by),
    ]
    content = f"""
    <p>Hello,</p>
    <p>A matched donor has confirmed for your blood request.</p>
    <div class="card"><h3 class="card-title">Donor Secured</h3>{''.join(rows)}</div>
    {_buttons((tracking_link(request_id), "View Live Tracker", "btn-primary"))}
    """
    return send_html_email(requester_email, subject, get_base_html_template(subject, content))


def send_donor_acceptance_confirmation_email(donor_email: str, donor_name: str, request_id: int, blood_group: str,
                                             hospital: str, accepted_at: Optional[datetime] = None,
                                             needed_by: Optional[datetime] = None) -> bool:
    """Tells the donor exactly where and by when to go after they accept."""
    subject = f"🙏 Thank you {donor_name} — please donate at {hospital}"
    if needed_by:
        subject += f" by {format_pkt(needed_by, with_weekday=False)}"
    rows = [
        _row("Request:", f"#{request_id}"),
        _row("You confirmed at:", format_pkt(accepted_at or utcnow())),
        _row("Hospital:", escape(hospital)),
        _row("Blood Group:", escape(blood_group)),
        _deadline_rows(needed_by),
    ]
    content = f"""
    <p>Hello <strong>{escape(donor_name)}</strong>,</p>
    <p>Thank you for agreeing to donate. The patient's family has been sent your name and phone number so they can coordinate with you.</p>
    <div class="card"><h3 class="card-title">Where and when</h3>{''.join(rows)}</div>
    <p>Please carry your CNIC and go to the hospital blood bank. We will email you afterwards to confirm the donation was completed.</p>
    """
    return send_html_email(donor_email, subject, get_base_html_template(subject, content))


def send_requester_fulfillment_summary_email(requester_email: str, request_id: int, blood_group: str, hospital: str,
                                             units_required: int, donor_list: list[dict],
                                             fulfilled_at: Optional[datetime] = None,
                                             needed_by: Optional[datetime] = None) -> bool:
    """Final summary when all units are secured."""
    subject = f"🎉 Request #{request_id} fulfilled — donor contact details"
    donor_rows = "".join(
        _row("Donor:", f"{escape(str(d.get('name', 'Unknown')))} ({escape(str(d.get('blood_group', 'N/A')))})")
        + _row("Contact:", escape(str(d.get("phone", "N/A"))))
        for d in donor_list
    )
    rows = [
        _row("Request ID:", f"#{request_id}"),
        _row("All units secured at:", format_pkt(fulfilled_at or utcnow())),
        _row("Hospital:", escape(hospital)),
        _row("Blood Group:", escape(blood_group)),
        _row("Units Required:", str(units_required)),
        _deadline_rows(needed_by),
        donor_rows,
    ]
    content = f"""
    <p>Hello,</p>
    <p>All required units have been secured. Please coordinate with the donor(s) below:</p>
    <div class="card"><h3 class="card-title">Fulfillment Summary</h3>{''.join(rows)}</div>
    <p>We will follow up after the donation to verify it was completed.</p>
    """
    return send_html_email(requester_email, subject, get_base_html_template(subject, content))


def send_requester_escalation_email(requester_email: str, request_id: int, blood_group: str, hospital: str,
                                    units_confirmed: int, units_required: int, reason: str,
                                    needed_by: Optional[datetime] = None) -> bool:
    """Warns the requester that automated outreach could not secure enough donors."""
    subject = f"⚠️ Request #{request_id} escalated — more donors needed"
    rows = [
        _row("Request ID:", f"#{request_id}"),
        _row("Escalated at:", format_pkt(utcnow())),
        _row("Hospital:", escape(hospital)),
        _row("Blood Group:", escape(blood_group)),
        _row("Units Secured:", f"{units_confirmed} / {units_required}"),
        _deadline_rows(needed_by),
    ]
    content = f"""
    <p>Hello,</p>
    <p><strong>{escape(reason)}</strong></p>
    <p>Your request is now marked <strong>Critical</strong> and our operators have been alerted. We also recommend contacting the hospital blood bank and asking family and friends with a compatible blood group to donate.</p>
    <div class="card"><h3 class="card-title">Current status</h3>{''.join(rows)}</div>
    {_buttons((tracking_link(request_id), "View Live Tracker", "btn-primary"))}
    """
    return send_html_email(requester_email, subject, get_base_html_template(subject, content))


def send_requester_expired_email(requester_email: str, request_id: int, blood_group: str, hospital: str,
                                 units_confirmed: int, units_required: int,
                                 needed_by: Optional[datetime] = None) -> bool:
    """Sent when the needed-by deadline passes before the request was fulfilled."""
    subject = f"⏰ Request #{request_id} passed its deadline"
    rows = [
        _row("Request ID:", f"#{request_id}"),
        _deadline_rows(needed_by) or _row("Needed by:", "Not specified"),
        _row("Hospital:", escape(hospital)),
        _row("Blood Group:", escape(blood_group)),
        _row("Units Secured:", f"{units_confirmed} / {units_required}"),
    ]
    content = f"""
    <p>Hello,</p>
    <p>The deadline for this request has passed, so we have stopped contacting new donors. Donors who already confirmed are still listed on the tracker.</p>
    <div class="card"><h3 class="card-title">Final status</h3>{''.join(rows)}</div>
    <p>If blood is still needed, please submit a new request with an updated date and time.</p>
    {_buttons((tracking_link(request_id), "View Tracker", "btn-primary"))}
    """
    return send_html_email(requester_email, subject, get_base_html_template(subject, content))


def _verification_links(actor: str, request_id: int, donor_id: int):
    token = sign_link("verify", actor, request_id, donor_id)
    base = (f"{BASE_API_URL}/api/interactions/verification-response?actor={actor}"
            f"&request_id={request_id}&donor_id={donor_id}&token={token}")
    return base + "&status=Completed", base + "&status=Failed"


def send_donor_verification_email(donor_email: str, donor_name: str, request_id: int, donor_id: int,
                                  hospital: Optional[str] = None,
                                  accepted_at: Optional[datetime] = None) -> bool:
    """Asks the donor to confirm the donation was completed."""
    subject = f"🩸 Did you complete your donation for Request #{request_id}?"
    yes_link, no_link = _verification_links("Donor", request_id, donor_id)
    when = f" on {format_pkt(accepted_at)}" if accepted_at else ""
    where = f" at <strong>{escape(hospital)}</strong>" if hospital else ""
    content = f"""
    <p>Hello <strong>{escape(donor_name)}</strong>,</p>
    <p>You agreed{when} to donate blood{where} for Request #{request_id}. Please confirm whether the donation was completed so we can update the records.</p>
    {_buttons((yes_link, "Yes, I donated", "btn-primary"), (no_link, "No, I couldn't donate", "btn-secondary"))}
    """
    return send_html_email(donor_email, subject, get_base_html_template(subject, content))


def send_requester_verification_email(requester_email: str, request_id: int, donor_id: int, donor_name: str,
                                      accepted_at: Optional[datetime] = None) -> bool:
    """Asks the requester to confirm the donor actually showed up."""
    subject = f"🩸 Did {donor_name} donate for Request #{request_id}?"
    yes_link, no_link = _verification_links("Requester", request_id, donor_id)
    when = f" (confirmed {format_pkt(accepted_at)})" if accepted_at else ""
    content = f"""
    <p>Hello,</p>
    <p>Please confirm whether <strong>{escape(donor_name)}</strong>{when} completed their blood donation for your request. If they did not, we will automatically resume outreach to other donors.</p>
    {_buttons((yes_link, "Yes, they donated", "btn-primary"), (no_link, "No, they did not show up", "btn-secondary"))}
    """
    return send_html_email(requester_email, subject, get_base_html_template(subject, content))
