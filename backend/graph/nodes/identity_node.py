"""Resolve and store identity for an admitted delivery."""

from hashlib import sha256

from identity.resolver import ChannelFacts, Identity, resolve_identity
from tools import db_pool


async def identity_node(state):
    """Save the identity attached to the current delivery."""
    source = state.get("source") or ""
    signals = state.get("safety_context") or {}
    facts = signals.get("identity_facts") or {}
    allowed = {
        "gmail": {"gmail_dmarc_pass", "gmail_spf_dkim_pass"},
        "slack": {"slack_signed"},
        "webhook": {"webhook_signed"},
    }
    proof = facts.get("proof_source") if facts.get("proof_source") in allowed.get(source, set()) else None
    if source == "gmail" and not signals.get("account"):
        proof = None
    delivery = str(state.get("provider_message_id") or state.get("external_id") or "")
    scope = str(state.get("source_integration_id") or signals.get("account") or "")
    delivery_key = sha256(f"{source}:{scope}:{delivery}".encode()).hexdigest() if delivery else ""
    channel = ChannelFacts(
        identifier_type=str(facts.get("identifier_type") or ""),
        value=str(facts.get("value") or ""),
        proof_source=proof,
        system=str(facts.get("system") or ""),
        email=str(facts.get("email") or ""),
        delivery_key=delivery_key,
    )
    identity = await resolve_identity(state["tenant_id"], channel) if channel.value else Identity(None, "unverified", None, "No trusted channel identifier")
    customer_id = identity.customer_id
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                seen = set()
                while customer_id:
                    if customer_id in seen:
                        raise RuntimeError("Customer merge cycle")
                    seen.add(customer_id)
                    await cur.execute("SELECT merged_into_id FROM customers WHERE tenant_id = %s AND id = %s FOR UPDATE", (state["tenant_id"], customer_id))
                    customer = await cur.fetchone()
                    if not customer:
                        raise RuntimeError("Customer no longer exists")
                    if not customer["merged_into_id"]:
                        break
                    customer_id = customer["merged_into_id"]
                if state.get("turn_id"):
                    await cur.execute(
                        """UPDATE tickets t SET customer_id = %s, identity_level = %s, identity_source = %s, identity_reason = %s
                           FROM conversation_turns v WHERE t.tenant_id = %s AND t.id = %s AND t.active_turn_id = v.id
                             AND v.id = %s AND v.ticket_id = t.id AND v.revision = %s RETURNING t.id""",
                        (customer_id, identity.level, identity.source, identity.reason, state["tenant_id"], state["ticket_id"], state["turn_id"], state["turn_revision"]),
                    )
                else:
                    await cur.execute(
                        """UPDATE tickets SET customer_id = %s, identity_level = %s, identity_source = %s, identity_reason = %s
                           WHERE tenant_id = %s AND id = %s AND active_turn_id IS NULL RETURNING id""",
                        (customer_id, identity.level, identity.source, identity.reason, state["tenant_id"], state["ticket_id"]),
                    )
                row = await cur.fetchone()
    if not row:
        if not state.get("intake_proceed"):
            return {"customer_id": None, "identity_level": "unverified", "identity_source": None, "identity_reason": "Delivery requires review"}
        raise RuntimeError("Identity delivery is no longer current")
    return {"customer_id": customer_id, "identity_level": identity.level, "identity_source": identity.source, "identity_reason": identity.reason}
