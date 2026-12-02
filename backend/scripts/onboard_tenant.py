import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from uuid import UUID

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from dotenv import load_dotenv

from tools import db_pool
from tools.database.retrieve_chunks import retrieve_document_chunks
from tools.database.tenants import create_tenant, get_tenant_by_slug
from utils.chunk_text import chunk_text
from utils.extract_text import extract_text
from utils.get_embeddings import get_embeddings

load_dotenv()


async def ingest_file_for_tenant(tenant_id: UUID, file_path: Path, title: str | None = None) -> dict:
    """Ingest a local .txt/.pdf/.docx file into documents and document_chunks for tenant_id."""
    file_bytes = file_path.read_bytes()
    content_hash = hashlib.sha256(file_bytes).hexdigest()

    existing = await db_pool.fetch_one(
        "SELECT id FROM documents WHERE tenant_id = %s AND content_hash = %s",
        (tenant_id, content_hash),
    )
    if existing:
        return {"document_id": existing["id"], "chunks_created": 0, "skipped_duplicate": True}

    doc_title = title or file_path.stem
    source = f"onboarding/{tenant_id}/{file_path.name}"
    document_id = await db_pool.insert_and_return_id(
        """
        INSERT INTO documents (tenant_id, title, source, content_hash)
        VALUES (%s, %s, %s, %s)
        RETURNING id
        """,
        (tenant_id, doc_title, source, content_hash),
    )

    text = extract_text(file_bytes, file_path.name)
    chunks = chunk_text(text)

    for idx, chunk in enumerate(chunks):
        emb = await get_embeddings(chunk["text"])
        await db_pool.execute(
            """
            INSERT INTO document_chunks (tenant_id, document_id, chunk_text, embedding, chunk_index)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (tenant_id, document_id, chunk["text"], emb, idx),
        )

    return {"document_id": document_id, "chunks_created": len(chunks), "skipped_duplicate": False}


async def onboard_tenant(
    name: str,
    slug: str,
    doc_paths: list[Path],
    config: dict | None = None,
    verify_query: str | None = None,
) -> dict:
    """Create/load a tenant, ingest its docs scoped to tenant_id, and optionally verify retrieval."""
    tenant = await get_tenant_by_slug(slug)
    if tenant:
        tenant_id = tenant["id"]
    else:
        tenant_id = await create_tenant(name=name, slug=slug, config=config or {})

    ingested = [await ingest_file_for_tenant(tenant_id, p) for p in doc_paths]

    retrieved_count = None
    if verify_query:
        chunks = await retrieve_document_chunks(verify_query, tenant_id)
        retrieved_count = len(chunks)

    return {
        "tenant_id": str(tenant_id),
        "slug": slug,
        "ingested": ingested,
        "verify_retrieved_count": retrieved_count,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description="Onboard a tenant and ingest its documentation.")
    parser.add_argument("--name", required=True)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--doc", action="append", required=True, help="Path to doc (.txt/.pdf/.docx)")
    parser.add_argument("--config", default="{}")
    parser.add_argument("--verify-query", default=None)
    args = parser.parse_args()

    await db_pool.init_db_pool()
    try:
        res = await onboard_tenant(
            name=args.name,
            slug=args.slug,
            doc_paths=[Path(d) for d in args.doc],
            config=json.loads(args.config),
            verify_query=args.verify_query,
        )
        print(json.dumps(res, indent=2, default=str))
    finally:
        await db_pool.close_db_pool()


if __name__ == "__main__":
    asyncio.run(main())
