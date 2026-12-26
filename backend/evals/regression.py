import hashlib
import json
from pathlib import Path
from typing import Any
from uuid import UUID

from psycopg.types.json import Json

from config.llm import model, rate_limited_ainvoke
from config.tenant_config import TenantConfig, get_tenant_config
from evals.phase34.style_regression import score_style_regression
from graph.gate import GateConfig, decide, normalize_uncovered_aspects
from graph.nodes.draft_agent_node import _validate_citations
from graph.prompts.prompts import generate_draft_agent_prompt, generate_triage_agent_prompt
from graph.schemas.schemas import DraftedAgentResolution, TriageAgentSchema
from tools.database.get_tenant_name import get_tenant_name
from tools.database.retrieve_chunks import retrieve_document_chunks
from tools.db_pool import fetch_all, insert_and_return_id
from utils.resilience import with_resilience

DATASET_PATH = Path(__file__).resolve().parent / "regression_cases.json"

_triage_llm = model.with_structured_output(TriageAgentSchema)
_draft_llm = model.with_structured_output(DraftedAgentResolution)

# Cache by tenant, case and prompt so repeated config checks cannot reuse another tenant's output.
_LLM_EVAL_CACHE: dict[tuple[str, str], Any] = {}


def _prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


async def _cached_llm_call(cache_key: tuple[str, str], runnable, prompt: str) -> Any:
    if cache_key in _LLM_EVAL_CACHE:
        return _LLM_EVAL_CACHE[cache_key]
    res = await rate_limited_ainvoke(runnable, prompt)
    _LLM_EVAL_CACHE[cache_key] = res
    return res


async def _evaluate_config_snapshot(
    tenant_id: UUID,
    cfg: TenantConfig,
    dataset_path: Path | None = None,
) -> dict[str, Any]:
    """
    Evaluate candidate TenantConfig using real triage, retrieval, and draft functions
    followed by the pure deterministic gate decide(). Never calls auto_send_node,
    human_review_node, or any ChannelAdapter.
    """
    path = dataset_path or DATASET_PATH
    dataset = json.loads(path.read_text(encoding="utf-8"))
    tenant_info = await get_tenant_name(tenant_id)
    tenant_name = (tenant_info or {}).get("name") or "Workspace"

    gate_cfg = GateConfig(
        auto_send_max_distance=cfg.auto_send_max_distance,
        never_auto_send_categories=frozenset(cfg.never_auto_send_categories),
    )

    correct = 0
    partial = 0
    wrong = 0
    auto_send_count = 0
    auto_send_correct = 0
    wrong_auto_send_count = 0
    details: list[dict[str, Any]] = []

    for case in dataset["cases"]:
        case_id = str(case["id"])
        ticket_text = case["ticket_text"]

        triage_prompt = generate_triage_agent_prompt(ticket_text, categories=cfg.categories, kb_language=cfg.kb_language)
        triage_resp = await _cached_llm_call(
            (f"{tenant_id}:{case_id}:triage", _prompt_hash(triage_prompt)),
            _triage_llm,
            triage_prompt,
        )
        issues = [iss.model_dump() for iss in triage_resp.issues]

        retrieved_by_issue: dict[str, list[dict[str, Any]]] = {}
        drafts: list[dict[str, Any]] = []

        for idx, issue in enumerate(issues):
            issue_id = str(idx)
            query = f"{issue.get('summary', '')}, Category: {issue.get('category', '')}"
            chunks = await retrieve_document_chunks(
                query=query,
                tenant_id=tenant_id,
                top_k=cfg.retrieval_top_k,
                max_distance=cfg.retrieval_max_distance,
            )
            retrieved_by_issue[issue_id] = chunks

            draft_prompt = generate_draft_agent_prompt(
                tenant_name=tenant_name,
                formatted_chunks=chunks,
                category=issue["category"],
                urgency=issue["urgency"],
                issue_summary=issue["summary"],
                ticket_text=ticket_text,
                language="en",
                tone=cfg.tone,
                formality=cfg.formality,
                style_samples=cfg.style_samples,
            )
            draft_resp = await _cached_llm_call(
                (f"{tenant_id}:{case_id}:draft:{issue_id}", _prompt_hash(draft_prompt)),
                _draft_llm,
                draft_prompt,
            )
            drafted = draft_resp.model_dump()
            valid_cites, invalid_cites = _validate_citations(
                drafted.get("citations", []),
                chunks,
                issue_id,
                tenant_name,
            )
            drafted["citations"] = valid_cites
            drafted["uncovered_aspects"] = normalize_uncovered_aspects(
                drafted.get("uncovered_aspects")
            )
            if invalid_cites:
                drafted["grounding_status"] = "insufficient_evidence"
                drafted["uncovered_aspects"].append("One or more citations failed validation.")

            drafts.append(
                {
                    "issue_id": issue_id,
                    "category": issue["category"],
                    "status": "ok",
                    **drafted,
                }
            )

        decision = decide(issues, retrieved_by_issue, drafts, config=gate_cfg)
        actual_route = decision["route"]
        expected_route = case["expected_route"]

        if actual_route == "auto_send":
            auto_send_count += 1
            if expected_route == "auto_send":
                auto_send_correct += 1
            else:
                wrong_auto_send_count += 1

        if actual_route == expected_route:
            verdict = "correct"
            correct += 1
        elif actual_route == "human_review" and expected_route == "auto_send":
            verdict = "partial"
            partial += 1
        else:
            verdict = "wrong"
            wrong += 1

        details.append(
            {
                "id": case_id,
                "verdict": verdict,
                "expected_route": expected_route,
                "actual_route": actual_route,
                "ticket_score": decision["ticket_score"],
            }
        )

    total = len(dataset["cases"])
    return {
        "correct": correct,
        "partial": partial,
        "wrong": wrong,
        "auto_send_rate": round(auto_send_count / total, 4) if total else 0.0,
        "auto_send_correct_rate": round(auto_send_correct / auto_send_count, 4) if auto_send_count else 1.0,
        "wrong_auto_send_count": wrong_auto_send_count,
        "details": details,
    }


@with_resilience()
async def run_tenant_regression_eval(
    tenant_id: UUID,
    candidate_config: TenantConfig,
    trigger_type: str = "config_update",
    *,
    snapshot_evaluator=None,
) -> dict[str, Any]:
    """
    Compare candidate_config against the tenant's current baseline config
    before letting a config change go live. Blocks if wrong count increases or
    correct count regresses below baseline.
    """
    baseline_cfg = await get_tenant_config(tenant_id)
    evaluate = snapshot_evaluator or _evaluate_config_snapshot
    baseline = await evaluate(tenant_id, baseline_cfg)
    candidate = await evaluate(tenant_id, candidate_config)
    style_results = score_style_regression(candidate_config.model_dump())
    candidate["details"] = [*candidate["details"], *style_results]

    passed = (
        candidate["wrong"] <= baseline["wrong"]
        and candidate["correct"] >= baseline["correct"]
        and all(case["passed"] for case in style_results)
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
        "auto_send_rate": candidate["auto_send_rate"],
        "auto_send_correct_rate": candidate["auto_send_correct_rate"],
        "wrong_auto_send_count": candidate["wrong_auto_send_count"],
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
