from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from config.tenant_config import TenantConfig
from evals import regression
from evals.phase34.style_regression import score_style_regression
from graph.prompts.prompts import generate_draft_agent_prompt


def test_eight_saved_drafts_use_candidate_rules_without_models():
    cfg = TenantConfig().model_dump()
    rows = score_style_regression(cfg)
    assert len(rows) == 8
    assert all(row["passed"] for row in rows)
    cfg["banned_words"] = ["Growth"]
    rows = score_style_regression(cfg)
    assert any("banned_word" in row["reasons"] for row in rows)


def test_tone_changes_invalidate_draft_prompt_cache_key():
    args = ("Team", [], "usage", "low", "Summary", "Question")
    warm = generate_draft_agent_prompt(*args, tone="warm")
    direct = generate_draft_agent_prompt(*args, tone="direct")
    assert regression._prompt_hash(warm) != regression._prompt_hash(direct)


@pytest.mark.asyncio
async def test_existing_regression_gate_blocks_style_violation(monkeypatch):
    snapshot = {"wrong": 0, "correct": 6, "partial": 0, "auto_send_rate": 1,
                "auto_send_correct_rate": 1, "wrong_auto_send_count": 0, "details": []}
    evaluator = AsyncMock(side_effect=[dict(snapshot), dict(snapshot)])
    monkeypatch.setattr(regression, "_evaluate_config_snapshot", evaluator)
    monkeypatch.setattr(regression, "get_tenant_config", AsyncMock(return_value=TenantConfig()))
    monkeypatch.setattr(regression, "insert_and_return_id", AsyncMock(return_value=uuid4()))
    result = await regression.run_tenant_regression_eval(uuid4(), TenantConfig(banned_words=["Growth"]))
    assert not result["passed"]
    assert len(result["details"]) == 8
    assert evaluator.await_count == 2
