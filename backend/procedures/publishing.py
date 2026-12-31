"""Transactional publishing of validated and simulated procedure versions."""

from psycopg.types.json import Jsonb

from procedures.publish_gate import evaluate_publish_gate
from tools import db_pool


class PublishError(ValueError):
    """The target version is not eligible for a publish attempt."""


async def stop_version(tenant_id, procedure_id, version_number) -> dict:
    """Stop new runs and atomically hand off every active pinned run."""
    from procedures.storage import _create_handoff

    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """SELECT id, status FROM procedure_versions WHERE tenant_id = %s
                       AND procedure_id = %s AND version_number = %s FOR UPDATE""",
                    (tenant_id, procedure_id, version_number),
                )
                version = await cur.fetchone()
                if not version:
                    raise PublishError("Procedure version not found")
                if version["status"] not in {"published", "archived", "stopped"}:
                    raise PublishError("Only a published or archived version can be stopped")
                await cur.execute("UPDATE procedure_versions SET status = 'stopped' WHERE tenant_id = %s AND id = %s",
                                  (tenant_id, version["id"]))
                await cur.execute(
                    """SELECT r.id, r.ticket_id, r.current_step_id, r.thread_id, t.active_turn_id, t.thread_id AS ticket_thread
                       FROM procedure_runs r JOIN tickets t ON t.tenant_id = r.tenant_id AND t.id = r.ticket_id
                       WHERE r.tenant_id = %s AND r.procedure_version_id = %s
                         AND r.status IN ('running', 'waiting_customer', 'waiting_approval')
                       ORDER BY r.id FOR UPDATE OF r, t""", (tenant_id, version["id"]),
                )
                runs = await cur.fetchall()
                for run in runs:
                    await cur.execute(
                        """INSERT INTO procedure_run_steps
                           (tenant_id, run_id, seq, step_id, step_type, started_at, ended_at, outcome, error)
                           SELECT %s, %s, count(*) + 1, %s, 'system', now(), now(), 'handed_off', 'procedure_version_stopped'
                           FROM procedure_run_steps WHERE tenant_id = %s AND run_id = %s HAVING count(*) < 50""",
                        (tenant_id, run["id"], run["current_step_id"], tenant_id, run["id"]),
                    )
                    turn_id = run["active_turn_id"] if run["thread_id"] == run["ticket_thread"] else None
                    await _create_handoff(cur, tenant_id, run["id"], run["ticket_id"], turn_id,
                                          "procedure_version_stopped", "")
                    await cur.execute(
                        """UPDATE procedure_runs SET status = 'handed_off', lease_id = NULL, lease_until = NULL,
                           deadline_at = NULL, question_queued = FALSE, last_output_json = %s, updated_at = now()
                           WHERE tenant_id = %s AND id = %s""",
                        (Jsonb({"reason_code": "procedure_version_stopped"}), tenant_id, run["id"]),
                    )
                return {"status": "stopped", "handed_off": len(runs)}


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
