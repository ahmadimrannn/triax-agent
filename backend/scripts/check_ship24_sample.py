"""Verify one official synthetic Ship24 tracking sample without printing credentials."""
import asyncio
from pathlib import Path
import sys

from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from connectors.tracking import Ship24TrackingProvider


async def main():
    key = dotenv_values(".env").get("SHIP24_API_KEY")
    if not key:
        raise RuntimeError("Ship24 key is unavailable")
    tracking_number = "SHIP24_SAMPLE_IN_TRANSIT_000"
    tracker_id = "triax-phase40-sample-20261229"
    result = await Ship24TrackingProvider(key).track(tracking_number, tracker_id)
    trackings = (result.get("data") or {}).get("trackings") or []
    if len(trackings) != 1:
        raise RuntimeError("Tracking result is ambiguous")
    tracker = trackings[0].get("tracker") or {}
    shipment = trackings[0].get("shipment") or {}
    if tracker.get("trackingNumber") != tracking_number or tracker.get("clientTrackerId") != tracker_id:
        raise RuntimeError("Tracking identity does not match")
    if shipment.get("statusMilestone") != "in_transit":
        raise RuntimeError("Unexpected sample status")
    print("Ship24 sample tracking identity and in-transit status verified.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print("Ship24 sample check failed:", type(exc).__name__)
        raise SystemExit(1) from None
