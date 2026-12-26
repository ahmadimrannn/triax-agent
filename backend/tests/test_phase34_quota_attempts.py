from unittest.mock import AsyncMock, patch

import pytest

from config import llm
from evals.eval_core import quota
from utils.resilience import with_resilience


@pytest.mark.asyncio
async def test_retried_chat_attempts_each_consume_quota(monkeypatch, tmp_path):
    class RetryOnce(Exception):
        status_code = 429

    runnable = AsyncMock()
    runnable.ainvoke.side_effect = [RetryOnce("429; Please retry in 0.01s"), "ok"]
    manager = quota.QuotaManager(chat_limit=3, embedding_limit=3, reserve=0, state_path=tmp_path / "quota.json")
    monkeypatch.setenv("EVAL_MODE", "1")
    quota.reset_quota_manager(manager)
    try:
        with patch("utils.resilience.asyncio.sleep", new=AsyncMock()):
            assert await llm.rate_limited_ainvoke(runnable, "prompt") == "ok"
        assert manager.chat == 2
        assert runnable.ainvoke.await_count == 2
    finally:
        quota.reset_quota_manager(None)


@pytest.mark.asyncio
async def test_eval_long_429_stops_without_retry(monkeypatch, tmp_path):
    class QuotaError(Exception):
        status_code = 429

    runnable = AsyncMock()
    runnable.ainvoke.side_effect = QuotaError("429 daily quota; Please retry in 55s")
    manager = quota.QuotaManager(chat_limit=3, embedding_limit=3, reserve=0, state_path=tmp_path / "quota.json")
    monkeypatch.setenv("EVAL_MODE", "1")
    quota.reset_quota_manager(manager)
    try:
        with pytest.raises(quota.QuotaExceededError, match="55"):
            await llm.rate_limited_ainvoke(runnable, "prompt")
        assert runnable.ainvoke.await_count == 1
        assert manager.chat == 1
    finally:
        quota.reset_quota_manager(None)


@pytest.mark.asyncio
async def test_nested_retry_does_not_repeat_quota_stop():
    calls = 0

    @with_resilience()
    async def operation():
        nonlocal calls
        calls += 1
        try:
            raise RuntimeError("429 daily")
        except RuntimeError as cause:
            raise quota.QuotaExceededError("quota stop") from cause

    with pytest.raises(quota.QuotaExceededError):
        await operation()
    assert calls == 1
