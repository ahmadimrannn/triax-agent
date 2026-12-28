"""Shopify callback and webhook authentication helpers."""
import base64
import hashlib
import hmac
from urllib.parse import urlencode


def verify_callback(query: list[tuple[str, str]], secret: str) -> bool:
    """Reject duplicate parameters and verify the callback HMAC."""
    if len({key for key, _ in query}) != len(query):
        return False
    supplied = dict(query).get("hmac", "")
    if not supplied or not secret:
        return False
    message = urlencode(sorted((key, value) for key, value in query if key not in {"hmac", "signature"}))
    expected = hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, supplied)


def verify_webhook(body: bytes, supplied: str, secret: str) -> bool:
    if not supplied or not secret:
        return False
    expected = base64.b64encode(hmac.digest(secret.encode(), body, "sha256")).decode()
    return hmac.compare_digest(expected, supplied)
