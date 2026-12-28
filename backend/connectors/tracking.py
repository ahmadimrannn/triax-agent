"""Tracking provider contracts and freshness policy."""
from abc import ABC, abstractmethod
from datetime import date, datetime, timedelta, timezone


class TrackingProvider(ABC):
    @abstractmethod
    async def track(self, tracking_number: str, client_tracker_id: str = "") -> dict:
        """Return tracking data for a shipment explicitly requested by a ticket."""


class FakeTrackingProvider(TrackingProvider):
    def __init__(self, shipments: dict[str, dict]):
        self.shipments = shipments

    async def track(self, tracking_number: str, client_tracker_id: str = "") -> dict:
        return dict(self.shipments[tracking_number])


def cache_ttl(status: str) -> timedelta | None:
    status = status.lower().strip()
    if status == "delivered":
        return None
    if status in {"exception", "delayed", "failed_attempt"}:
        return timedelta(minutes=30)
    if status in {"in_transit", "out_for_delivery"}:
        return timedelta(hours=1)
    return timedelta(minutes=15)


def cache_age(fetched_at: datetime, now: datetime | None = None) -> timedelta:
    return max(timedelta(), (now or datetime.now(timezone.utc)) - fetched_at)


class Ship24TrackingProvider(TrackingProvider):
    """Register only when track is called, then return the provider result."""
    def __init__(self, api_key: str):
        self._key = api_key

    async def track(self, tracking_number: str, client_tracker_id: str = "") -> dict:
        import aiohttp
        from connectors.commerce_clients import _json
        if not tracking_number or len(tracking_number) > 128:
            raise ValueError("Invalid tracking number")
        async with aiohttp.ClientSession(trust_env=False) as session:
            async with session.post("https://api.ship24.com/public/v1/trackers/track",
                                    json={"trackingNumber": tracking_number, "clientTrackerId": client_tracker_id},
                                    headers={"Authorization": "Bearer " + self._key},
                                    allow_redirects=False) as response:
                return await _json(response)
