"""HMAC-signed OAuth state values for Slack connect (D12)."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

STATE_TTL_SECONDS = 600  # 10 minutes


def _state_secret() -> str:
    secret = (os.getenv("SLACK_STATE_SECRET") or "").strip()
    if not secret:
        raise RuntimeError("SLACK_STATE_SECRET is not configured.")
    return secret


def create_oauth_state(tenant_id: UUID, admin_id: UUID) -> tuple[str, str, datetime]:
    """Create a signed state value and its nonce. Returns (state, nonce, expires_at)."""
    nonce = secrets.token_urlsafe(24)
    exp = int(time.time()) + STATE_TTL_SECONDS
    payload = {
        "tenant_id": str(tenant_id),
        "admin_id": str(admin_id),
        "nonce": nonce,
        "exp": exp,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    sig = hmac.new(_state_secret().encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    expires_at = datetime.fromtimestamp(exp, tz=timezone.utc)
    return f"{payload_b64}.{sig}", nonce, expires_at


def verify_oauth_state(state: str) -> dict[str, Any]:
    """Verify the state signature and expiry. Returns decoded claims or raises ValueError."""
    try:
        payload_b64, sig = (state or "").split(".", 1)
    except ValueError as exc:
        raise ValueError("invalid_state") from exc

    expected = hmac.new(_state_secret().encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise ValueError("invalid_state")

    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except Exception as exc:
        raise ValueError("invalid_state") from exc

    if not isinstance(payload, dict):
        raise ValueError("invalid_state")
    if int(payload.get("exp") or 0) < int(time.time()):
        raise ValueError("invalid_state")
    for key in ("tenant_id", "admin_id", "nonce"):
        if not payload.get(key):
            raise ValueError("invalid_state")
    return payload
