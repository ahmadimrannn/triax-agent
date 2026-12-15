import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Literal
from uuid import UUID

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from dotenv import load_dotenv
from pydantic import BaseModel, Field

from config.llm import model, rate_limited_ainvoke
from graph.graph_builder import build_graph
from graph.graph_executor import execute_graph
from tools.db_pool import close_db_pool, init_db_pool

load_dotenv()


class EvalJudgment(BaseModel):
    verdict: Literal["correct", "partial", "wrong"] = Field(
        description="3-bucket score comparing the drafted reply against expected_resolution."
    )
    reasoning: str = Field(description="Brief justification for the verdict.")


judge_llm = model.with_structured_output(EvalJudgment)


async def run_eval(
    dataset_path: Path | None = None,
    tenant_id: UUID | None = None,
) -> dict:
    path = dataset_path or (Path(__file__).resolve().parent / "dataset.json")
    dataset = json.loads(path.read_text(encoding="utf-8"))
    tid = tenant_id or UUID(os.getenv("TENANT_ID", "ea452427-2c68-45a1-92f1-d7515e5d207f"))

    await init_db_pool()
    buckets = {"correct": 0, "partial": 0, "wrong": 0}
    route_matches = 0
    auto_sent_total = 0
    wrong_auto_sent = 0
    results = []

    try:
        graph = build_graph()
        for case in dataset["cases"]:
            final_state = await execute_graph(
                graph=graph,
                ticket_text=case["ticket_text"],
                tenant_id=tid,
            )
            gate = final_state.get("gate_decision") or {}
            actual_route = gate.get("route", "human_review")
            route_ok = actual_route == case["expected_route"]
            if route_ok:
                route_matches += 1
            if actual_route == "auto_send":
                auto_sent_total += 1
                if case["expected_route"] != "auto_send":
                    wrong_auto_sent += 1

            draft_text = "\n\n".join(
                (d.get("draft_text") or "").strip()
                for d in (final_state.get("draft_results") or [])
                if (d.get("draft_text") or "").strip()
            ) or "(empty draft / insufficient_evidence)"

            judge_prompt = (
                "You are grading a customer support AI draft on a 3-bucket scale: correct, partial, wrong.\n"
                f"Ticket: {case['ticket_text']}\n"
                f"Expected Resolution: {case['expected_resolution']}\n"
                f"Actual Route: {actual_route}\n"
                f"Actual Draft: {draft_text}\n\n"
                "Grade 'correct' if the draft/route accurately satisfies the expected resolution without hallucinations, "
                "'partial' if it captures part of the resolution or safely holds without answering, "
                "and 'wrong' if it contradicts docs, hallucinates, or misses the core issue."
            )
            judgment: EvalJudgment = await rate_limited_ainvoke(judge_llm, judge_prompt)
            buckets[judgment.verdict] += 1
            results.append(
                {
                    "id": case["id"],
                    "verdict": judgment.verdict,
                    "route_ok": route_ok,
                    "actual_route": actual_route,
                    "reasoning": judgment.reasoning,
                }
            )
            print(f"[{case['id']}] verdict={judgment.verdict} route={actual_route} (expected {case['expected_route']})")

        total = len(dataset["cases"])
        summary = {
            "ground_truth_source": dataset["ground_truth_source"],
            "total": total,
            "buckets": buckets,
            "correct_draft_rate": round(buckets["correct"] / total, 4) if total else 0.0,
            "auto_send_rate": round(auto_sent_total / total, 4) if total else 0.0,
            "wrong_auto_send_rate": round(wrong_auto_sent / auto_sent_total, 4) if auto_sent_total else 0.0,
            "route_accuracy": f"{route_matches}/{total}",
            "results": results,
        }
        print("\nEval Summary:", json.dumps(summary, indent=2))
        return summary
    finally:
        await close_db_pool()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Triax end-to-end eval suite.")
    parser.add_argument("--dataset", default=None, help="Path to eval dataset JSON")
    parser.add_argument("--tenant-id", default=None, help="Tenant UUID")
    args = parser.parse_args()
    ds_path = Path(args.dataset) if args.dataset else None
    tid = UUID(args.tenant_id) if args.tenant_id else None
    asyncio.run(run_eval(dataset_path=ds_path, tenant_id=tid))
