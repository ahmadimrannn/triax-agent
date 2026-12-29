"""Make at most one Gemini chat request using environment configuration only."""
import asyncio
import os
import tempfile
from pathlib import Path


async def main():
    if not os.environ.get("GEMINI_API_KEY") and not os.environ.get("GOOGLE_API_KEY"):
        raise SystemExit("A Gemini API key must be present in the process environment.")
    os.environ["EVAL_MODE"] = "1"
    import dotenv
    dotenv.load_dotenv = lambda *args, **kwargs: False
    from evals.eval_core.quota import RunBudgetQuota, reset_quota_manager
    from config.llm import model, rate_limited_ainvoke

    with tempfile.TemporaryDirectory(prefix="triax-gemini-smoke-") as directory:
        reset_quota_manager(RunBudgetQuota(chat_budget=1, embedding_budget=0, chat_limit=1,
                                           embedding_limit=0, reserve=0, state_path=Path(directory) / "quota.json"))
        await rate_limited_ainvoke(model, "Reply with OK.")
    print("Gemini connectivity check succeeded.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception:
        raise SystemExit("Gemini connectivity check failed.") from None
