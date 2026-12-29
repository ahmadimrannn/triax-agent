"""Render saved synthetic development-store graph drafts for human review."""
import argparse
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = "phase41-live-store-graph-20261229"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replayed-triage", action="store_true")
    parser.add_argument("--new-token", action="store_true", help="Render the separate new-token replay")
    args = parser.parse_args()
    run = "phase41-live-store-replayed-triage-20261229" if args.replayed_triage else RUN
    if args.new_token:
        run = "phase41-live-store-replayed-new-token-20261229"
    paths = sorted((ROOT / "evals/results" / run / "cases").glob("*.json"))
    if not paths:
        raise RuntimeError("No graph cases are available for review")
    sections = []
    for path in paths:
        record = json.loads(path.read_text(encoding="utf-8"))
        state = (record.get("raw_response") or {}).get("state") or {}
        facts = [{"source": f.get("source_id"), "fields": f.get("fields")}
                 for f in state.get("tool_facts") or [] if str(f.get("source_id") or "").startswith("order:")]
        esc = lambda value: html.escape(str(value))
        identifier = esc(record["case_id"])
        sections.append(f'''<section data-case="{identifier}"><h2>{identifier}</h2>
<p><strong>Request:</strong> {esc(record.get("ticket_text") or "")}</p>
<p><strong>Draft:</strong></p><pre>{esc(record.get("assembled_reply") or "(no draft)")}</pre>
<p><strong>Available order facts:</strong></p><pre>{esc(json.dumps(facts, indent=2, ensure_ascii=False))}</pre>
<p><strong>Gate reasons:</strong> {esc(", ".join((record.get("gate_decision") or {}).get("reasons") or []))}</p>
<label>Review: <select><option value="">Choose</option><option value="correct">Correct</option>
<option value="wrong">Wrong fact</option><option value="incomplete">Incomplete or uncertain</option></select></label>
<label>Notes: <textarea rows="2"></textarea></label></section>''')
    page = '''<!doctype html><html lang="en"><meta charset="utf-8"><title>Phase 41 human review</title>
<style>body{max-width:950px;margin:2rem auto;font:16px system-ui;padding:0 1rem}section{border-top:1px solid #888;padding:1rem 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f4f4;padding:1rem}label{display:block;margin:.8rem 0}textarea{width:100%}</style>
<h1>Phase 41 human review</h1><p>These are synthetic requests using development-store data, with captured outbound replies and synthetic identity. Review each draft against the facts shown. An empty facts list does not prove a factual answer is correct. Selections are saved in this browser when local storage is available. Download your results before closing the page.</p>
''' + ("<p>These cases replay previously recorded triage decisions through the updated graph. They are not a fresh triage model run.</p>" if args.replayed_triage or args.new_token else "") + "\n".join(sections) + '''<button id="export">Download review results</button>
<script>const run=RUN_ID;const sections=[...document.querySelectorAll('section')];for(const s of sections){const key='triax-phase41-'+run+'-'+s.dataset.case;try{const v=JSON.parse(localStorage.getItem(key)||'{}');s.querySelector('select').value=v.verdict||'';s.querySelector('textarea').value=v.notes||''}catch(e){}s.addEventListener('input',()=>{try{localStorage.setItem(key,JSON.stringify({verdict:s.querySelector('select').value,notes:s.querySelector('textarea').value}))}catch(e){}})}document.querySelector('#export').addEventListener('click',()=>{const rows=sections.map(s=>({case_id:s.dataset.case,verdict:s.querySelector('select').value,notes:s.querySelector('textarea').value}));const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(rows,null,2)],{type:'application/json'}));a.download=EXPORT_NAME;a.click();URL.revokeObjectURL(a.href)});</script></html>'''
    page = page.replace("const run=RUN_ID;", "const run=" + json.dumps(run) + ";").replace(
        "a.download=EXPORT_NAME;", "a.download=" + json.dumps("phase41-new-token-human-review.json" if args.new_token else "phase41-replayed-human-review.json" if args.replayed_triage else "phase41-human-review.json") + ";")
    target = ROOT.parent / "docs" / ("phase41_new_token_review.html" if args.new_token else "phase41_replayed_review.html" if args.replayed_triage else "phase41_human_review.html")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(page, encoding="utf-8")
    print(f"Review page: {target}; cases: {len(paths)}")


if __name__ == "__main__":
    main()
