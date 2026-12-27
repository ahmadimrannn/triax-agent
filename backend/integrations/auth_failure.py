"""Classify outbound credential failures after recording delivery uncertainty."""
from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError
from integrations.slack.client import SlackNeedsReauth


class OutboundAuthenticationFailure(RuntimeError):
    """Delivery was recorded as uncertain and the provider needs reauthentication."""

    def __init__(self, provider: str, code: str):
        self.provider = provider
        self.code = code
        super().__init__(f"{provider} outbound authentication failed: {code}")


def outbound_authentication_failure(provider: str, exc: Exception):
    """Return a sanitized authentication failure only for known provider errors."""
    if provider == "slack" and isinstance(exc, SlackNeedsReauth):
        return OutboundAuthenticationFailure("slack", exc.error)
    if provider == "gmail":
        if isinstance(exc, HttpError) and getattr(exc.resp, "status", None) == 401:
            return OutboundAuthenticationFailure("gmail", "http_401")
        if isinstance(exc, RefreshError) and "invalid_grant" in str(exc).lower():
            return OutboundAuthenticationFailure("gmail", "invalid_grant")
    return None
