"""Run narrowly scoped provider requests through the shared connector runner."""
import json
import aiohttp
import asyncio
from tools import db_pool
from pydantic import BaseModel
from connectors.base import Connector
from connectors.registry import CONNECTORS, get_connector, register_connector


class _Payload(BaseModel):
    payload: str


class ProviderRead(Connector):
    name = "provider_read"
    auth_type = "oauth"
    scope = "read"
    output_schema = _Payload
    required_identity_fields = ("email",)
    timeout_seconds = 3.5
    max_attempts = 1

    def __init__(self, request, sensitive, tenant_id, connector_id, generation):
        self._request = request
        self._sensitive = sensitive
        self._tenant_id = tenant_id
        self._connector_id = connector_id
        self._generation = generation

    def sensitive_values(self):
        return tuple(value.encode() for value in self._sensitive if value)

    async def execute(self, identity):
        try:
            response = await self._request()
        except aiohttp.ClientResponseError as exc:
            health = "unhealthy" if exc.status in {401, 403} else "degraded"
            await db_pool.execute("UPDATE connector_configs SET health = %s, health_checked_at = now() WHERE tenant_id = %s AND id = %s AND health_generation = %s", (health, self._tenant_id, self._connector_id, self._generation))
            if health == "degraded":
                from connectors.provider_health import queue_health_probe
                await queue_health_probe(self._tenant_id, self._connector_id)
            raise
        except asyncio.CancelledError:
            await db_pool.execute("UPDATE connector_configs SET health = 'degraded', health_checked_at = now() WHERE tenant_id = %s AND id = %s AND health_generation = %s AND health <> 'unhealthy'", (self._tenant_id, self._connector_id, self._generation))
            from connectors.provider_health import queue_health_probe
            await queue_health_probe(self._tenant_id, self._connector_id)
            raise
        except Exception:
            await db_pool.execute("UPDATE connector_configs SET health = 'degraded', health_checked_at = now() WHERE tenant_id = %s AND id = %s AND health_generation = %s AND health <> 'unhealthy'", (self._tenant_id, self._connector_id, self._generation))
            from connectors.provider_health import queue_health_probe
            await queue_health_probe(self._tenant_id, self._connector_id)
            raise
        from connectors.provider_health import mark_healthy
        await mark_healthy(self._tenant_id, self._connector_id, allow_unhealthy=False, expected_generation=self._generation)
        return {"payload": json.dumps(response, ensure_ascii=False)}


if ProviderRead.name not in CONNECTORS:
    register_connector(ProviderRead)


async def audited_read(runner, state, connector_id, email, request, sensitive, *, expected_generation=None):
    row = await db_pool.fetch_one("SELECT health_generation FROM connector_configs WHERE tenant_id = %s AND id = %s AND enabled", (state["tenant_id"], connector_id))
    if not row or (expected_generation is not None and row["health_generation"] != expected_generation):
        raise RuntimeError("Connector changed during request")
    connector = get_connector("provider_read")(request, sensitive, state["tenant_id"], connector_id, row["health_generation"])
    result = await runner.run(connector, state, connector_id, {"email": email}, {"payload"})
    if result.status != "success":
        raise RuntimeError("Provider request unavailable")
    return json.loads(result.data["payload"])
