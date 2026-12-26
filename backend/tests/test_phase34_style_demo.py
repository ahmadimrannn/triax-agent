from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from config import llm
from evals.phase34.style_demo import run
from evals.phase34.render_style_demo import render


@pytest.mark.asyncio
async def test_style_demo_uses_two_guides_and_resumes(monkeypatch, tmp_path):
    fake = AsyncMock(return_value=SimpleNamespace(model_dump=lambda: {
        "grounding_status": "grounded", "draft_text": "The limit is 300.",
        "citations": ["chunk"], "uncovered_aspects": [],
    }))
    monkeypatch.setattr(llm, "rate_limited_ainvoke", fake)
    record = {"case_id": "demo", "ticket_text": "What is the limit?",
              "guarded_issues": [{"category": "usage", "urgency": "low", "summary": "limit"}],
              "retrieved_results": {"0": [{"chunk_id": "chunk", "chunk_text": "The limit is 300.", "distance": 0.1}]}}
    output = tmp_path / "demo.json"
    first = await run(record, output)
    second = await run(record, output)
    assert fake.await_count == 2
    assert first == second
    assert first["guides"]["formal"]["reply"] != first["guides"]["casual"]["reply"]
    assert all(not value["violations"] for value in first["guides"].values())
    assert "| Reply |" in render(first)
