"""Count possible sensitive values in recent Langfuse traces without printing them."""
import base64
import json
import os
import sys
from urllib.request import Request, urlopen

from utils.redaction import ADDRESS, ASSIGNED_TOKEN, CARD, TOKEN


def luhn(value: str) -> bool:
    digits = [int(c) for c in value if c.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, digit in enumerate(reversed(digits)):
        digit = digit * 2 if i % 2 else digit
        total += digit - 9 if digit > 9 else digit
    return total % 10 == 0


def main():
    host = os.environ["LANGFUSE_HOST"].rstrip("/")
    auth = base64.b64encode((os.environ["LANGFUSE_PUBLIC_KEY"] + ":" + os.environ["LANGFUSE_SECRET_KEY"]).encode()).decode()
    counts = {"traces": 0, "cards": 0, "addresses": 0, "tokens": 0}
    for page in range(1, 11):
        request = Request(f"{host}/api/public/traces?limit=100&page={page}", headers={"Authorization": f"Basic {auth}"})
        with urlopen(request, timeout=20) as response:
            data = json.load(response)
        traces = data.get("data") or []
        counts["traces"] += len(traces)
        for trace in traces:
            value = json.dumps(trace, ensure_ascii=False)
            counts["cards"] += sum(luhn(m.group()) for m in CARD.finditer(value))
            counts["addresses"] += len(ADDRESS.findall(value))
            counts["tokens"] += len(TOKEN.findall(value)) + len(ASSIGNED_TOKEN.findall(value))
        if len(traces) < 100:
            break
    print(json.dumps(counts))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("Trace scan failed", file=sys.stderr)
        raise SystemExit(1)
