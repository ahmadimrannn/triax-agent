"""Save connector call outcomes without storing sensitive inputs."""

from psycopg.types.json import Jsonb

from tools import db_pool


async def write_connector_audit(event: dict) -> None:
    """Store the outcome of one attempted connector call."""
    await db_pool.execute(
        """INSERT INTO connector_call_audit
           (tenant_id, ticket_id, connector_id, redacted_inputs, status,
            latency_ms, response_bytes, hold_reason, error_code)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (event["tenant_id"], event["ticket_id"], event["connector_id"],
         Jsonb({}), event["status"], event["latency_ms"], event["response_bytes"],
         event["hold_reason"], event["error_code"]),
    )
