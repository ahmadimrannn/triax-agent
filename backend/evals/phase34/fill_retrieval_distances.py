"""Measure the expected chunk distance for saved top-five misses."""

import asyncio
import json
import os
import sys
from pathlib import Path

from evals.phase34.run_retrieval import write_checkpoint


async def run(cases_dir: Path):
    from tools import db_pool
    from tools.database.tenants import get_tenant_by_slug
    from utils.get_embeddings import get_embeddings

    await db_pool.init_db_pool()
    try:
        tenant = await get_tenant_by_slug("eval-brightpath")
        if not tenant:
            raise RuntimeError("The expected eval tenant does not exist")
        for path in sorted(cases_dir.glob("*.json")):
            row = json.loads(path.read_text(encoding="utf-8"))
            for field, query_key in (("native", "question"), ("summary_query", "summary")):
                result = row.get(field)
                if not result or result.get("hit_top5") or result.get("distance") is not None:
                    continue
                vector = await get_embeddings(row[query_key])
                chunks = await db_pool.fetch_all("""SELECT c.id::text AS id, c.chunk_text,
                    c.embedding <=> %s::vector AS distance FROM document_chunks c
                    JOIN documents d ON d.id = c.document_id AND d.tenant_id = c.tenant_id
                    WHERE c.tenant_id = %s AND d.title = %s AND c.embedding IS NOT NULL
                    ORDER BY distance""", (vector, tenant["id"], row["doc"]))
                matches = [chunk for chunk in chunks if all(text.casefold() in str(chunk["chunk_text"]).casefold()
                                                              for text in row["required_chunk_text"])]
                if matches:
                    result["distance"] = matches[0]["distance"]
                    result["expected_chunk_id"] = matches[0]["id"]
                else:
                    result["distance_error"] = "No expected chunk contains all answer markers"
                write_checkpoint(path, row)
    finally:
        await db_pool.close_db_pool()


def main():
    from evals.eval_core.env import assert_eval_db_isolation, load_eval_env
    load_eval_env()
    if os.getenv("EVAL_MODE") != "1":
        raise RuntimeError("Retrieval evaluation requires EVAL_MODE=1")
    print(f"Eval database host: {assert_eval_db_isolation()}")
    os.environ["GEMINI_RPM"] = "14"
    os.environ["GEMINI_EMBEDDING_RPM"] = "14"
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    from evals.eval_core.quota import QuotaExceededError, QuotaManager, reset_quota_manager
    from evals.eval_core.replay import RESULTS_DIR
    from evals.phase34.quota import PhaseQuotaManager
    manager = PhaseQuotaManager(QuotaManager(reserve=0), RESULTS_DIR / ".phase34-quota.json")
    reset_quota_manager(manager)
    try:
        asyncio.run(run(RESULTS_DIR / "phase34-retrieval" / "cases"))
        return 0
    except QuotaExceededError as exc:
        print(f"Quota stop: {exc}")
        return 3
    finally:
        print(f"Quota after run: {manager.snapshot()}")
        reset_quota_manager(None)
        manager.close()


if __name__ == "__main__":
    raise SystemExit(main())
