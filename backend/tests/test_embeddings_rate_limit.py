import asyncio
import time
from unittest.mock import patch

import pytest

from config.llm import _get_llm_limiter
from config.settings import GEMINI_EMBEDDING_CONCURRENCY
from utils import get_embeddings as emb_mod


class _Fake429Error(Exception):
    status_code = 429


@pytest.mark.asyncio
async def test_50_chunks_respect_concurrency_and_separate_limiter():
    active = 0
    max_active = 0

    def fake_embed_sync(chunk: str) -> list[float]:
        nonlocal active, max_active
        active += 1
        if active > max_active:
            max_active = active
        time.sleep(0.01)
        active -= 1
        return [0.1] * 384

    limiter, _ = emb_mod._get_embedding_controls()
    assert limiter is not _get_llm_limiter()

    with (
        patch.object(emb_mod, "_embed_sync", side_effect=fake_embed_sync),
        patch.object(limiter, "max_rate", 1000),
    ):
        results = await asyncio.gather(*[emb_mod.get_embeddings(f"chunk {i}") for i in range(50)])

    assert len(results) == 50
    assert max_active <= GEMINI_EMBEDDING_CONCURRENCY


@pytest.mark.asyncio
async def test_embedding_retries_on_forced_429():
    calls = 0

    def flaky_embed_sync(chunk: str) -> list[float]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise _Fake429Error("rate limited")
        return [0.2] * 384

    with (
        patch.object(emb_mod, "_embed_sync", side_effect=flaky_embed_sync),
        patch("utils.resilience.asyncio.sleep", return_value=None),
    ):
        vec = await emb_mod.get_embeddings("hello world")

    assert calls == 2
    assert len(vec) == 384
