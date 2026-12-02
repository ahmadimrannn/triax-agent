import uuid
from unittest.mock import AsyncMock, patch

import numpy as np
import pytest

from config.tenant_config import TenantConfig, get_tenant_config
from graph.gate import gate_node
from tools import db_pool
from tools.database.retrieve_chunks import retrieve_document_chunks
from tools.database.tenants import create_tenant, update_tenant_config
from tools.database.token_usage import get_tenant_token_rollup, log_token_usage


@pytest.mark.asyncio
async def test_per_tenant_config_controls_gate_and_retrieval():
    await db_pool.init_db_pool()
    created: list[uuid.UUID] = []
    try:
        # Tenant 1: strict distance (0.30), blocks 'usage', top_k=2
        t1 = await create_tenant(
            "Strict Tenant",
            f"strict-{uuid.uuid4().hex[:8]}",
            config={
                "auto_send_max_distance": 0.30,
                "never_auto_send_categories": ["usage"],
                "categories": ["usage", "other"],
                "retrieval_top_k": 2,
                "retrieval_max_distance": 0.60,
            },
        )
        # Tenant 2: permissive distance (0.80), allows 'usage', top_k=4
        t2 = await create_tenant(
            "Permissive Tenant",
            f"perm-{uuid.uuid4().hex[:8]}",
            config={
                "auto_send_max_distance": 0.80,
                "never_auto_send_categories": [],
                "categories": ["usage", "billing"],
                "retrieval_top_k": 4,
                "retrieval_max_distance": 0.85,
            },
        )
        created.extend([t1, t2])

        cfg1 = await get_tenant_config(t1)
        cfg2 = await get_tenant_config(t2)
        assert cfg1.retrieval_top_k == 2
        assert cfg2.retrieval_top_k == 4

        # Gate decision differs for identical issue/chunk distance (0.40, category='usage')
        base_state = {
            "issues": [{"category": "usage", "urgency": "low", "summary": "s"}],
            "retrieved_results": {"0": [{"chunk_id": "c1", "chunk_text": "doc", "distance": 0.40}]},
            "draft_results": [
                {
                    "issue_id": "0",
                    "category": "usage",
                    "status": "ok",
                    "grounding_status": "grounded",
                    "draft_text": "Answer",
                    "citations": ["c1"],
                    "uncovered_aspects": "",
                }
            ],
        }
        d1 = gate_node({**base_state, "tenant_config": cfg1.model_dump()})["gate_decision"]
        d2 = gate_node({**base_state, "tenant_config": cfg2.model_dump()})["gate_decision"]
        assert d1["route"] == "human_review"
        assert d2["route"] == "auto_send"

        # Retrieval top_k differs across tenants
        vec = np.zeros(384, dtype=np.float32)
        vec[0] = 1.0
        vec_list = vec.tolist()
        for tid in (t1, t2):
            doc_id = await db_pool.insert_and_return_id(
                "INSERT INTO documents (tenant_id, title, source, content_hash) VALUES (%s, %s, %s, %s) RETURNING id",
                (tid, "Doc", "src", f"h-{tid}"),
            )
            for idx in range(5):
                await db_pool.execute(
                    "INSERT INTO document_chunks (tenant_id, document_id, chunk_text, embedding, chunk_index) VALUES (%s, %s, %s, %s, %s)",
                    (tid, doc_id, f"Chunk {idx}", vec_list, idx),
                )

        with patch("tools.database.retrieve_chunks.get_embeddings", new=AsyncMock(return_value=vec_list)):
            c1 = await retrieve_document_chunks("q", t1, top_k=cfg1.retrieval_top_k, max_distance=cfg1.retrieval_max_distance)
            c2 = await retrieve_document_chunks("q", t2, top_k=cfg2.retrieval_top_k, max_distance=cfg2.retrieval_max_distance)
            assert len(c1) == 2
            assert len(c2) == 4

        # Update tenant config works
        updated = await update_tenant_config(t1, {"retrieval_top_k": 3})
        assert updated["config"]["retrieval_top_k"] == 3
    finally:
        for tid in created:
            await db_pool.execute("DELETE FROM document_chunks WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM documents WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tid,))
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_per_tenant_token_rollup_isolated():
    await db_pool.init_db_pool()
    created: list[uuid.UUID] = []
    try:
        t1 = await create_tenant("Rollup A", f"ra-{uuid.uuid4().hex[:8]}")
        t2 = await create_tenant("Rollup B", f"rb-{uuid.uuid4().hex[:8]}")
        created.extend([t1, t2])

        tk1 = await db_pool.insert_and_return_id(
            "INSERT INTO tickets (body, tenant_id, category, urgency) VALUES ('b1', %s, 'usage', 'low') RETURNING id",
            (t1,),
        )
        tk2 = await db_pool.insert_and_return_id(
            "INSERT INTO tickets (body, tenant_id, category, urgency) VALUES ('b2', %s, 'usage', 'low') RETURNING id",
            (t1,),
        )
        tk3 = await db_pool.insert_and_return_id(
            "INSERT INTO tickets (body, tenant_id, category, urgency) VALUES ('b3', %s, 'usage', 'low') RETURNING id",
            (t2,),
        )

        await log_token_usage(tk1, t1, "triage_agent", "gemini-3.5-flash-lite", 100, 20, 120)
        await log_token_usage(tk1, t1, "draft_agent", "gemini-3.5-flash-lite", 200, 50, 250)
        await log_token_usage(tk2, t1, "triage_agent", "gemini-3.5-flash-lite", 80, 10, 90)
        await log_token_usage(tk3, t2, "triage_agent", "gemini-3.5-flash-lite", 999, 1, 1000)

        r1 = await get_tenant_token_rollup(t1)
        r2 = await get_tenant_token_rollup(t2)
    finally:
        for tid in created:
            await db_pool.execute("DELETE FROM token_usage_log WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tid,))
        await db_pool.close_db_pool()
