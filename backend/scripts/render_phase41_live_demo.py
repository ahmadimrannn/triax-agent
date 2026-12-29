"""Render an illustrated walkthrough of the verified live email test."""
import base64
import json
from pathlib import Path
import subprocess

from scripts.render_phase40_fixture_demo import DRAW, video

ROOT = Path(__file__).resolve().parents[1]


def main():
    result_dir = ROOT / "evals/results/phase41-live-email-demo"
    record = json.loads((result_dir / "cases/demo.json").read_text(encoding="utf-8"))
    delivery = json.loads((result_dir / "delivery-verification.json").read_text(encoding="utf-8"))
    state = (record.get("raw_response") or {}).get("state") or {}
    if (state.get("identity_level") != "unverified" or (record.get("gate_decision") or {}).get("route") != "human_review" or
            delivery != {"matching_replies": 1, "exact_draft_matches": 1}):
        raise RuntimeError("The recorded demo evidence is incomplete")
    slides = [
        {"title": "1. Live test email", "body": "The owner sent a marked test message between the two approved Gmail accounts.\n\n" + str(record.get("ticket_text") or "")},
        {"title": "2. Isolated graph and identity", "body": "The Gmail adapter parsed the real message. The isolated graph kept the sender unverified and routed the request to human review.\n\nNo order details were disclosed."},
        {"title": "3. Human-reviewed draft", "body": str(record.get("assembled_reply") or "")},
        {"title": "4. Live delivery verified", "body": "The owner approved the exact draft. Gmail accepted the reply, and the receiving test inbox contained one exact text match.\n\nThis is a human-reviewed demonstration, not autonomous order handling."},
    ]
    draw = DRAW.replace("Synthetic fixture walkthrough. No customer email was sent.",
                        "Illustrated reconstruction from a real, human-reviewed test run.")
    result = subprocess.run(["powershell", "-NoProfile", "-Command", draw], input=json.dumps(slides),
                            text=True, capture_output=True, timeout=60)
    if result.returncode:
        raise RuntimeError("Could not render demo frames")
    frames = [base64.b64decode(line, validate=True) for line in result.stdout.splitlines() if line.strip()]
    if len(frames) != len(slides):
        raise RuntimeError("Demo frame count mismatch")
    target = ROOT.parent / "docs/media/phase41_live_email_walkthrough.avi"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(video(frames))
    print(f"Live email illustrated walkthrough written: {target}")


if __name__ == "__main__":
    main()
