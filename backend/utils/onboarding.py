import csv
import io
from typing import Any

from bs4 import BeautifulSoup


def extract_text_from_html(html: str) -> str:
    """Strip scripts/styles/nav and return clean readable text from a help-center page."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()
    lines = [line.strip() for line in soup.get_text("\n").splitlines()]
    return "\n".join(line for line in lines if line)


def parse_eval_csv(csv_text: str) -> list[dict[str, Any]]:
    """Parse past resolved tickets CSV (ticket_text, expected_resolution[, expected_route])."""
    reader = csv.DictReader(io.StringIO(csv_text))
    cases: list[dict[str, Any]] = []
    for idx, row in enumerate(reader, start=1):
        ticket_text = (row.get("ticket_text") or "").strip()
        expected = (row.get("expected_resolution") or "").strip()
        if not ticket_text or not expected:
            continue
        route = (row.get("expected_route") or "human_review").strip()
        if route not in {"auto_send", "human_review"}:
            route = "human_review"
        cases.append(
            {
                "id": f"csv_{idx}",
                "ticket_text": ticket_text,
                "expected_resolution": expected,
                "expected_route": route,
            }
        )
    return cases
