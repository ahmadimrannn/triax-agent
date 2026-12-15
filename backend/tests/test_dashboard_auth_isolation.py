import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from tools import db_pool
from tools.database.admins import create_tenant_admin
from tools.database.tenants import create_tenant


@pytest.mark.asyncio
async def test_phase23_dashboard_auth_isolation(monkeypatch):
    monkeypatch.setenv("DASHBOARD_AUTH_SECRET", "test-dashboard-secret")
    await db_pool.init_db_pool()
    created_tenants: list[uuid.UUID] = []
    try:
        t_a = await create_tenant("Auth Tenant A", f"auth-a-{uuid.uuid4().hex[:8]}")
        t_b = await create_tenant("Auth Tenant B", f"auth-b-{uuid.uuid4().hex[:8]}")
        created_tenants.extend([t_a, t_b])

        email_a = f"admin-a-{uuid.uuid4().hex[:6]}@example.com"
        email_b = f"admin-b-{uuid.uuid4().hex[:6]}@example.com"
        await create_tenant_admin(t_a, email_a, "pass-a-123", "Admin A")
        await create_tenant_admin(t_b, email_b, "pass-b-123", "Admin B")

        # Seed a pending proposal + doc for Tenant B
        ticket_b = await db_pool.insert_and_return_id(
            "INSERT INTO tickets (body, tenant_id, category, urgency) VALUES ('B secret ticket', %s, 'billing', 'low') RETURNING id",
            (t_b,),
        )
        await db_pool.execute(
            "INSERT INTO proposals (tenant_id, ticket_id, issue_id, category, urgency, draft_text, citations, grounding_status) VALUES (%s, %s, '0', 'billing', 'low', 'B secret draft', '[]'::jsonb, 'grounded')",
            (t_b, ticket_b),
        )
        doc_b = await db_pool.insert_and_return_id(
            "INSERT INTO documents (tenant_id, title, source, content_hash) VALUES (%s, 'B Secret Doc', 'b.txt', %s) RETURNING id",
            (t_b, f"hash-b-{uuid.uuid4()}"),
        )

        from api.main import app

        with (
            patch("api.main.init_db_pool", new=AsyncMock()),
            patch("api.main.close_db_pool", new=AsyncMock()),
            patch("api.main.build_graph", return_value=MagicMock()),
        ):
            with TestClient(app) as client:
                # Unauthenticated access rejected
                assert client.get("/dashboard/review-queue").status_code == 401
                assert client.get("/dashboard/documents").status_code == 401
                assert client.get("/dashboard/config").status_code == 401
                assert client.get("/dashboard/usage").status_code == 401

                # Bad password rejected
                bad_login = client.post("/auth/login", json={"email": email_a, "password": "wrong"})
                assert bad_login.status_code == 401

                # Admin A logs in
                login_a = client.post("/auth/login", json={"email": email_a, "password": "pass-a-123"})
                assert login_a.status_code == 200
                token_a = login_a.json()["access_token"]
                headers_a = {"Authorization": f"Bearer {token_a}"}

                # Admin A sees zero items from Tenant B in review queue, tickets, or documents
                rq_a = client.get("/dashboard/review-queue", headers=headers_a).json()["items"]
                assert all(item["ticket_id"] != str(ticket_b) for item in rq_a)

                docs_a = client.get("/dashboard/documents", headers=headers_a).json()["documents"]
                assert all(d["id"] != str(doc_b) for d in docs_a)

                # Admin A cannot decide Tenant B's proposal or delete Tenant B's doc
                decide_cross = client.post(
                    f"/dashboard/review-queue/{ticket_b}/decide",
                    json={"action": "approve"},
                    headers=headers_a,
                )
                assert decide_cross.status_code == 404

                del_cross = client.delete(f"/dashboard/documents/{doc_b}", headers=headers_a)
                assert del_cross.status_code == 404
    finally:
        for tid in created_tenants:
            await db_pool.execute("DELETE FROM proposals WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM documents WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tid,))
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_neon_proxy_signature_enforced(monkeypatch):
    import hashlib
    import hmac
    import time

    from api.main import app

    monkeypatch.setenv("DASHBOARD_AUTH_SECRET", "unit-test-secret")
    ts = str(int(time.time()))
    bad_headers = {
        "x-neon-user-email": "user@example.com",
        "x-neon-ts": ts,
        "x-neon-nonce": "nonce-bad-1",
        "x-neon-sig": "deadbeef",
    }

    with (
        patch("api.main.init_db_pool", new=AsyncMock()),
        patch("api.main.close_db_pool", new=AsyncMock()),
        patch("api.main.build_graph", return_value=MagicMock()),
    ):
        with TestClient(app) as client:
            assert client.get("/auth/me", headers=bad_headers).status_code == 401

            stale_ts = str(int(time.time()) - 120)
            stale_nonce = "nonce-stale-1"
            stale_sig = hmac.new(
                b"unit-test-secret",
                f"user@example.com:{stale_ts}:{stale_nonce}".encode(),
                hashlib.sha256,
            ).hexdigest()
            assert (
                client.get(
                    "/auth/me",
                    headers={
                        "x-neon-user-email": "user@example.com",
                        "x-neon-ts": stale_ts,
                        "x-neon-nonce": stale_nonce,
                        "x-neon-sig": stale_sig,
                    },
                ).status_code
                == 401
            )
