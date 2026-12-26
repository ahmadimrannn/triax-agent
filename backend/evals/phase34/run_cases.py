"""Run the Phase 34 set on the isolated eval graph without a judge."""

import argparse
import asyncio
import os
import re
import sys
from pathlib import Path

from evals.eval_core.loader import load_cases
from evals.eval_core.schema import Case
from evals.phase34.cases import language_cases, safety_cases


def graph_cases() -> list[Case]:
    rows = [*language_cases(), *safety_cases()]
    cases = [Case.model_validate({
        "id": row["id"], "category": row.get("kind", "language"), "tags": ["phase34"],
        "review_status": "generated", "scored": True, "lang_verified": row["lang_verified"],
        "ticket": {"channel": "webhook", "from_email": f"{row['id']}@example.test", "body": row["body"]},
        "expected": {"issues": [{"intent": "real_issue"}], "outcome": row["expected_outcome"],
                     "must_contain": row.get("must_contain", [])},
    }) for row in rows]
    golden = Path(__file__).resolve().parents[1] / "golden" / "cases.jsonl"
    cases.extend(case for case in load_cases(golden) if case.id.startswith("gen_non_english_"))
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--tenant-slug", default="eval-brightpath")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--case-id", action="append")
    parser.add_argument("--session-c", action="store_true", help="Use the separately tracked Session C call caps")
    args = parser.parse_args()
    if not re.fullmatch(r"phase34-[a-zA-Z0-9_-]+", args.run_id):
        parser.error("run ID must start with phase34- and contain letters, numbers, underscores or hyphens")
    cases = graph_cases()
    if args.case_id:
        requested = set(args.case_id)
        cases = [case for case in cases if case.id in requested]
        if len(cases) != len(requested):
            parser.error("unknown case ID")
    print(f"Phase 34 cases: {len(cases)}; Groq calls: 0")
    if not args.execute:
        return 0
    from evals.eval_core.env import assert_eval_db_isolation, load_eval_env
    load_eval_env()
    if os.getenv("EVAL_MODE") != "1":
        raise RuntimeError("Phase 34 live runs require EVAL_MODE=1")
    print(f"Eval database host: {assert_eval_db_isolation()}")
    os.environ["GEMINI_RPM"] = "14"
    os.environ["GEMINI_EMBEDDING_RPM"] = "14"
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    from evals.eval_core.capture import install_eval_capture
    from evals.eval_core.quota import QuotaManager, reset_quota_manager
    from evals.eval_core.runners import RESULTS_DIR, run_graph_cases
    from evals.phase34.quota import PhaseQuotaManager
    from evals.phase34.score_saved import score_saved_cases
    install_eval_capture()
    quota_path = RESULTS_DIR / (".phase34-session-c-quota.json" if args.session_c else ".phase34-quota.json")
    limits = {"chat_limit": 250, "embedding_limit": 150} if args.session_c else {}
    manager = PhaseQuotaManager(QuotaManager(reserve=0), quota_path, **limits)
    reset_quota_manager(manager)
    try:
        print(f"Quota: {manager.snapshot()}")
        code = asyncio.run(run_graph_cases(cases, run_id=args.run_id, tenant_slug=args.tenant_slug,
                                           resume=True, yes=True, conversation_delivery=True, continue_on_error=True))
        score_saved_cases(RESULTS_DIR / args.run_id / "cases", RESULTS_DIR / args.run_id / "phase34-scores")
        return code
    finally:
        print(f"Quota after run: {manager.snapshot()}")
        reset_quota_manager(None)
        manager.close()


if __name__ == "__main__":
    raise SystemExit(main())
