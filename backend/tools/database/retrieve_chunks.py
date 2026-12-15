import asyncio
import sys

if sys.platform == "win32":
    asyncio.set_event_loop_policy(
        asyncio.WindowsSelectorEventLoopPolicy()
    )

from uuid import UUID
import logging

from tools.db_pool import fetch_all, init_db_pool, close_db_pool
from utils.resilience import with_resilience
from utils.get_embeddings import get_embeddings
from config.settings import TOP_K, MAX_DISTANCE

logger = logging.getLogger(__name__)


@with_resilience()
async def retrieve_document_chunks(
    query: str,
    tenant_id: UUID,
    top_k: int = TOP_K,
    max_distance: float = MAX_DISTANCE,
):
    """
    Hybrid retrieval from document_chunks scoped by tenant_id:
    combines pgvector cosine distance with a bounded full-text ts_rank_cd boost
    while keeping raw cosine distance <= max_distance as the hard cutoff.
    """
    try:
        embedded_query = await get_embeddings(query)

        chunks = await fetch_all(
            """
            SELECT
                id AS chunk_id,
                chunk_text,
                embedding <=> %s::vector AS distance,
                ts_rank_cd(
                    to_tsvector('english', coalesce(chunk_text, '')),
                    plainto_tsquery('english', %s)
                ) AS keyword_score
            FROM document_chunks
            WHERE embedding IS NOT NULL AND tenant_id = %s
            ORDER BY
                (embedding <=> %s::vector) - LEAST(
                    0.08,
                    ts_rank_cd(
                        to_tsvector('english', coalesce(chunk_text, '')),
                        plainto_tsquery('english', %s)
                    ) * 0.04
                ) ASC
            LIMIT %s
            """,
            (embedded_query, query, tenant_id, embedded_query, query, top_k),
        )

        return [chunk for chunk in chunks if chunk["distance"] <= max_distance]
    except Exception:
        logger.exception("Failed to retrieve document chunks from the database.")
        raise
