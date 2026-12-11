"""Loopback-only JWT auth.

In production this would validate tokens from an identity provider.
For the dev loopback scenario we issue and validate HS256 tokens locally.
"""

import time
import hmac
import hashlib
import base64
import json

from app.core.config import settings


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def issue_token(subject: str = "copilot-desktop") -> str:
    """Issue a short-lived JWT for loopback WebSocket auth."""
    now = int(time.time())
    header = {"alg": settings.jwt_algorithm, "typ": "JWT"}
    payload = {
        "sub": subject,
        "iat": now,
        "exp": now + settings.jwt_expire_seconds,
        "aud": "copilot-api",
    }
    h = _b64url(json.dumps(header, separators=(",", ":")).encode())
    p = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    sig_input = f"{h}.{p}".encode()
    sig = hmac.new(settings.jwt_secret.encode(), sig_input, hashlib.sha256).digest()
    return f"{h}.{p}.{_b64url(sig)}"


def verify_token(token: str) -> dict | None:
    """Verify HMAC-SHA256 JWT. Returns payload dict or None."""
    try:
        h, p, s = token.split(".")
        sig_input = f"{h}.{p}".encode()
        expected = hmac.new(settings.jwt_secret.encode(), sig_input, hashlib.sha256).digest()
        actual = _b64url_decode(s)
        if not hmac.compare_digest(expected, actual):
            return None
        payload = json.loads(_b64url_decode(p))
        if payload.get("exp", 0) < time.time():
            return None
        return payload
    except Exception:
        return None
