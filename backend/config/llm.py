import asyncio
import os
from typing import Any
import weakref

from aiolimiter import AsyncLimiter
from dotenv import load_dotenv
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_google_genai import ChatGoogleGenerativeAI

from config.settings import GEMINI_RPM, LLM_MODEL_NAME
from utils.resilience import with_resilience

load_dotenv()

CALL_TIMEOUT_SECONDS = 60

_llm_limiters: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, AsyncLimiter] = weakref.WeakKeyDictionary()


def _get_llm_limiter() -> AsyncLimiter:
    loop = asyncio.get_running_loop()
    limiter = _llm_limiters.get(loop)
    if limiter is None:
        limiter = AsyncLimiter(GEMINI_RPM, time_period=60)
        _llm_limiters[loop] = limiter
    return limiter

model = ChatGoogleGenerativeAI(
    model=LLM_MODEL_NAME,
    max_retries=0,
)


class _TokenCaptureHandler(AsyncCallbackHandler):
    def __init__(self, out: dict[str, int]):
        self.out = out

    async def on_llm_end(self, response: Any, **kwargs: Any) -> None:
        for gen_list in getattr(response, "generations", []) or []:
            for gen in gen_list:
                msg = getattr(gen, "message", None)
                meta = getattr(msg, "usage_metadata", None) or {}
                if meta:
                    self.out["input_tokens"] = self.out.get("input_tokens", 0) + int(meta.get("input_tokens", 0) or 0)
                    self.out["output_tokens"] = self.out.get("output_tokens", 0) + int(meta.get("output_tokens", 0) or 0)
                    self.out["total_tokens"] = self.out.get("total_tokens", 0) + int(meta.get("total_tokens", 0) or 0)


@with_resilience(timeout=None)
async def _invoke_with_resilience(runnable, *args, **call_kwargs):
    return await asyncio.wait_for(
        runnable.ainvoke(*args, **call_kwargs),
        timeout=CALL_TIMEOUT_SECONDS,
    )


async def rate_limited_ainvoke(runnable, *args, token_usage_out: dict[str, int] | None = None, **kwargs):
    """
    Every Gemini call in the app should go through this, not runnable.ainvoke
    directly. Acquires one limiter slot per logical call (retries do not burn
    extra limiter slots).
    """
    # Count eval chat calls only in eval mode.
    if os.getenv("EVAL_MODE") == "1":
        # Import lazily so normal runs do not load eval code.
        from evals.eval_core.quota import count_chat_call
        # Count one chat call.
        count_chat_call()
    call_kwargs = dict(kwargs)
    if token_usage_out is not None:
        token_usage_out.setdefault("input_tokens", 0)
        token_usage_out.setdefault("output_tokens", 0)
        token_usage_out.setdefault("total_tokens", 0)
        config = dict(call_kwargs.get("config") or {})
        callbacks = list(config.get("callbacks") or [])
        callbacks.append(_TokenCaptureHandler(token_usage_out))
        config["callbacks"] = callbacks
        call_kwargs["config"] = config

    async with _get_llm_limiter():
        return await _invoke_with_resilience(runnable, *args, **call_kwargs)
