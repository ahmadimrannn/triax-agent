"""Transactional publishing of validated and simulated procedure versions."""

from psycopg.types.json import Jsonb

from procedures.publish_gate import evaluate_publish_gate
from tools import db_pool


class PublishError(ValueError):
    """The target version is not eligible for a publish attempt."""


async def publish_version(tenant_id, procedure_id, version_number, actor_id, *,
                          read_operations: dict[str, set[str]], action_types: set[str]) -> dict:
    """Evaluate a locked draft, record all outcomes and publish only on success.

    Simulation writers must also lock the version row before changing fixtures.
    Serializable isolation rejects concurrent phantom inserts or changes.
    """
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
                await cur.execute(
                    """SELECT v.id, v.status, v.definition_json, v.trigger_intent,
                              p.name, p.trigger_keywords, p.allowed_categories
                       FROM procedure_versions v JOIN procedures p
                         ON p.tenant_id = v.tenant_id AND p.id = v.procedure_id
                       WHERE v.tenant_id = %s AND v.procedure_id = %s AND v.version_number = %s
                       FOR UPDATE OF v, p""", (tenant_id, procedure_id, version_number))
                version = await cur.fetchone()
                if not version:
                    raise PublishError("Procedure version not found")
                if version["status"] != "draft":
                    raise PublishError("Only draft versions can be published")
                definition = version["definition_json"]
                if (definition.get("name") != version["name"]
                        or definition.get("trigger_intent") != version["trigger_intent"]
                        or definition.get("trigger_keywords") != version["trigger_keywords"]
                        or definition.get("allowed_categories") != version["allowed_categories"]):
                    raise PublishError("Procedure metadata does not match the draft definition")
                await cur.execute(
                    """SELECT id, customer_fixture_json, tool_results_fixture_json, expected_json
                       FROM procedure_simulations WHERE tenant_id = %s AND procedure_version_id = %s
                       ORDER BY id FOR SHARE""", (tenant_id, version["id"]))
                simulations = await cur.fetchall()
                report = await evaluate_publish_gate(definition, simulations,
                                                     read_operations=read_operations,
                                                     action_types=action_types)
                for item in report["simulations"]:
                    await cur.execute(
                        """INSERT INTO procedure_simulation_runs
                           (tenant_id, version_id, simulation_id, passed, diff_json)
                           VALUES (%s, %s, %s, %s, %s)""",
                        (tenant_id, version["id"], item["id"], item["passed"], Jsonb(item["diff"])))
                if report["allowed"]:
                    await cur.execute(
                        """UPDATE procedure_versions SET status = 'archived'
                           WHERE tenant_id = %s AND trigger_intent = %s AND status = 'published'""",
                        (tenant_id, version["trigger_intent"]))
                    await cur.execute(
                        """UPDATE procedure_versions SET status = 'published', published_by = %s,
                                  published_at = now()
                           WHERE tenant_id = %s AND id = %s AND status = 'draft' RETURNING id""",
                        (str(actor_id), tenant_id, version["id"]))
                    if not await cur.fetchone():
                        raise PublishError("Draft changed during publishing")
                return report
