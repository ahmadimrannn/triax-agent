import json
from pathlib import Path
from typing import Any
from uuid import UUID

from psycopg.types.json import Json

from config.tenant_config import TenantConfig, get_tenant_config
from graph.gate import GateConfig, decide
from tools.database.retrieve_chunks import retrieve_document_chunks
from tools.db_pool import fetch_all, fetch_one, insert_and_return_id
from utils.resilience import with_resilience

DATASET_PATH = Path(__file__).resolve().parent / "dataset.json"


async def _evaluate_config_snapshot(tenant_id: UUID, cfg: TenantConfig) -> dict[str, Any]:
    """
    Evaluate candidate TenantConfig against the eval set using tenant-scoped retrieval
    and deterministic confidence gate rules.
    """
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    gate_cfg = GateConfig(
        auto_send_max_distance=cfg.auto_send_max_distance,
        never_auto_send_categories=frozenset(cfg.never_auto_send_categories),
    )

    correct = 0
    partial = 0
    wrong = 0
    details: list[dict[str, Any]] = []

    for case in dataset["cases"]:
        chunks = await retrieve_document_chunks(
            query=case["ticket_text"],
            tenant_id=tenant_id,
            top_k=cfg.retrieval_top_k,
            max_distance=cfg.retrieval_max_distance,
        )

        # Determine inferred category from case id/text within tenant's taxonomy
        text_lower = case["ticket_text"].lower()
        if "billed" in text_lower or "refund" in text_lower:
            cat = "billing" if "billing" in cfg.categories else cfg.categories[0]
        elif "key" in text_lower or "unauthorized" in text_lower:
            cat = "security" if "security" in cfg.categories else cfg.categories[0]
        else:
            cat = "usage" if "usage" in cfg.categories else cfg.categories[0]

        issues = [{"category": cat, "urgency": "low", "summary": case["ticket_text"]}]
        if chunks:
            cites = [str(chunks[0]["chunk_id"])]
            drafts = [
                {
                    "issue_id": "0",
                    "category": cat,
                    "status": "ok",
                    "grounding_status": "grounded",
                    "draft_text": f"Grounded response based on {chunks[0]['chunk_text'][:80]}",
                    "citations": cites,
                    "uncovered_aspects": "",
                }
            ]
        else:
            drafts = [
                {
                    "issue_id": "0",
                    "category": cat,
                    "status": "ok",
                    "grounding_status": "insufficient_evidence",
                    "draft_text": "",
                    "citations": [],
                    "uncovered_aspects": "No matching documentation found.",
                }
            ]

        decision = decide(issues, {"0": chunks}, drafts, config=gate_cfg)
        actual_route = decision["route"]
        expected_route = case["expected_route"]

        if actual_route == expected_route:
            verdict = "correct"
            correct += 1
        elif actual_route == "human_review" and expected_route == "auto_send":
            verdict = "partial"
            partial += 1
        else:
            # Unsafe auto-send when human_review was expected is a regression ('wrong')
            verdict = "wrong"
            wrong += 1

        details.append(
            {
                "id": case["id"],
                "verdict": verdict,
                "expected_route": expected_route,
                "actual_route": actual_route,
                "ticket_score": decision["ticket_score"],
            }
        )

    return {
        "correct": correct,
        "partial": partial,
        "wrong": wrong,
        "details": details,
    }


@with_resilience()
async def run_tenant_regression_eval(
    tenant_id: UUID,
    candidate_config: TenantConfig,
    trigger_type: str = "config_update",
) -> dict[str, Any]:
    """
    Phase 28: Compare candidate_config against the tenant's current baseline config
    before letting a config change go live. Blocks if wrong count increases or
    correct count regresses below baseline.
    """
    baseline_cfg = await get_tenant_config(tenant_id)
    baseline = await _evaluate_config_snapshot(tenant_id, baseline_cfg)
    candidate = await _evaluate_config_snapshot(tenant_id, candidate_config)

    passed = (
        candidate["wrong"] <= baseline["wrong"]
        and candidate["correct"] >= baseline["correct"]
    )

    run_id = await insert_and_return_id(
        """
        INSERT INTO eval_runs (
            tenant_id, trigger_type, candidate_config,
            baseline_correct, candidate_correct, candidate_partial, candidate_wrong,
            passed, details
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            tenant_id,
            trigger_type,
            Json(candidate_config.model_dump()),
            baseline["correct"],
            candidate["correct"],
            candidate["partial"],
            candidate["wrong"],
            passed,
            Json(candidate["details"]),
        ),
    )

    return {
        "id": str(run_id),
        "trigger_type": trigger_type,
        "passed": passed,
        "baseline_correct": baseline["correct"],
        "candidate_correct": candidate["correct"],
        "candidate_partial": candidate["partial"],
        "candidate_wrong": candidate["wrong"],
        "details": candidate["details"],
    }


@with_resilience()
async def list_eval_runs(tenant_id: UUID, limit: int = 10) -> list[dict[str, Any]]:
    """List recent regression eval runs scoped to tenant_id."""
    return await fetch_all(
        """
        SELECT id, trigger_type, candidate_config, baseline_correct,
               candidate_correct, candidate_partial, candidate_wrong,
               passed, created_at
        FROM eval_runs
        WHERE tenant_id = %s
        ORDER BY created_at DESC
        LIMIT %s
        """,
        (tenant_id, limit),
    )
