"""Tenant-scoped tracking cache with no raw tracking number in storage."""
import hashlib
import hmac
import asyncio
from datetime import datetime, timezone
from connectors.provider_read import audited_read
from connectors.tracking import Ship24TrackingProvider, cache_ttl
from connectors.vault import _master_key
from tools import db_pool


async def shipment_tracking(runner, state, cfg, email, key, order_id, shipment, *, timeout_seconds=1.5):
    material = f"tracking:v1:{state['tenant_id']}:{cfg['id']}:{order_id}:{shipment.tracking_number}".encode()
    tracking_key = hmac.digest(_master_key(), b"triax-tracking-cache-key:v1", "sha256")
    digest = hmac.new(tracking_key, material, hashlib.sha256).hexdigest()
    cached = await db_pool.fetch_one("""SELECT status, estimated_arrival, fetched_at, expires_at FROM tracking_cache
        WHERE tenant_id = %s AND connector_id = %s AND shipment_key = %s""", (state["tenant_id"], cfg["id"], digest))
    now = datetime.now(timezone.utc)
    if cached and (cached["expires_at"] is None or cached["expires_at"] > now):
        return cached["status"], cached["estimated_arrival"], int((now - cached["fetched_at"]).total_seconds()), False
    provider = Ship24TrackingProvider(key)
    tracker_id = "triax-" + digest[:32]
    try:
        if not key or cfg["health"] == "unhealthy" or timeout_seconds <= 0:
            raise RuntimeError("Tracking connector unavailable")
        raw = await asyncio.wait_for(audited_read(runner, state, cfg["id"], email,
            lambda: provider.track(shipment.tracking_number, tracker_id), (key,), expected_generation=cfg["health_generation"]), timeout=timeout_seconds)
        tracking = ((raw.get("data") or {}).get("trackings") or [])
        if len(tracking) != 1:
            raise ValueError("Ambiguous tracking result")
        result = tracking[0]
        tracker = result.get("tracker") or {}
        if tracker.get("clientTrackerId") != tracker_id or tracker.get("trackingNumber") != shipment.tracking_number:
            raise ValueError("Tracking identity mismatch")
        details = result.get("shipment") or {}
        status = str(details.get("statusMilestone") or "pending").lower()
        if status not in {"pending", "info_received", "in_transit", "out_for_delivery", "failed_attempt", "available_for_pickup", "delivered", "exception"}:
            status = "unknown"
        arrival = str((details.get("delivery") or {}).get("estimatedDeliveryDate") or "unknown")[:40]
        ttl = cache_ttl(status)
        expiry = now + ttl if ttl is not None else None
        await db_pool.execute("""INSERT INTO tracking_cache (tenant_id, connector_id, shipment_key, status, estimated_arrival, fetched_at, expires_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id, connector_id, shipment_key) DO UPDATE
            SET status = EXCLUDED.status, estimated_arrival = EXCLUDED.estimated_arrival, fetched_at = EXCLUDED.fetched_at, expires_at = EXCLUDED.expires_at""",
            (state["tenant_id"], cfg["id"], digest, status, arrival, now, expiry))
        return status, arrival, 0, False
    except Exception:
        if cached:
            return cached["status"], cached["estimated_arrival"], max(0, int((now - cached["fetched_at"]).total_seconds())), True
        raise
