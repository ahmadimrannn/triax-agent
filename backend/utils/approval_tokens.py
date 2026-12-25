import base64
import hashlib
import hmac
import json
import os
import time
from typing import Literal
from uuid import UUID

from dotenv import load_dotenv

load_dotenv()


def _get_secret() -> bytes:
    secret = os.getenv("APPROVAL_HMAC_SECRET") or os.getenv("CREDENTIALS_ENCRYPTION_KEY")
    if not secret:
        raise RuntimeError("APPROVAL_HMAC_SECRET or CREDENTIALS_ENCRYPTION_KEY must be configured.")
    return secret.encode("utf-8")


def create_approval_token(
    ticket_id: UUID | str,
    action: Literal["approve", "reject"],
    draft_hash: str,
    tenant_id: UUID | str = "",
    expires_in: int = 86400,
    *,
    review_ref: str | None = None,
) -> str:
    """Create a URL-safe HMAC-SHA256 signed approval/rejection token bound to tenant_id."""
    payload = {
        "ticket_id": str(ticket_id),
        "tenant_id": str(tenant_id),
        "action": action,
        "draft_hash": draft_hash,
        "exp": int(time.time()) + expires_in,
    }
    if review_ref:
        payload["review_ref"] = review_ref
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    sig = hmac.new(_get_secret(), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_approval_token(token: str) -> dict:
    """Verify HMAC signature and expiry of an approval token and return its payload."""
    try:
        payload_b64, sig = token.split(".", 1)
    except ValueError as exc:
        raise ValueError("Malformed approval token.") from exc

    expected = hmac.new(_get_secret(), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise ValueError("Invalid approval token signature.")

    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))

    if int(payload.get("exp", 0)) < int(time.time()):
        raise ValueError("Approval token has expired.")
    if payload.get("action") not in {"approve", "reject"}:
        raise ValueError("Invalid approval action.")

    return payload
