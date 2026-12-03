"""Simple HMAC-signed bearer token authentication for operator endpoints."""
import base64
import hashlib
import hmac
import json
import os
import time
from typing import Optional

from fastapi import HTTPException, Request

from app import config

TOKEN_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days


def _admin_credentials() -> tuple[str, str]:
    """Read current admin email/password (respects env overrides in tests)."""
    email = os.getenv("ADMIN_EMAIL", config.ADMIN_EMAIL).strip()
    password = os.getenv("ADMIN_PASSWORD", config.ADMIN_PASSWORD)
    return email, password


def _signing_key() -> bytes:
    _, password = _admin_credentials()
    secret = os.getenv("AUTH_SECRET", config.AUTH_SECRET) or config.LINK_SIGNING_SECRET
    # Mix in the configured password so changing ADMIN_PASSWORD invalidates prior tokens.
    return hashlib.sha256(f"{secret}:{password}".encode("utf-8")).digest()


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def verify_admin_credentials(email: str, password: str) -> bool:
    """Constant-time check against configured ADMIN_EMAIL and ADMIN_PASSWORD."""
    expected_email, expected_password = _admin_credentials()
    if not expected_email or not expected_password:
        return False
    email_ok = hmac.compare_digest(email.strip().lower(), expected_email.lower())
    pass_ok = hmac.compare_digest(password, expected_password)
    return email_ok and pass_ok


def create_access_token(email: str, ttl_seconds: int = TOKEN_TTL_SECONDS) -> tuple[str, int]:
    """Issue an HMAC-SHA256 signed token and return (token, expires_at_unix)."""
    expires_at = int(time.time()) + ttl_seconds
    payload = json.dumps({"email": email.strip(), "exp": expires_at}, separators=(",", ":")).encode("utf-8")
    payload_b64 = _b64_encode(payload)
    sig = hmac.new(_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64_encode(sig)}", expires_at


def verify_access_token(token: Optional[str]) -> Optional[str]:
    """Return the authenticated email if the token is valid and unexpired, else None."""
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        actual_sig = _b64_decode(sig_b64)
        if not hmac.compare_digest(actual_sig, expected_sig):
            return None
        payload = json.loads(_b64_decode(payload_b64))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload.get("email")
    except Exception:
        return None


def require_admin(request: Request) -> str:
    """FastAPI dependency protecting operator endpoints when ADMIN_PASSWORD is configured."""
    expected_email, expected_password = _admin_credentials()
    if not expected_password:
        return expected_email or "admin"

    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")

    token = auth_header[len("Bearer "):].strip()
    email = verify_access_token(token)
    if not email:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return email
