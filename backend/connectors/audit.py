"""Save connector call outcomes without storing sensitive inputs."""

from psycopg.types.json import Jsonb

from tools import db_pool


async def begin_connector_audit(tenant_id, ticket_id, connector_id):
    """Record an attempt before any connector call can leave the process."""
    row = await db_pool.fetch_one(
        """INSERT INTO connector_call_audit
           (tenant_id, ticket_id, connector_id, status, latency_ms, hold_reason)
           VALUES (%s, %s, %s, 'pending', 0, 'connector_call_interrupted') RETURNING id""",
        (tenant_id, ticket_id, connector_id),
    )
    return row["id"]


async def write_connector_audit(event: dict) -> None:
    """Store the outcome of one attempted connector call."""
    if event.get("audit_id") is not None:
        await db_pool.execute(
            """UPDATE connector_call_audit SET status = %s, latency_ms = %s, response_bytes = %s,
               hold_reason = %s, error_code = %s WHERE tenant_id = %s AND connector_id = %s AND id = %s""",
            (event["status"], event["latency_ms"], event["response_bytes"], event["hold_reason"],
             event["error_code"], event["tenant_id"], event["connector_id"], event["audit_id"]),
        )
        return
    await db_pool.execute(
        """INSERT INTO connector_call_audit
           (tenant_id, ticket_id, connector_id, redacted_inputs, status,
            latency_ms, response_bytes, hold_reason, error_code)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (event["tenant_id"], event["ticket_id"], event["connector_id"],
         Jsonb({}), event["status"], event["latency_ms"], event["response_bytes"],
         event["hold_reason"], event["error_code"]),
    )
