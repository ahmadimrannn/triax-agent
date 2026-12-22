import hashlib
from pathlib import Path

from evals.eval_core.env import confirm_eval_database
from evals.eval_core.kb import count_kb_chunks, list_kb_docs

# Fixed eval tenant slug.
EVAL_TENANT_SLUG = "eval-brightpath"


# Refuse non-eval slugs.
def assert_eval_slug(slug: str) -> None:
    # Require eval prefix.
    if not str(slug or "").startswith("eval-"):
        # Raise clear error.
        raise RuntimeError(f"Eval tenant slug must start with 'eval-': {slug!r}")


# Dry run seed count.
def seed_dry_run() -> dict:
    # Count docs and chunks without embeddings.
    doc_count, chunk_count = count_kb_chunks()
    # Return counts.
    return {"documents": doc_count, "estimated_chunks": chunk_count}


# Seed eval tenant and KB docs.
async def seed_eval_tenant(*, yes: bool = False) -> dict:
    # Confirm database target before opening connections.
    if not confirm_eval_database(yes=yes):
        # Stop when user declines.
        return {"aborted": True}
    # Check slug rule.
    assert_eval_slug(EVAL_TENANT_SLUG)
    # Import DB and ingestion helpers after env is loaded.
    from tools import db_pool
    from tools.database.documents import create_document_with_chunks
    from tools.database.tenants import create_tenant, get_tenant_by_slug
    from utils.chunk_text import chunk_text
    from utils.get_embeddings import get_embeddings

    # Open database pool.
    await db_pool.init_db_pool()
    # Track results.
    created_docs = 0
    skipped_docs = 0
    chunks_added = 0
    try:
        # Find or create tenant.
        tenant = await get_tenant_by_slug(EVAL_TENANT_SLUG)
        # Create when missing.
        if not tenant:
            # Build eval tenant config.
            tenant_id = await create_tenant(
                "Brightpath Cloud Eval",
                EVAL_TENANT_SLUG,
                config={
                    "scope_description": "Brightpath Cloud SaaS support for APIs, webhooks, billing, security, and onboarding.",
                    "smalltalk_auto_send": False,
                    "extra_business_words": [],
                },
            )
        else:
            # Reuse existing tenant id.
            tenant_id = tenant["id"]
        # Loop KB docs.
        for doc_id, path in list_kb_docs():
            # Read raw bytes.
            file_bytes = Path(path).read_bytes()
            # Compute content hash.
            content_hash = hashlib.sha256(file_bytes).hexdigest()
            # Check existing document by content hash.
            existing = await db_pool.fetch_one(
                "SELECT id FROM documents WHERE tenant_id = %s AND content_hash = %s",
                (tenant_id, content_hash),
            )
            # Skip duplicates.
            if existing:
                # Count skip.
                skipped_docs += 1
                # Next doc.
                continue
            # Extract text. Plain KB files do not need the docx parser.
            if path.suffix.lower() == ".txt":
                # Decode text directly.
                text = file_bytes.decode("utf-8")
            else:
                # Import parser only for non-text files.
                from utils.extract_text import extract_text
                # Extract text.
                text = extract_text(file_bytes, path.name)
            # Chunk text.
            chunks = chunk_text(text)
            # Build embedded chunks.
            embedded = []
            # Loop chunks.
            for idx, chunk in enumerate(chunks):
                # Embed chunk text.
                vector = await get_embeddings(chunk["text"])
                # Add tuple.
                embedded.append((chunk["text"], vector, idx))
            # Store document and chunks.
            await create_document_with_chunks(
                tenant_id=tenant_id,
                title=doc_id,
                source=f"eval/kb/{path.name}",
                content_hash=content_hash,
                chunks_with_embeddings=embedded,
            )
            # Count created doc.
            created_docs += 1
            # Add chunks.
            chunks_added += len(embedded)
        # Return summary.
        return {
            "tenant_id": str(tenant_id),
            "slug": EVAL_TENANT_SLUG,
            "created_documents": created_docs,
            "skipped_documents": skipped_docs,
            "chunks_added": chunks_added,
        }
    finally:
        # Close pool.
        await db_pool.close_db_pool()
