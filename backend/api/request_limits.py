"""Bound signed webhook envelopes before decoding or retaining their JSON."""

from fastapi import HTTPException, Request

MAX_INBOUND_ENVELOPE_BYTES = 512 * 1024


async def read_inbound_envelope(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_INBOUND_ENVELOPE_BYTES:
            raise HTTPException(413, "Inbound request exceeds the supported size.")
        body.extend(chunk)
    return bytes(body)
