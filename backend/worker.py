import asyncio
import logging
import sys
from uuid import UUID

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from dotenv import load_dotenv

from graph.graph_builder import build_graph
from graph.graph_executor import execute_graph, execute_normalized_ticket
from integrations.gmail.poller import poll_once
from integrations.registry import get_adapter
from tools import db_pool
from tools.database.integrations import ticket_exists
from tools.database.jobs import claim_next_job, fail_or_dead_letter_job, mark_job_done
from tools.db_pool import close_db_pool, init_db_pool

load_dotenv()
logger = logging.getLogger(__name__)


async def process_one_job(graph, job: dict) -> None:
    job_id: UUID = job["id"]
    tenant_id: UUID = job["tenant_id"]
    job_type: str = job["job_type"]
    payload: dict = job.get("payload") or {}

    try:
        if job_type == "inbound_ticket":
            source = payload["source"]
            raw = payload["raw"]
            adapter = get_adapter(source, tenant_id)
            ticket = adapter.parse_inbound(raw)
            if not await ticket_exists(tenant_id, source, ticket.external_id):
                await execute_normalized_ticket(graph, ticket)
        elif job_type == "process_ticket":
            await execute_graph(
                graph=graph,
                ticket_text=payload["ticket_text"],
                tenant_id=tenant_id,
                thread_id=payload.get("thread_id"),
            )
        elif job_type == "gmail_poll":
            await poll_once(tenant_id=tenant_id, graph=graph)
        else:
            raise ValueError(f"Unknown job_type: {job_type}")

        await mark_job_done(job_id, tenant_id)
    except Exception as exc:
        logger.exception("Job failed | job_id=%s tenant_id=%s job_type=%s", job_id, tenant_id, job_type)
        await fail_or_dead_letter_job(job_id, tenant_id, f"{type(exc).__name__}: {exc}")


async def _active_gmail_tenants() -> list[UUID]:
    rows = await db_pool.fetch_all(
        """
        SELECT DISTINCT tenant_id
        FROM integrations
        WHERE provider = 'gmail' AND status = 'active' AND tenant_id IS NOT NULL
        """
    )
    return [r["tenant_id"] for r in rows]


async def run_worker(poll_interval: float = 2.0, gmail_interval: float = 30.0) -> None:
    await init_db_pool()
    graph = build_graph()
    last_gmail_poll = 0.0

    try:
        while True:
            job = await claim_next_job()
            if job:
                await process_one_job(graph, job)
                continue

            now = asyncio.get_running_loop().time()
            if now - last_gmail_poll >= gmail_interval:
                last_gmail_poll = now
                for tid in await _active_gmail_tenants():
                    try:
                        await poll_once(tenant_id=tid, graph=graph)
                    except Exception:
                        logger.exception("Scheduled Gmail poll failed | tenant_id=%s", tid)

            await asyncio.sleep(poll_interval)
    finally:
        await close_db_pool()


if __name__ == "__main__":
    asyncio.run(run_worker())
