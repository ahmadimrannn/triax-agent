"""Blocked actions require a fresh proposal rather than a resumed claim."""
from uuid import uuid4
import pytest
from actions.transitions import ALLOWED, transition
from actions.approval import approve_action, claim_action, ActionApprovalError
from api.action_routes import set_kill_switch, KillSwitchRequest
from utils.auth import AuthenticatedAdmin
from test_action_audit import action_db
from test_action_hash_approval import configure_approval

def test_kill_switch_block_is_terminal():
    assert "blocked_by_kill_switch" in ALLOWED["approved"]
    assert not ALLOWED["blocked_by_kill_switch"]

@pytest.mark.asyncio
async def test_blocked_action_cannot_be_reactivated():
    with pytest.raises(ValueError, match="Illegal action transition"):
        await transition(uuid4(), uuid4(), "blocked_by_kill_switch", "executing", "worker")

@pytest.mark.asyncio
async def test_stop_blocks_approved_action_and_restart_does_not_reactivate(action_db, monkeypatch):
    admin, tenant, _, _, action, _, _ = action_db
    reviewer = await configure_approval(admin, tenant, monkeypatch)
    administrator = uuid4()
    await admin.execute("INSERT INTO tenant_admins (id,tenant_id,role) VALUES (%s,%s,'admin')", (administrator,tenant))
    actor = AuthenticatedAdmin(admin_id=administrator, tenant_id=tenant, email="admin@example.test", name="Admin", role="admin")
    await approve_action(tenant,action,reviewer)
    await set_kill_switch(KillSwitchRequest(enabled=True), actor)
    async with admin.cursor() as cur:
        await cur.execute("SELECT status FROM action_proposals WHERE tenant_id = %s AND id = %s", (tenant,action))
        assert (await cur.fetchone())["status"] == "blocked_by_kill_switch"
    await set_kill_switch(KillSwitchRequest(enabled=False), actor)
    with pytest.raises(ActionApprovalError):
        await claim_action(tenant,action,"worker")
    async with admin.cursor() as cur:
        await cur.execute("SELECT status FROM action_proposals WHERE tenant_id = %s AND id = %s", (tenant,action))
        assert (await cur.fetchone())["status"] == "blocked_by_kill_switch"
