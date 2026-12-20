"""Slack Socket Mode WebSocket listener (replaces HTTP webhook delivery when enabled)."""

import asyncio
import json
import logging

import websockets

from config.slack_config import get_slack_settings
from integrations.slack.client import get_slack_client
from services.slack_handlers import (
    handle_slack_event_payload,
    handle_slack_interaction_payload,
)

logger = logging.getLogger(__name__)

MAX_SOCKET_MESSAGE_BYTES = 8 * 1024 * 1024


async def process_socket_envelope(message: dict) -> dict | None:
    """Process one Socket Mode envelope and return the acknowledgement object to send."""
    message_type = message.get("type")
    envelope_id = message.get("envelope_id")
    payload = message.get("payload") or {}

    if message_type == "events_api":
        await handle_slack_event_payload(payload)
        return {"envelope_id": envelope_id} if envelope_id else None

    if message_type == "interactive":
        response_body = await handle_slack_interaction_payload(payload)
        ack: dict = {"envelope_id": envelope_id} if envelope_id else {}

        if response_body:
            if response_body.get("response_type") == "ephemeral" and payload.get("response_url"):
                # Block-action refusals are shown ephemerally via response_url.
                try:
                    await get_slack_client().post_response_url(
                        str(payload["response_url"]), response_body
                    )
                except Exception:
                    logger.exception("Failed to send Slack ephemeral response_url message")
            elif message.get("accepts_response_payload") and any(
                key in response_body
                for key in ("response_action", "response_type", "replace_original", "text", "blocks")
            ):
                ack["payload"] = response_body
        return ack or None

    return None


async def run_socket_mode() -> None:
    """Maintain a Socket Mode WebSocket connection and dispatch envelopes to the shared handlers."""
    settings = get_slack_settings()
    if not settings.enabled or not settings.socket_mode:
        logger.info("Slack Socket Mode is disabled")
        return
    if not settings.app_token:
        raise RuntimeError("SLACK_APP_TOKEN is required when SLACK_SOCKET_MODE=true.")

    backoff = 1
    while True:
        try:
            ws_url = await get_slack_client().apps_connections_open(settings.app_token)
            logger.info("Slack Socket Mode connecting")
            async with websockets.connect(
                ws_url,
                ping_interval=20,
                ping_timeout=20,
                max_size=MAX_SOCKET_MESSAGE_BYTES,
            ) as ws:
                backoff = 1
                async for raw_message in ws:
                    try:
                        message = json.loads(raw_message)
                    except (ValueError, TypeError):
                        continue

                    message_type = message.get("type")
                    if message_type == "hello":
                        logger.info("Slack Socket Mode connected")
                        continue
                    if message_type == "disconnect":
                        logger.info(
                            "Slack Socket Mode disconnect requested | reason=%s",
                            message.get("reason"),
                        )
                        break
                    if message_type not in {"events_api", "interactive"}:
                        continue

                    try:
                        ack = await process_socket_envelope(message)
                    except Exception:
                        # Do not acknowledge failures so Slack can retry the envelope.
                        logger.exception(
                            "Slack Socket Mode failed to process %s envelope", message_type
                        )
                        continue

                    if ack:
                        await ws.send(json.dumps(ack))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Slack Socket Mode connection error; reconnecting in %ss", backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)
