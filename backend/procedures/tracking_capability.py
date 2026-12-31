"""Bind shipment tracking access to a verified ticket and order read."""

import base64
import hashlib
import hmac
import json
import time

from connectors.vault import _master_key


def _key() -> bytes:
    return hmac.digest(_master_key(), b"triax-procedure-tracking-v1", "sha256")


def issue(state: dict, order_id: str, tracking_number: str) -> str:
    payload = {"tenant": str(state["tenant_id"]), "ticket": str(state["ticket_id"]),
               "thread": str(state.get("procedure_origin_thread_id") or state["thread_id"]),
               "customer": str(state["customer_id"]),
               "order": order_id, "tracking": tracking_number, "expires": int(time.time()) + 86400}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    token = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    signature = hmac.new(_key(), token.encode(), hashlib.sha256).hexdigest()
    return token + "." + signature


def verify(state: dict, token: str) -> dict:
    if not isinstance(token, str) or len(token) > 4096:
        raise ValueError("Invalid tracking capability")
    try:
        body, signature = token.split(".")
        expected = hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("Invalid tracking capability")
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if (not isinstance(payload, dict) or payload.get("tenant") != str(state["tenant_id"])
                or payload.get("ticket") != str(state["ticket_id"])
                or payload.get("thread") != str(state.get("procedure_origin_thread_id") or state["thread_id"])
                or payload.get("customer") != str(state["customer_id"])
                or type(payload.get("expires")) is not int or payload["expires"] <= int(time.time())
                or not isinstance(payload.get("order"), str) or not payload["order"]
                or not isinstance(payload.get("tracking"), str) or not payload["tracking"]):
            raise ValueError("Invalid tracking capability")
        return payload
    except (KeyError, TypeError, UnicodeError, ValueError) as exc:
        raise ValueError("Invalid tracking capability") from exc
