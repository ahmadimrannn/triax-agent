import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

from evals import regression
from graph.schemas.schemas import DraftedAgentResolution, TicketIssue, TriageAgentSchema
from tools import db_pool
from tools.database.admins import create_tenant_admin
from tools.database.tenants import create_tenant


def _vec(val: float = 1.0) -> list[float]:
    v = np.zeros(384, dtype=np.float32)
    v[0] = val
    v = v / np.linalg.norm(v)
    return v.tolist()


@pytest.mark.asyncio
async def test_v2_kb_reembed_purges_old_chunks_config_regression_and_usage():
    await db_pool.init_db_pool()
    created_tenants: list[uuid.UUID] = []
    try:
        t_id = await create_tenant("V2 Tenant", f"v2-{uuid.uuid4().hex[:8]}")
        created_tenants.append(t_id)
        email = f"v2-admin-{uuid.uuid4().hex[:6]}@example.com"
        await create_tenant_admin(t_id, email, "v2-pass-123", "V2 Admin")

        from api.main import app

        regression._LLM_EVAL_CACHE.clear()

        async def fake_eval_llm(runnable, prompt, **kwargs):
            if runnable is regression._triage_llm:
                low = prompt.lower()
                if "refund" in low or "billed" in low:
                    cat = "billing"
                elif "leaked" in low or "api key" in low:
                    cat = "security"
                elif "dongle" in low:
                    cat = "other"
                else:
                    cat = "usage"
                return TriageAgentSchema(issues=[TicketIssue(category=cat, urgency="medium", summary="Eval issue")])

            import re
            m = re.search(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", prompt)
            cites = [m.group(0)] if m else []
            return DraftedAgentResolution(
                grounding_status="grounded" if cites else "insufficient_evidence",
                draft_text="Rate limits apply per minute." if cites else "",
                citations=cites,
                uncovered_aspects=[],
            )

        with (
            patch("api.main.init_db_pool", new=AsyncMock()),
            patch("api.main.close_db_pool", new=AsyncMock()),
            patch("api.main.build_graph", return_value=MagicMock()),
            patch("api.dashboard_routes.get_embeddings", new=AsyncMock(return_value=_vec(1.0))),
            patch("tools.database.retrieve_chunks.get_embeddings", new=AsyncMock(return_value=_vec(1.0))),
            patch("evals.regression.rate_limited_ainvoke", side_effect=fake_eval_llm),
        ):
            with TestClient(app) as client:
                token = client.post("/auth/login", json={"email": email, "password": "v2-pass-123"}).json()["access_token"]
                headers = {"Authorization": f"Bearer {token}"}

                # 1. Phase 25: Upload doc
                up = client.post(
                    "/dashboard/documents",
                    headers=headers,
                    data={"title": "Policy v1"},
                    files={"file": ("policy.txt", b"Old policy says monthly rate limits are 100 requests per minute.", "text/plain")},
                )
                assert up.status_code == 200
                doc_id = up.json()["document_id"]

                # Update doc -> old chunks must be purged, only new chunks remain
                upd = client.put(
                    f"/dashboard/documents/{doc_id}",
                    headers=headers,
                    data={"title": "Policy v2"},
                    files={"file": ("policy.txt", b"Updated policy says monthly rate limits are 500 requests per minute.", "text/plain")},
                )
                assert upd.status_code == 200
                rows = await db_pool.fetch_all("SELECT chunk_text FROM document_chunks WHERE document_id = %s AND tenant_id = %s", (doc_id, t_id))
                assert len(rows) == 1
                assert "500 requests" in rows[0]["chunk_text"]
                assert "100 requests" not in rows[0]["chunk_text"]

                # 2. Phase 26 & 28: Config update removing 'billing' & 'security' from never_auto_send_categories
                # causes unsafe auto-sends -> blocked with 422 by regression eval!
                bad_cfg = {
                    "auto_send_max_distance": 0.90,
                    "never_auto_send_categories": [],
                    "categories": ["billing", "security", "usage"],
                    "retrieval_top_k": 5,
                    "retrieval_max_distance": 0.90,
                }
                blocked = client.put("/dashboard/config", headers=headers, json=bad_cfg)
                assert blocked.status_code == 422
                assert blocked.json()["detail"]["eval_run"]["passed"] is False

                # Safe config update passes regression eval and persists
                good_cfg = {
                    "auto_send_max_distance": 0.50,
                    "never_auto_send_categories": ["billing", "security"],
                    "categories": ["billing", "security", "usage", "other"],
                    "retrieval_top_k": 4,
                    "retrieval_max_distance": 0.60,
                }
                ok_cfg = client.put("/dashboard/config", headers=headers, json=good_cfg)
                assert ok_cfg.status_code == 200
                assert ok_cfg.json()["eval_run"]["passed"] is True
                assert client.get("/dashboard/config", headers=headers).json()["retrieval_top_k"] == 4

                # 3. Phase 27: Usage endpoint returns billing-ready structure
                usage = client.get("/dashboard/usage", headers=headers)
                assert usage.status_code == 200
                u_json = usage.json()
                assert "ticket_volume" in u_json
                assert "estimated_cost_usd" in u_json
                assert "auto_send_rate_pct" in u_json

                # 4. Phase 25: Delete doc removes doc and chunks
                deleted = client.delete(f"/dashboard/documents/{doc_id}", headers=headers)
                assert deleted.status_code == 200
                rem = await db_pool.fetch_all("SELECT id FROM document_chunks WHERE document_id = %s AND tenant_id = %s", (doc_id, t_id))
                assert rem == []
    finally:
        for tid in created_tenants:
            await db_pool.execute("DELETE FROM eval_runs WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM document_chunks WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM documents WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tid,))
        await db_pool.close_db_pool()
