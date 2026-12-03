"""WhatsApp Cloud API (Meta) - send messages and read incoming webhooks.

Rules from Meta you need to know:
  * The FIRST message to someone must be an approved *template*
    (we use WHATSAPP_TEMPLATE_NAME, see README for the text to submit).
  * After the person replies, you may send normal text for 24 hours (free).
  * The free test number can only message numbers you verified in Meta.

If WHATSAPP_TOKEN is empty, nothing is sent: messages are printed and kept in
SIMULATED_LOG so the demo still works.
"""
import hashlib
import hmac
import re
from datetime import datetime, timezone

import httpx

from app import config

SIMULATED_LOG: list[dict] = []
GRAPH_URL = f"https://graph.facebook.com/{config.WHATSAPP_API_VERSION}"


def is_configured() -> bool:
    return bool(config.WHATSAPP_TOKEN and config.WHATSAPP_PHONE_NUMBER_ID)


def normalize_phone(phone: str) -> str:
    """'0300-1234567' / '+92 300 1234567' -> '923001234567' (international, digits only)."""
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("0"):           # local Pakistani format
        digits = "92" + digits[1:]
    return digits


def _post(payload: dict) -> tuple[bool, str]:
    """Send one message. Returns (ok, error_text)."""
    to = payload["to"]
    if not is_configured():
        SIMULATED_LOG.append({"to": to, "payload": payload, "timestamp": datetime.now(timezone.utc).isoformat()})
        print(f"[WhatsApp simulated] to {to}: {payload.get('text') or payload.get('template', {}).get('name')}")
        return True, "simulated"
    try:
        r = httpx.post(
            f"{GRAPH_URL}/{config.WHATSAPP_PHONE_NUMBER_ID}/messages",
            headers={"Authorization": f"Bearer {config.WHATSAPP_TOKEN}"},
            json={"messaging_product": "whatsapp", **payload},
            timeout=15,
        )
        if r.status_code >= 400:
            return False, r.text[:300]
        return True, ""
    except httpx.HTTPError as e:
        return False, str(e)[:300]


def send_text(phone: str, text: str) -> tuple[bool, str]:
    """Free-form text. Only delivered within 24 h after the person last messaged us."""
    return _post({"to": normalize_phone(phone), "type": "text", "text": {"body": text[:4000]}})


def send_template(phone: str, body_params: list[str]) -> tuple[bool, str]:
    """Approved template message (needed to start a conversation)."""
    return _post({
        "to": normalize_phone(phone),
        "type": "template",
        "template": {
            "name": config.WHATSAPP_TEMPLATE_NAME,
            "language": {"code": config.WHATSAPP_TEMPLATE_LANG},
            "components": [{
                "type": "body",
                "parameters": [{"type": "text", "text": str(p)[:200]} for p in body_params],
            }],
        },
    })


def download_media(media_id: str) -> tuple[bytes, str] | None:
    """Download an image the user sent us. Returns (bytes, mime_type)."""
    if not is_configured():
        return None
    headers = {"Authorization": f"Bearer {config.WHATSAPP_TOKEN}"}
    try:
        meta = httpx.get(f"{GRAPH_URL}/{media_id}", headers=headers, timeout=15).json()
        data = httpx.get(meta["url"], headers=headers, timeout=30)
        return data.content, meta.get("mime_type", "image/jpeg")
    except (httpx.HTTPError, KeyError, ValueError) as e:
        print(f"[WhatsApp] media download failed: {e}")
        return None


def signature_is_valid(raw_body: bytes, signature_header: str | None) -> bool:
    """Checks Meta's X-Hub-Signature-256 header. Skipped if no app secret is configured."""
    if not config.WHATSAPP_APP_SECRET:
        return True
    expected = "sha256=" + hmac.new(config.WHATSAPP_APP_SECRET.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header or "")


def parse_incoming(payload: dict) -> list[dict]:
    """Turn a webhook payload into simple dicts: {phone, name, text, image_id}."""
    messages = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            names = {c.get("wa_id"): c.get("profile", {}).get("name", "") for c in value.get("contacts", [])}
            for m in value.get("messages", []):
                kind = m.get("type")
                text, image_id = "", None
                if kind == "text":
                    text = m["text"].get("body", "")
                elif kind == "button":                      # quick-reply button on a template
                    text = m["button"].get("text", "")
                elif kind == "interactive":
                    reply = m["interactive"].get("button_reply") or m["interactive"].get("list_reply") or {}
                    text = reply.get("title", "")
                elif kind == "image":
                    image_id = m["image"].get("id")
                    text = m["image"].get("caption", "")
                else:
                    text = f"[{kind} message]"
                messages.append({"phone": m.get("from", ""), "name": names.get(m.get("from"), ""),
                                 "text": text, "image_id": image_id})
    return messages
