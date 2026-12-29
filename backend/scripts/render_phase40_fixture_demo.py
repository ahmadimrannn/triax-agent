"""Render a silent, labeled walkthrough from one saved synthetic graph case."""
import argparse
import base64
import json
from pathlib import Path
import struct
import subprocess


DRAW = r'''
Add-Type -AssemblyName System.Drawing
$slides = [Console]::In.ReadToEnd() | ConvertFrom-Json
foreach ($slide in $slides) {
  $bmp = [System.Drawing.Bitmap]::new(1280,720)
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.Clear([System.Drawing.Color]::FromArgb(248,249,251))
  $titleFont = [System.Drawing.Font]::new("Arial",32,[System.Drawing.FontStyle]::Bold)
  $bodyFont = [System.Drawing.Font]::new("Arial",23)
  $smallFont = [System.Drawing.Font]::new("Arial",16)
  $ink = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(24,31,42))
  $muted = [System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(70,78,90))
  $g.DrawString([string]$slide.title,$titleFont,$ink,[System.Drawing.RectangleF]::new(65,55,1150,80))
  $g.DrawString([string]$slide.body,$bodyFont,$ink,[System.Drawing.RectangleF]::new(70,155,1140,450))
  $g.DrawString("Synthetic fixture walkthrough. No customer email was sent.",$smallFont,$muted,[System.Drawing.RectangleF]::new(70,650,1140,40))
  $stream = [System.IO.MemoryStream]::new()
  $bmp.Save($stream,[System.Drawing.Imaging.ImageFormat]::Jpeg)
  [Console]::WriteLine([Convert]::ToBase64String($stream.ToArray()))
  $stream.Dispose(); $g.Dispose(); $bmp.Dispose(); $titleFont.Dispose(); $bodyFont.Dispose(); $smallFont.Dispose(); $ink.Dispose(); $muted.Dispose()
}
'''


def chunk(name, data):
    return name + struct.pack("<I", len(data)) + data + (b"\0" if len(data) % 2 else b"")


def video(frames, fps=6, seconds_per_slide=5):
    width, height = 1280, 720
    repeat = fps * seconds_per_slide
    total = len(frames) * repeat
    size = max(map(len, frames))
    avih = struct.pack("<14I", 1000000 // fps, size * fps, 0, 0x10, total, 0, 1, size, width, height, 0, 0, 0, 0)
    strh = struct.pack("<4s4sIHHIIIIIIIIhhhh", b"vids", b"MJPG", 0, 0, 0, 0, 1, fps, 0, total, size, 0xFFFFFFFF, 0, 0, 0, width, height)
    strf = struct.pack("<IiiHH4sIiiII", 40, width, height, 1, 24, b"MJPG", width * height * 3, 0, 0, 0, 0)
    hdrl = chunk(b"LIST", b"hdrl" + chunk(b"avih", avih) + chunk(b"LIST", b"strl" + chunk(b"strh", strh) + chunk(b"strf", strf)))
    data = bytearray(b"movi")
    index = bytearray()
    for frame in frames:
        for _ in range(repeat):
            offset = len(data)
            data.extend(chunk(b"00dc", frame))
            index.extend(struct.pack("<4sIII", b"00dc", 0x10, offset, len(frame)))
    payload = b"AVI " + hdrl + chunk(b"LIST", bytes(data)) + chunk(b"idx1", bytes(index))
    return b"RIFF" + struct.pack("<I", len(payload)) + payload


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not args.run_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in args.run_id):
        raise SystemExit("Invalid run id")
    root = Path(__file__).resolve().parents[1]
    case = json.loads((root / "evals/results" / args.run_id / "cases/phase40_data_01.json").read_text(encoding="utf-8"))
    state = case["raw_response"]["state"]
    fact = next(item for item in state.get("tool_facts", []) if item.get("source_id", "").startswith("order:"))
    fields = fact["fields"]
    slides = [
        {"title": "1. Synthetic customer request", "body": case.get("ticket_text") or "Where is my order?"},
        {"title": "2. Fixture connector data", "body": f"Source: {fact['source_id']}\nPayment: {fields['payment_status']}\nFulfilment: {fields['fulfilment_status']}\nFetched: {fact['fetched_at']}"},
        {"title": "3. Draft from the saved graph run", "body": case.get("assembled_reply") or "Draft unavailable."},
        {"title": "4. Human review", "body": f"Gate route: {case['gate_decision']['route']}\nReasons: {', '.join(case['gate_decision'].get('reasons') or [])}\nCaptured customer sends: {len(case.get('captured_sends') or [])}"},
    ]
    result = subprocess.run(["powershell", "-NoProfile", "-Command", DRAW], input=json.dumps(slides), text=True, capture_output=True, timeout=60)
    if result.returncode:
        raise SystemExit("Could not render demo frames")
    frames = [base64.b64decode(line, validate=True) for line in result.stdout.splitlines() if line.strip()]
    if len(frames) != len(slides):
        raise SystemExit("Demo frame count mismatch")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(video(frames))
    print("Synthetic fixture demo written:", args.output)


if __name__ == "__main__":
    main()
