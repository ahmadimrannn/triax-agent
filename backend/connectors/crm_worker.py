"""Queue worker for one HubSpot note with at-most-once ambiguous delivery."""
from uuid import UUID
import aiohttp
from connectors.crm_rules import build_note
from connectors.crm_writebacks import claim_writeback, finish_writeback, mark_retryable
from connectors.hubspot_clients import HubSpotNoteClient
from connectors.provider_tokens import access_token
from tools import db_pool


class UncertainCRMWrite(Exception):
    pass


async def process_crm_note(tenant_id, payload):
    ticket_id = UUID(payload["ticket_id"])
    row = await db_pool.fetch_one("""SELECT t.crm_context, t.source, t.category, t.created_at, ten.name AS tenant_name
        FROM tickets t JOIN tenants ten ON ten.id = t.tenant_id
        WHERE t.tenant_id = %s AND t.id = %s""", (tenant_id, ticket_id))
    if not row:
        return
    context = {"contact_id": payload.get("contact_id"), "connector_id": payload.get("connector_id")}
    if not context.get("contact_id") or not context.get("connector_id"):
        return
    connector_id = UUID(context["connector_id"])
    config = await db_pool.fetch_one("SELECT health_generation FROM connector_configs WHERE tenant_id = %s AND id = %s AND kind = 'hubspot' AND enabled", (tenant_id, connector_id))
    if not config or payload.get("connector_generation") != config["health_generation"]:
        raise RuntimeError("CRM connector changed; contact must be reverified")
    token = await access_token(tenant_id, connector_id, "hubspot")
    current = await db_pool.fetch_one("SELECT health_generation FROM connector_configs WHERE tenant_id = %s AND id = %s AND kind = 'hubspot' AND enabled", (tenant_id, connector_id))
    if not current or current["health_generation"] != payload.get("connector_generation"):
        raise RuntimeError("CRM connector changed; contact must be reverified")
    from os import environ
    ticket_base = environ.get("DASHBOARD_URL", "").rstrip("/")
    import re
    category = re.sub(r"[^A-Za-z0-9 _-]", "", str(row.get("category") or "support"))[:80] or "support"
    note = build_note(tenant=row["tenant_name"], ticket_id=str(ticket_id), when=row["created_at"].isoformat(),
        channel=row.get("source") or "api", intent=category,
        summary=f"A {category} support request was handled.", outcome=payload.get("outcome", "human-approved"),
        ticket_link=f"{ticket_base}/dashboard/tickets/{ticket_id}")
    claim_token = await claim_writeback(tenant_id, ticket_id, connector_id)
    if not claim_token:
        return
    try:
        result = await HubSpotNoteClient(token).create_note(context["contact_id"], note, row["created_at"].isoformat())
    except aiohttp.ClientResponseError as exc:
        if exc.status in {401, 403, 429}:
            await mark_retryable(tenant_id, ticket_id, connector_id, claim_token)
            if exc.status in {401, 403}:
                await db_pool.execute("UPDATE connector_configs SET health = 'unhealthy', health_checked_at = now() WHERE tenant_id = %s AND id = %s AND health_generation = %s", (tenant_id, connector_id, config["health_generation"]))
            raise RuntimeError("CRM provider rejected note") from None
        await finish_writeback(tenant_id, ticket_id, connector_id, claim_token)
        raise UncertainCRMWrite("CRM note outcome uncertain; operator reconciliation required") from None
    except Exception:
        await finish_writeback(tenant_id, ticket_id, connector_id, claim_token)
        raise UncertainCRMWrite("CRM note outcome uncertain; operator reconciliation required") from None
    note_id = result.get("id")
    await finish_writeback(tenant_id, ticket_id, connector_id, claim_token, note_id=str(note_id) if note_id else None)
    if not note_id:
        raise UncertainCRMWrite("CRM note outcome uncertain; operator reconciliation required")
