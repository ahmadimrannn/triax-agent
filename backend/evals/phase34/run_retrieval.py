"""Compare native queries and triage summaries on the isolated eval KB."""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from evals.phase34.retrieval_cases import retrieval_cases


def write_checkpoint(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


async def run(cases, output, tenant_slug):
    from evals.eval_core.quota import QuotaExceededError
    from graph.nodes.triage_agent_node import triage_structured_llm
    from graph.prompts.prompts import generate_triage_agent_prompt
    from config.llm import rate_limited_ainvoke
    from tools import db_pool
    from tools.database.retrieve_chunks import retrieve_document_chunks
    from tools.database.tenants import get_tenant_by_slug

    await db_pool.init_db_pool()
    try:
        tenant = await get_tenant_by_slug(tenant_slug)
        if not tenant or not tenant_slug.startswith("eval-"):
            raise RuntimeError("The named eval tenant does not exist")
        tenant_id = tenant["id"]
        async def lookup(query, case):
            chunks = await retrieve_document_chunks(query, tenant_id, top_k=5, max_distance=2.0)
            ids = [str(chunk["chunk_id"]) for chunk in chunks]
            rows = await db_pool.fetch_all("""SELECT c.id::text AS id, d.title FROM document_chunks c
                JOIN documents d ON d.id = c.document_id AND d.tenant_id = c.tenant_id
                WHERE c.tenant_id = %s AND c.id::text = ANY(%s)""", (tenant_id, ids))
            titles = {row["id"]: row["title"] for row in rows}
            matches = [chunk for chunk in chunks if titles.get(str(chunk["chunk_id"])) == case["doc"] and
                       all(text.casefold() in str(chunk.get("chunk_text") or "").casefold()
                           for text in case["required_chunk_text"])]
            return {"hit_top5": bool(matches), "distance": matches[0]["distance"] if matches else None,
                    "top5": [{"chunk_id": str(chunk["chunk_id"]), "distance": chunk["distance"],
                              "document": titles.get(str(chunk["chunk_id"]))} for chunk in chunks]}

        for case in cases:
            path = output / f"{case['id']}.json"
            row = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {**case}
            try:
                if "native" not in row:
                    row["native"] = await lookup(case["question"], case)
                    write_checkpoint(path, row)
                if "summary" not in row:
                    response = await rate_limited_ainvoke(
                        triage_structured_llm, generate_triage_agent_prompt(case["question"], kb_language="en"))
                    if len(response.issues) != 1:
                        raise RuntimeError(f"Expected one summary, got {len(response.issues)}")
                    row["summary"] = response.issues[0].summary
                    write_checkpoint(path, row)
                if "summary_query" not in row:
                    row["summary_query"] = await lookup(row["summary"], case)
                    write_checkpoint(path, row)
            except QuotaExceededError:
                write_checkpoint(path, row)
                raise
            except Exception as exc:
                row["error"] = f"{type(exc).__name__}: {exc}"
                write_checkpoint(path, row)
    finally:
        await db_pool.close_db_pool()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default="phase34-retrieval")
    parser.add_argument("--tenant-slug", default="eval-brightpath")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if args.run_id != "phase34-retrieval":
        parser.error("run ID must be phase34-retrieval")
    cases = retrieval_cases()
    print(f"{len(cases)} cases; up to 60 Gemini chat and 120 embedding calls before retries; 0 Groq calls")
    if not args.execute:
        return 0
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
        asyncio.run(run(cases, RESULTS_DIR / args.run_id / "cases", args.tenant_slug))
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
