from typing import Any
from uuid import UUID

from tools.db_pool import execute, fetch_all, fetch_one, get_db_connection, insert_and_return_id
from utils.resilience import with_resilience


@with_resilience()
async def list_tenant_documents(tenant_id: UUID) -> list[dict[str, Any]]:
    """List all documents for a tenant along with their active chunk counts."""
    return await fetch_all(
        """
        SELECT
            d.id,
            d.title,
            d.source,
            d.content_hash,
            d.created_at,
            COUNT(dc.id)::bigint AS chunk_count
        FROM documents d
        LEFT JOIN document_chunks dc
            ON dc.document_id = d.id AND dc.tenant_id = d.tenant_id
        WHERE d.tenant_id = %s
        GROUP BY d.id
        ORDER BY d.created_at DESC
        """,
        (tenant_id,),
    )


@with_resilience()
async def create_document_with_chunks(
    tenant_id: UUID,
    title: str,
    source: str,
    content_hash: str,
    chunks_with_embeddings: list[tuple[str, list[float], int]],
) -> UUID:
    """Insert a new document and its embedded chunks scoped to tenant_id."""
    doc_id = await insert_and_return_id(
        """
        INSERT INTO documents (tenant_id, title, source, content_hash)
        VALUES (%s, %s, %s, %s)
        RETURNING id
        """,
        (tenant_id, title, source, content_hash),
    )
    for chunk_text, embedding, idx in chunks_with_embeddings:
        await execute(
            """
            INSERT INTO document_chunks (tenant_id, document_id, chunk_text, embedding, chunk_index)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (tenant_id, doc_id, chunk_text, embedding, idx),
        )
    return doc_id


@with_resilience()
async def replace_document_chunks(
    tenant_id: UUID,
    document_id: UUID,
    title: str,
    source: str,
    content_hash: str,
    chunks_with_embeddings: list[tuple[str, list[float], int]],
) -> bool:
    """
    Atomically update a document and purge ALL old document_chunks for
    (document_id, tenant_id) before inserting the newly embedded chunks.
    """
    async with get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE documents
                    SET title = %s, source = %s, content_hash = %s
                    WHERE id = %s AND tenant_id = %s
                    RETURNING id
                    """,
                    (title, source, content_hash, document_id, tenant_id),
                )
                row = await cur.fetchone()
                if not row:
                    return False

                await cur.execute(
                    """
                    DELETE FROM document_chunks
                    WHERE document_id = %s AND tenant_id = %s
                    """,
                    (document_id, tenant_id),
                )

                for chunk_text, embedding, idx in chunks_with_embeddings:
                    await cur.execute(
                        """
                        INSERT INTO document_chunks (tenant_id, document_id, chunk_text, embedding, chunk_index)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (tenant_id, document_id, chunk_text, embedding, idx),
                    )
    return True


@with_resilience()
async def delete_tenant_document(tenant_id: UUID, document_id: UUID) -> dict[str, Any] | None:
    """Delete all chunks and the document row for (document_id, tenant_id)."""
    existing = await fetch_one(
        """
        SELECT id, source
        FROM documents
        WHERE id = %s AND tenant_id = %s
        """,
        (document_id, tenant_id),
    )
    if not existing:
        return None

    async with get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    DELETE FROM document_chunks
                    WHERE document_id = %s AND tenant_id = %s
                    """,
                    (document_id, tenant_id),
                )
                await cur.execute(
                    """
                    DELETE FROM documents
                    WHERE id = %s AND tenant_id = %s
                    """,
                    (document_id, tenant_id),
                )
    return existing
