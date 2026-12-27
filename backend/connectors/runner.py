"""Run connector calls through identity, safety, and audit checks."""

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any, Awaitable, Callable
from urllib.parse import quote_from_bytes, unquote_to_bytes
from uuid import UUID

from connectors.base import Connector, ConnectorResponseTooLarge
from integrations.context_and_actions import IdentityNotVerified, require_verified
from utils.resilience import is_transient, with_resilience

# Only the action executor uses this capability after a durable approval claim.
_APPROVED_WRITE = object()


@dataclass(frozen=True)
class ConnectorResult:
    """Return only allowed data and a safe hold reason."""

    data: dict[str, Any]
    status: str
    hold_reason: str | None = None


class TransientConnectorFailure(ConnectionError):
    """Hide provider errors while preserving retry behavior."""


class ConnectorFailure(Exception):
    """Hide provider errors that must not be retried."""


def contains_sensitive_data(encoded: bytes, sensitive_values: tuple[bytes, ...]) -> bool:
    """Reject raw, encoded, and JSON-escaped forms of known credentials."""
    haystacks = (encoded, unquote_to_bytes(encoded))
    for secret in sensitive_values:
        encoded_url = quote_from_bytes(secret, safe="").encode("ascii")
        lower_escapes = re.sub(rb"%[0-9A-F]{2}", lambda match: match.group().lower(), encoded_url)
        variants = [secret, base64.b64encode(secret), secret.hex().encode(), encoded_url, lower_escapes]
        try:
            variants.append(json.dumps(secret.decode("utf-8"), ensure_ascii=False)[1:-1].encode("utf-8"))
        except UnicodeDecodeError:
            pass
        if secret and any(value in haystack for value in variants for haystack in haystacks):
            return True
    return False


def filter_allowed_fields(value: Any, paths: set[str]) -> Any:
    """Keep only explicit field paths, including fields in row lists."""
    if isinstance(value, list):
        return [filter_allowed_fields(item, paths) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for name, item in value.items():
        children = {path[len(name) + 1:] for path in paths if path.startswith(name + ".")}
        if children:
            result[name] = filter_allowed_fields(item, children)
        elif name in paths and not isinstance(item, (dict, list)):
            result[name] = item
    return result


class ConnectorRunner:
    """Apply limits and write one audit event for each requested call.

    A shared state store can coordinate circuits and limits across workers.
    """

    def __init__(self, audit: Callable[[dict], Awaitable[None]], *, failure_threshold: int = 3,
                 recovery_seconds: float = 30, calls_per_minute: int = 60, runtime_state=None, begin_audit=None):
        self.audit = audit
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self.calls_per_minute = calls_per_minute
        self.runtime_state = runtime_state
        self.begin_audit = begin_audit
        self._lock = asyncio.Lock()
        self._breakers: dict[tuple[UUID, UUID], dict] = {}
        self._calls: dict[tuple[UUID, UUID], deque] = defaultdict(deque)
        self._cache_key = os.urandom(32)
        self._cache: dict[bytes, tuple[float, dict[str, Any]]] = {}

    async def run(self, connector: Connector, state: dict, connector_id: UUID,
                  identity: dict[str, str], allowed_fields: set[str], *, max_bytes: int = 51200,
                  sensitive_values: tuple[bytes, ...] = (), _write_approval=None) -> ConnectorResult:
        """Run one request and audit the result without saving input values."""
        started = time.monotonic()
        tenant_id = UUID(str(state["tenant_id"]))
        audit_id = await self.begin_audit(tenant_id, state.get("ticket_id"), connector_id) if self.begin_audit else None
        key = (tenant_id, connector_id)
        status, hold, size, error_code = "failed", None, 0, None
        reserved = False
        generation = None
        cache_key = None
        try:
            try:
                require_verified(state)
            except IdentityNotVerified:
                status, hold = "skipped", "connector_skipped_unverified_identity"
                return ConnectorResult({}, status, hold)
            if connector.scope != "read" and not (connector.scope == "write" and _write_approval is _APPROVED_WRITE):
                status, hold = "skipped", "connector_scope_not_allowed"
                return ConnectorResult({}, status, hold)
            if any(not identity.get(field) for field in connector.required_identity_fields):
                status, hold = "skipped", "connector_missing_identity"
                return ConnectorResult({}, status, hold)
            if self.runtime_state:
                reservation, generation = await self.runtime_state.reserve(
                    tenant_id, connector_id, self.calls_per_minute,
                    max(30, connector.timeout_seconds * max(1, connector.max_attempts) + 30),
                )
                if reservation != "reserved":
                    status, hold = reservation, "connector_unavailable"
                    return ConnectorResult({}, status, hold)
                reserved = True
            else:
                async with self._lock:
                    now = time.monotonic()
                    breaker = self._breakers.setdefault(key, {"failures": 0, "opened": 0.0, "probe": False})
                    if breaker["opened"]:
                        if now - breaker["opened"] < self.recovery_seconds or breaker["probe"]:
                            status, hold = "breaker_blocked", "connector_unavailable"
                            return ConnectorResult({}, status, hold)
                        breaker["probe"] = True
                    calls = self._calls[key]
                    while calls and calls[0] <= now - 60:
                        calls.popleft()
                    if len(calls) >= self.calls_per_minute:
                        breaker["probe"] = False
                        status, hold = "rate_limited", "connector_unavailable"
                        return ConnectorResult({}, status, hold)
                    calls.append(now)
                    reserved = True

            if connector.scope == "read" and connector.cache_seconds > 0:
                cache_input = {"tenant": str(tenant_id), "customer": str(state.get("customer_id")),
                    "connector": str(connector_id), "identity": identity, "allowed": sorted(allowed_fields),
                    "max_bytes": max_bytes, "config": getattr(connector, "config", {}),
                    "credentials": getattr(connector, "credentials", {})}
                cache_key = hmac.digest(self._cache_key, json.dumps(cache_input, sort_keys=True, default=str).encode(), hashlib.sha256)
                entry = self._cache.get(cache_key)
                if entry and entry[0] > time.monotonic():
                    data = json.loads(json.dumps(entry[1]))
                    size = len(json.dumps(data, ensure_ascii=False).encode("utf-8"))
                    status = "success"
                    return ConnectorResult(data, status)

            async def invoke():
                try:
                    return await connector.execute(identity)
                except ConnectorResponseTooLarge:
                    raise
                except Exception as exc:
                    if is_transient(exc):
                        raise TransientConnectorFailure("Connector temporarily unavailable") from None
                    raise ConnectorFailure("Connector call failed") from None

            attempts = 1 if connector.scope == "write" else max(1, connector.max_attempts)
            call = with_resilience(max_retries=attempts, timeout=connector.timeout_seconds)(invoke)
            output = await call()
            encoded = json.dumps(output, ensure_ascii=False, default=str).encode("utf-8")
            size = len(encoded)
            if contains_sensitive_data(encoded, (*sensitive_values, *connector.sensitive_values())):
                status, hold, error_code = "failed", "connector_unavailable", "sensitive_response"
                return ConnectorResult({}, status, hold)
            if size > max_bytes:
                status, hold = "oversize", "connector_response_too_large"
                return ConnectorResult({}, status, hold)
            validated = connector.output_schema.model_validate(output).model_dump(mode="json")
            data = filter_allowed_fields(validated, allowed_fields)
            status = "success"
            if cache_key is not None:
                if len(self._cache) >= 100:
                    self._cache.pop(next(iter(self._cache)))
                self._cache[cache_key] = (time.monotonic() + connector.cache_seconds, json.loads(json.dumps(data)))
            return ConnectorResult(data, status)
        except ConnectorResponseTooLarge as exc:
            size = exc.response_bytes
            status, hold, error_code = "oversize", "connector_response_too_large", "response_too_large"
            return ConnectorResult({}, status, hold)
        except Exception:
            status, hold, error_code = "failed", "connector_unavailable", "connector_call_failed"
            return ConnectorResult({}, status, hold)
        finally:
            if reserved and self.runtime_state:
                try:
                    await self.runtime_state.finish(tenant_id, connector_id, status == "success",
                                                    self.failure_threshold, self.recovery_seconds, generation)
                finally:
                    await self.audit({"audit_id": audit_id, "tenant_id": tenant_id, "ticket_id": state.get("ticket_id"),
                                      "connector_id": connector_id, "redacted_inputs": {}, "status": status,
                                      "latency_ms": (time.monotonic() - started) * 1000,
                                      "response_bytes": size, "hold_reason": hold, "error_code": error_code})
            elif reserved:
                async with self._lock:
                    breaker = self._breakers[key]
                    breaker["probe"] = False
                    if status == "success":
                        breaker.update(failures=0, opened=0.0)
                    elif status == "failed":
                        breaker["failures"] += 1
                        if breaker["failures"] >= self.failure_threshold:
                            breaker["opened"] = time.monotonic()
            if not (reserved and self.runtime_state):
                await self.audit({"audit_id": audit_id, "tenant_id": tenant_id, "ticket_id": state.get("ticket_id"),
                                  "connector_id": connector_id, "redacted_inputs": {}, "status": status,
                                  "latency_ms": (time.monotonic() - started) * 1000,
                                  "response_bytes": size, "hold_reason": hold, "error_code": error_code})
