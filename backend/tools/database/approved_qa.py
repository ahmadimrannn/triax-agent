from typing import Any
from uuid import UUID

from tools import db_pool
from utils.get_embeddings import get_embeddings
from utils.resilience import with_resilience


@with_resilience()
async def save_approved_qa(
    tenant_id: UUID,
    question_summary: str,
    approved_answer: str,
    source_proposal_id: UUID | None = None,
) -> UUID | None:
    """Persist a human-approved Q&A pair with its embedding, scoped by tenant_id."""
    emb = await get_embeddings(question_summary)
    return await db_pool.insert_and_return_id(
        """
        INSERT INTO approved_qa (tenant_id, question_summary, approved_answer, embedding, source_proposal_id)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (tenant_id, question_summary, approved_answer, emb, source_proposal_id),
    )


@with_resilience()
async def retrieve_approved_qa(
    query: str,
    tenant_id: UUID,
    top_k: int = 2,
    max_distance: float = 0.40,
) -> list[dict[str, Any]]:
    """Retrieve matching human-approved past answers scoped strictly by tenant_id."""
    emb = await get_embeddings(query)
    rows = await db_pool.fetch_all(
        """
        SELECT id, question_summary, approved_answer, embedding <=> %s::vector AS distance
        FROM approved_qa
        WHERE tenant_id = %s
        ORDER BY distance ASC
        LIMIT %s
        """,
        (emb, tenant_id, top_k),
    )
    return [r for r in rows if r["distance"] <= max_distance]
