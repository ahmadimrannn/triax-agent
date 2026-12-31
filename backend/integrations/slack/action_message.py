"""Durable Slack approval notifications for procedure actions."""

from config.slack_config import get_dashboard_url
from integrations.slack.client import get_slack_client
from tools import db_pool


def build_action_message(action):
    action_id = str(action["id"])
    title = str(action["plain_text"])[:2900]
    status = str(action["status"]).replace("_", " ")
    blocks = [
        {"type": "header", "text": {"type": "plain_text", "text": "Action approval"}},
        {"type": "section", "text": {"type": "plain_text", "text": title}},
        {"type": "section", "text": {"type": "plain_text", "text": f"Status: {status}\nExpires: {action['expires_at']}"}},
    ]
    elements = []
    if action["status"] == "proposed":
        elements.extend([
            {"type": "button", "text": {"type": "plain_text", "text": "Approve"},
             "style": "primary", "action_id": "triax_action_approve", "value": action_id},
            {"type": "button", "text": {"type": "plain_text", "text": "Reject"},
             "style": "danger", "action_id": "triax_action_reject", "value": action_id},
        ])
    elements.append({"type": "button", "text": {"type": "plain_text", "text": "Open action"},
                     "url": f"{get_dashboard_url()}/actions/{action_id}", "action_id": "triax_action_open"})
    blocks.append({"type": "actions", "elements": elements})
    return blocks, f"Action approval: {title} ({status})"


async def refresh_action_message(tenant_id, action_id):
    # A committed posting marker prevents duplicate posts after timeouts or worker crashes.
    action = await db_pool.fetch_one("SELECT id, status FROM action_proposals WHERE tenant_id = %s AND id = %s", (tenant_id, action_id))
    if not action:
        return
    message = await db_pool.fetch_one("SELECT * FROM action_slack_messages WHERE tenant_id = %s AND action_id = %s", (tenant_id, action_id))
    if not message and action["status"] == "proposed":
        integration = await db_pool.fetch_one("""SELECT id, metadata->>'review_channel_id' AS channel_id FROM integrations
            WHERE tenant_id = %s AND provider = 'slack' AND status = 'active'
              AND COALESCE(metadata->>'review_channel_id', '') <> '' ORDER BY updated_at DESC LIMIT 1""", (tenant_id,))
        if not integration:
            return
        message = await db_pool.fetch_one("""INSERT INTO action_slack_messages (tenant_id, action_id, integration_id, channel_id, state)
            VALUES (%s,%s,%s,%s,'posting') ON CONFLICT DO NOTHING RETURNING *""",
            (tenant_id, action_id, integration["id"], integration["channel_id"]))
        if message:
            current = await db_pool.fetch_one("SELECT id, plain_text, status, expires_at FROM action_proposals WHERE tenant_id = %s AND id = %s", (tenant_id, action_id))
            blocks, fallback = build_action_message(current)
            try:
                ts = await get_slack_client().post_message(message["integration_id"], message["channel_id"], fallback, blocks=blocks)
                if not ts:
                    raise ValueError("Slack did not return a message timestamp")
            except Exception:
                await db_pool.execute("UPDATE action_slack_messages SET state = 'uncertain' WHERE tenant_id = %s AND action_id = %s", (tenant_id, action_id))
                raise
            await db_pool.execute("UPDATE action_slack_messages SET state = 'posted', message_ts = %s WHERE tenant_id = %s AND action_id = %s", (ts, tenant_id, action_id))
    # Serialize refreshes and reload after taking the lock, so older jobs cannot overwrite newer state.
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"action-slack:{tenant_id}:{action_id}",))
        await cur.execute("""SELECT a.id, a.plain_text, a.status, a.expires_at, m.integration_id, m.channel_id, m.message_ts
            FROM action_proposals a JOIN action_slack_messages m ON m.tenant_id = a.tenant_id AND m.action_id = a.id
            WHERE a.tenant_id = %s AND a.id = %s AND m.state = 'posted'""", (tenant_id, action_id))
        current = await cur.fetchone()
        if current:
            blocks, fallback = build_action_message(current)
            await get_slack_client().update_message(integration_id=current["integration_id"], channel=current["channel_id"],
                message_ts=current["message_ts"], text=fallback, blocks=blocks)
