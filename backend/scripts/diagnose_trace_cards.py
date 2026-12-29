"""Classify possible card matches without printing trace contents or identifiers."""
import base64
from datetime import datetime, timedelta, timezone
import json
import os
import sys
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from scripts.scan_traces_for_pii import CARD, luhn
from utils.redaction import HEX_ID_PATTERN, UUID_PATTERN

STANDARD_FIELDS = {"id", "traceId", "parentObservationId", "projectId", "userId", "sessionId",
                   "name", "statusMessage", "version", "environment", "startTime", "endTime", "type"}


def classify_card_matches(value):
    text = json.dumps(value, ensure_ascii=False)
    uuid_ranges = [(m.start(), m.end()) for m in UUID_PATTERN.finditer(text)]
    uuid_matches = other_matches = 0
    for match in CARD.finditer(text):
        if not luhn(match.group()):
            continue
        if any(start <= match.start() and match.end() <= end for start, end in uuid_ranges):
            uuid_matches += 1
        else:
            other_matches += 1
    return uuid_matches, other_matches


def classify_noncontent_fields(observation):
    counts = {}
    hex_matches = 0
    for key, value in observation.items():
        if key in {"input", "output", "metadata"}:
            continue
        text = json.dumps(value, ensure_ascii=False)
        uuid_ranges = [(m.start(), m.end()) for m in UUID_PATTERN.finditer(text)]
        hex_ranges = [(m.start(), m.end()) for m in HEX_ID_PATTERN.finditer(text)] if key in {"id", "traceId", "parentObservationId", "projectId"} else []
        for match in CARD.finditer(text):
            if not luhn(match.group()) or any(start <= match.start() and match.end() <= end for start, end in uuid_ranges):
                continue
            name = key if key in STANDARD_FIELDS else "other"
            counts[name] = counts.get(name, 0) + 1
            if any(start <= match.start() and match.end() <= end for start, end in hex_ranges):
                hex_matches += 1
    return counts, hex_matches


def main():
    host = (os.environ.get("LANGFUSE_HOST") or os.environ["LANGFUSE_BASE_URL"]).rstrip("/")
    parsed = urlsplit(host)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Langfuse URL must be an HTTPS base URL")
    auth = base64.b64encode((os.environ["LANGFUSE_PUBLIC_KEY"] + ":" + os.environ["LANGFUSE_SECRET_KEY"]).encode()).decode()
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    counts = {"observations": 0, "uuid_matches": 0, "other_matches": 0,
              "input_matches": 0, "output_matches": 0, "metadata_matches": 0,
              "other_field_matches": 0, "identifier_hex_matches": 0, "other_fields": {}, "truncated": False}
    cursor = None
    for _ in range(10):
        params = {"limit": 100, "fields": "basic,io,metadata", "fromStartTime": since}
        if cursor:
            params["cursor"] = cursor
        request = Request(f"{host}/api/public/v2/observations?{urlencode(params)}", headers={"Authorization": f"Basic {auth}"})
        with urlopen(request, timeout=20) as response:
            payload = json.load(response)
        for observation in payload.get("data") or []:
            counts["observations"] += 1
            uuid_count, other_count = classify_card_matches(observation)
            counts["uuid_matches"] += uuid_count
            counts["other_matches"] += other_count
            for field in ("input", "output", "metadata"):
                _, matches = classify_card_matches(observation.get(field))
                counts[f"{field}_matches"] += matches
            remaining = {k: v for k, v in observation.items() if k not in {"input", "output", "metadata"}}
            _, matches = classify_card_matches(remaining)
            counts["other_field_matches"] += matches
            field_counts, hex_matches = classify_noncontent_fields(observation)
            counts["identifier_hex_matches"] += hex_matches
            for name, amount in field_counts.items():
                counts["other_fields"][name] = counts["other_fields"].get(name, 0) + amount
        cursor = (payload.get("meta") or {}).get("cursor")
        if not cursor:
            break
    counts["truncated"] = bool(cursor)
    print(json.dumps(counts))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("Card-match diagnosis failed", file=sys.stderr)
        raise SystemExit(1) from None
