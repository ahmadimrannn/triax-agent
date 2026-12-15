import json
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from config.tenant_config import TenantConfig
from evals import regression
from graph.schemas.schemas import DraftedAgentResolution, TicketIssue, TriageAgentSchema


def test_real_and_adversarial_datasets_valid_schema():
    for fname in ("real_dataset.json", "adversarial_dataset.json"):
        data = json.loads((Path(__file__).resolve().parents[1] / "evals" / fname).read_text(encoding="utf-8"))
        assert "cases" in data and len(data["cases"]) >= 8
        ids = set()
        for c in data["cases"]:
            assert c["id"] not in ids
            ids.add(c["id"])
            assert c["expected_route"] in {"auto_send", "human_review"}
            assert c["ticket_text"].strip()


@pytest.mark.asyncio
async def test_regression_blocks_loose_distance_and_caches_llm():
    regression._LLM_EVAL_CACHE.clear()
    tenant_id = uuid.uuid4()
    chunk_id = str(uuid.uuid4())

    triage_calls = 0

    async def fake_rate_limited(runnable, prompt, **kwargs):
        nonlocal triage_calls
        if runnable is regression._triage_llm:
            triage_calls += 1
            ticket_part = prompt.split("Ticket Text:")[-1].split("When to split")[0].lower()
            cat = (
                "billing"
                if ("refund" in ticket_part or "billed" in ticket_part)
                else ("security" if "leaked" in ticket_part else "usage")
            )
            summary = "hardware dongle" if "dongle" in ticket_part else "support issue"
            return TriageAgentSchema(issues=[TicketIssue(category=cat, urgency="low", summary=summary)])
        return DraftedAgentResolution(
            grounding_status="grounded",
            draft_text="Grounded answer.",
            citations=[chunk_id],
            uncovered_aspects=[],
        )

    async def fake_retrieve(query, tenant_id, top_k=5, max_distance=0.6):
        dist = 0.72 if "dongle" in query.lower() or "hardware" in query.lower() else 0.20
        if dist > max_distance:
            return []
        return [{"chunk_id": chunk_id, "chunk_text": "Docs text", "distance": dist}]

    baseline = TenantConfig(auto_send_max_distance=0.50, retrieval_max_distance=0.80)
    loose = TenantConfig(auto_send_max_distance=0.85, retrieval_max_distance=0.85)

    with (
        patch.object(regression, "get_tenant_config", new=AsyncMock(return_value=baseline)),
        patch.object(regression, "get_tenant_name", new=AsyncMock(return_value={"name": "Test"})),
        patch.object(regression, "retrieve_document_chunks", side_effect=fake_retrieve),
        patch.object(regression, "rate_limited_ainvoke", side_effect=fake_rate_limited),
        patch.object(regression, "insert_and_return_id", new=AsyncMock(return_value=uuid.uuid4())),
    ):
        ok_res = await regression.run_tenant_regression_eval(tenant_id, baseline)
        assert ok_res["passed"] is True

        bad_res = await regression.run_tenant_regression_eval(tenant_id, loose)
        assert bad_res["passed"] is False
        assert bad_res["wrong_auto_send_count"] >= 1
        assert triage_calls == 6
