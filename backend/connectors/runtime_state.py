"""Coordinate connector rate limits and circuit breakers across workers."""

from datetime import timedelta

from tools import db_pool


class DatabaseRuntimeState:
    """Reserve calls and settle circuit state with row locks."""

    async def reserve(self, tenant_id, connector_id, calls_per_minute, probe_seconds):
        """Reserve a call or report why it was blocked."""
        async with db_pool.get_db_connection() as conn:
            async with conn.transaction():
                async with conn.cursor() as cur:
                    await cur.execute("""INSERT INTO connector_runtime_state (tenant_id, connector_id)
                        VALUES (%s, %s) ON CONFLICT DO NOTHING""", (tenant_id, connector_id))
                    await cur.execute("""SELECT *, now() AS current_time FROM connector_runtime_state
                        WHERE tenant_id = %s AND connector_id = %s FOR UPDATE""", (tenant_id, connector_id))
                    row = await cur.fetchone()
                    now = row["current_time"]
                    if row["open_until"] and (row["open_until"] > now or (row["probe_until"] and row["probe_until"] > now)):
                        return "breaker_blocked", None
                    count = row["window_calls"] if row["window_started"] > now - timedelta(minutes=1) else 0
                    if count >= calls_per_minute:
                        return "rate_limited", None
                    probe_until = now + timedelta(seconds=probe_seconds) if row["open_until"] else None
                    generation = row["generation"] + (1 if probe_until else 0)
                    await cur.execute("""UPDATE connector_runtime_state SET window_started = %s,
                        window_calls = %s, probe_until = %s, generation = %s WHERE tenant_id = %s AND connector_id = %s""",
                        (row["window_started"] if count else now, count + 1, probe_until, generation, tenant_id, connector_id))
                    return "reserved", generation

    async def finish(self, tenant_id, connector_id, success, failure_threshold, recovery_seconds, generation):
        """Close a healthy circuit or count a failed call."""
        async with db_pool.get_db_connection() as conn:
            async with conn.transaction():
                async with conn.cursor() as cur:
                    await cur.execute("""SELECT failures, open_until, generation, now() AS current_time FROM connector_runtime_state
                        WHERE tenant_id = %s AND connector_id = %s FOR UPDATE""", (tenant_id, connector_id))
                    row = await cur.fetchone()
                    if not row or row["generation"] != generation:
                        return
                    if success:
                        failures, opened, next_generation = 0, None, generation
                    else:
                        failures = row["failures"] + 1
                        opened = row["current_time"] + timedelta(seconds=recovery_seconds) if failures >= failure_threshold else row["open_until"]
                        next_generation = generation + 1 if failures >= failure_threshold else generation
                    await cur.execute("""UPDATE connector_runtime_state SET failures = %s, open_until = %s,
                        probe_until = NULL, generation = %s WHERE tenant_id = %s AND connector_id = %s""",
                        (failures, opened, next_generation, tenant_id, connector_id))
