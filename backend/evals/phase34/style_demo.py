"""Draft one saved eval ticket under two guides; no judge or embeddings."""

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path


def style_config(*, greeting: str, sign_off: str, required_line: str, max_words: int, tone: str, formality: str):
    return {"tone": tone, "formality": formality, "max_reply_words": max_words, "banned_words": [],
            "language_styles": {"en": {"greeting": greeting, "greeting_no_name": greeting,
                                        "sign_off": sign_off, "sign_off_no_name": sign_off,
                                        "required_lines": [required_line]}}}


async def run(record, output, *, body_style=False):
    from config.llm import rate_limited_ainvoke
    from graph.assembler import assemble_ticket_reply
    from graph.nodes.draft_agent_node import _validate_citations, draft_structured_llm
    from graph.prompts.prompts import generate_draft_agent_prompt

    issue = record["guarded_issues"][0]
    chunks = record["retrieved_results"]["0"]
    guides = {
        "formal": style_config(greeting="Dear customer,", sign_off="Sincerely,\nSupport Team",
                               required_line="We are here to help.", max_words=90, tone="professional", formality="formal"),
        "casual": style_config(greeting="Hey there!", sign_off="Cheers,\nSupport Team",
                               required_line="Thanks for reaching out.", max_words=50, tone="friendly", formality="casual"),
    }
    result = (json.loads(output.read_text(encoding="utf-8")) if output.exists()
              else {"case_id": record["case_id"], "ticket": record["ticket_text"], "guides": {}})
    if result.get("case_id") != record["case_id"]:
        raise RuntimeError("Saved style demo belongs to a different case")
    for label, config in guides.items():
        if label in result["guides"]:
            if result["guides"][label].get("config") != config:
                raise RuntimeError("Saved style guide differs from the current guide")
            continue
        prompt = generate_draft_agent_prompt("Phase 34 Evaluation", chunks, issue["category"], issue["urgency"],
                                            issue["summary"], record["ticket_text"], language="en",
                                            tone=config["tone"], formality=config["formality"])
        if body_style:
            instruction = ("Use complete formal wording and no contractions or emoji." if label == "formal"
                           else "Use a natural conversational contraction in the reply body, such as you can't, without adding facts.")
            prompt += "\nStyle instruction for reply body: " + instruction
        draft = (await rate_limited_ainvoke(draft_structured_llm, prompt)).model_dump()
        valid, invalid = _validate_citations(draft.get("citations", []), chunks, "0", "Phase 34 Evaluation")
        reasons = []
        evidence = "\n".join(str(chunk.get("chunk_text") or "") for chunk in chunks)
        reply, _ = assemble_ticket_reply([{"issue_id": "0"}], {"0": {"draft_text": draft.get("draft_text") or ""}},
                                          {"0": {"decision": "approved"}}, config, language="en", violations=reasons,
                                          evidence=evidence)
        result["guides"][label] = {"config": config, "draft": draft, "reply": reply,
                                   "word_count": len((reply or "").split()), "violations": reasons,
                                   "valid_citations": valid, "invalid_citations": invalid,
                                   "body_word_count": len((draft.get("draft_text") or "").split()),
                                   "body_contractions": re.findall(r"\b[A-Za-z]+[�'](?:s|t|re|ve|ll|d|m)\b", draft.get("draft_text") or "", re.I)}
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--session-c", action="store_true")
    parser.add_argument("--body-style", action="store_true")
    args = parser.parse_args()
    if not args.execute:
        print("Style demo: 2 Gemini chat calls before retries, 0 embeddings, 0 Groq calls")
        return 0
    from evals.eval_core.env import assert_eval_db_isolation, load_eval_env
    load_eval_env()
    if os.getenv("EVAL_MODE") != "1":
        raise RuntimeError("Style demo requires EVAL_MODE=1")
    print(f"Eval database host: {assert_eval_db_isolation()}")
    os.environ["GEMINI_RPM"] = "14"
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    from evals.eval_core.quota import QuotaManager, reset_quota_manager
    from evals.eval_core.replay import RESULTS_DIR
    from evals.phase34.quota import PhaseQuotaManager
    quota_path = RESULTS_DIR / (".phase34-session-c-quota.json" if args.session_c else ".phase34-quota.json")
    limits = {"chat_limit": 250, "embedding_limit": 150} if args.session_c else {}
    manager = PhaseQuotaManager(QuotaManager(reserve=0), quota_path, **limits)
    reset_quota_manager(manager)
    try:
        asyncio.run(run(json.loads(args.record.read_text(encoding="utf-8")), args.output, body_style=args.body_style))
        return 0
    finally:
        print(f"Quota after run: {manager.snapshot()}")
        reset_quota_manager(None)
        manager.close()


if __name__ == "__main__":
    raise SystemExit(main())

