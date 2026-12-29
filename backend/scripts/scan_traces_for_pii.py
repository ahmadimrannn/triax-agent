"""Count possible sensitive values in recent Langfuse traces without printing them."""
import base64
from datetime import datetime, timedelta, timezone
import json
import os
import sys
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from utils.redaction import ADDRESS, ASSIGNED_TOKEN, CARD, HEX_ID_PATTERN, TOKEN, UUID_PATTERN


def luhn(value: str) -> bool:
    digits = [int(c) for c in value if c.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, digit in enumerate(reversed(digits)):
        digit = digit * 2 if i % 2 else digit
        total += digit - 9 if digit > 9 else digit
    return total % 10 == 0


def count_card_candidates(value, *, identifier=False):
    text = json.dumps(value, ensure_ascii=False)
    uuid_ranges = [(m.start(), m.end()) for m in UUID_PATTERN.finditer(text)]
    hex_ranges = [(m.start(), m.end()) for m in HEX_ID_PATTERN.finditer(text)] if identifier else []
    cards = uuid_matches = identifier_matches = 0
    for match in CARD.finditer(text):
        if not luhn(match.group()):
            continue
        if any(start <= match.start() and match.end() <= end for start, end in uuid_ranges):
            uuid_matches += 1
        elif any(start <= match.start() and match.end() <= end for start, end in hex_ranges):
            identifier_matches += 1
        else:
            cards += 1
    return cards, uuid_matches, identifier_matches


def main():
    host = (os.environ.get("LANGFUSE_HOST") or os.environ["LANGFUSE_BASE_URL"]).rstrip("/")
    parsed = urlsplit(host)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Langfuse URL must be an HTTPS base URL")
    auth = base64.b64encode((os.environ["LANGFUSE_PUBLIC_KEY"] + ":" + os.environ["LANGFUSE_SECRET_KEY"]).encode()).decode()
    counts = {"traces": 0, "observations": 0, "cards": 0, "uuid_matches_excluded": 0, "identifier_candidates": 0,
              "addresses": 0, "tokens": 0, "days": 7, "truncated": False}
    trace_ids = set()
    cursor = None
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    for _ in range(10):
        params = {"limit": 100, "fields": "basic,io,metadata", "fromStartTime": since}
        if cursor:
            params["cursor"] = cursor
        request = Request(f"{host}/api/public/v2/observations?{urlencode(params)}", headers={"Authorization": f"Basic {auth}"})
        with urlopen(request, timeout=20) as response:
            data = json.load(response)
        observations = data.get("data") or []
        counts["observations"] += len(observations)
        for observation in observations:
            if observation.get("traceId"):
                trace_ids.add(observation["traceId"])
            value = json.dumps(observation, ensure_ascii=False)
            for key, field in observation.items():
                cards, uuids, identifiers = count_card_candidates(field, identifier=key in {"id", "traceId", "parentObservationId", "projectId"})
                counts["cards"] += cards
                counts["uuid_matches_excluded"] += uuids
                counts["identifier_candidates"] += identifiers
            counts["addresses"] += len(ADDRESS.findall(value))
            counts["tokens"] += len(TOKEN.findall(value)) + len(ASSIGNED_TOKEN.findall(value))
        cursor = (data.get("meta") or {}).get("cursor")
        if not cursor:
            break
    counts["traces"] = len(trace_ids)
    counts["truncated"] = bool(cursor)
    print(json.dumps(counts))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("Trace scan failed", file=sys.stderr)
        raise SystemExit(1)
