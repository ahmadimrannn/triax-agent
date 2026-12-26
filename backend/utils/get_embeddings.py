import asyncio
import os
import weakref

import numpy as np
from aiolimiter import AsyncLimiter
from dotenv import load_dotenv
from google import genai
from google.genai import types

from config.settings import GEMINI_EMBEDDING_CONCURRENCY, GEMINI_EMBEDDING_RPM
from utils.resilience import with_resilience

load_dotenv()

_MODEL = "gemini-embedding-001"
_EMBED_DIM = 384
_client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

# Dedicated embedding rate limiter and concurrency semaphore (separate from chat GEMINI_RPM)
_limiters: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, AsyncLimiter] = weakref.WeakKeyDictionary()
_semaphores: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = weakref.WeakKeyDictionary()


def _get_embedding_controls() -> tuple[AsyncLimiter, asyncio.Semaphore]:
    loop = asyncio.get_running_loop()
    limiter = _limiters.get(loop)
    if limiter is None:
        limiter = (AsyncLimiter(1, time_period=60 / max(1, min(GEMINI_EMBEDDING_RPM, 14))) if os.getenv("EVAL_MODE") == "1"
                   else AsyncLimiter(GEMINI_EMBEDDING_RPM, time_period=60))
        _limiters[loop] = limiter
    semaphore = _semaphores.get(loop)
    if semaphore is None:
        semaphore = asyncio.Semaphore(GEMINI_EMBEDDING_CONCURRENCY)
        _semaphores[loop] = semaphore
    return limiter, semaphore


def _embed_sync(chunk: str) -> list[float]:
    response = _client.models.embed_content(
        model=_MODEL,
        contents=chunk,
        config=types.EmbedContentConfig(output_dimensionality=_EMBED_DIM),
    )
    values = response.embeddings[0].values
    vector = np.asarray(values, dtype=np.float32)
    norm = np.linalg.norm(vector)
    if norm == 0:
        raise ValueError("Embedding model returned a zero vector.")
    return (vector / norm).tolist()


@with_resilience()
async def get_embeddings(chunk: str) -> list[float]:
    if not chunk:
        raise ValueError("Cannot generate an embedding for empty text.")
    # Count eval embedding calls only in eval mode.
    if os.getenv("EVAL_MODE") == "1":
        # Import lazily so normal runs do not load eval code.
        from evals.eval_core.quota import count_embedding_call
        # Count one embedding call.
        count_embedding_call()
    limiter, semaphore = _get_embedding_controls()
    async with semaphore:
        async with limiter:
            return await asyncio.to_thread(_embed_sync, chunk)


if __name__ == "__main__":
    async def main():
        chunk = "my name is ahmad"
        embeddings = await get_embeddings(chunk)
        print("Length of embeddings:", len(embeddings))
        print(embeddings[:5])

    asyncio.run(main())
