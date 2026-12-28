"""Durable admission and outbound reservations for Phase 32."""

import hashlib
import json
import math
from datetime import timedelta

from psycopg.types.json import Jsonb

from graph.inbound_automation import classify_inbound
from graph.inbound_safety import MAX_TICKET_TEXT, PREVIEW_CHARS, normalize_sender
from tools import db_pool


def _key(*values) -> str:
    return hashlib.sha256(json.dumps(values, default=str).encode()).hexdigest()


def _bounded(value, size=320):
    if isinstance(value, str) and 0 < len(value) <= size:
        return value.strip() or None
    return None


async def _conversation(cur, tenant_id, scope, signals):
    native = _bounded(signals.get("native_thread"))
    if native:
        return _key("native", native)
    refs = list(dict.fromkeys(ref for value in (signals.get("references") or [])[:20]
                              if (ref := _bounded(value))))
    if not refs:
        return None
    await cur.execute(
        """
        SELECT safety_message_ref, safety_conversation FROM tickets
        WHERE tenant_id = %s AND safety_source_scope = %s AND safety_message_ref = ANY(%s)
        LIMIT 41
        """, (tenant_id, scope, refs),
    )
    rows = await cur.fetchall()
    # Missing references are inconclusive; conflicting or duplicated stored IDs are ambiguous.
    if len({r["safety_message_ref"] for r in rows}) != len(rows):
        return None
    keys = {r["safety_conversation"] for r in rows if r["safety_conversation"]}
    return next(iter(keys)) if len(keys) == 1 else None


async def _reserve_admission(cur, tenant_id, scope, sender, config, now):
    buckets = [("tenant", config.inbound_tenant_per_minute, config.inbound_tenant_burst)]
    if sender:
        sender_scope = scope if not "@" in sender else ""
        buckets.append((_key("sender", sender_scope, sender),
                        config.inbound_sender_per_minute, config.inbound_sender_burst))
    values, waits = [], []
    for bucket, rate, burst in buckets:
        await cur.execute(
            "SELECT tokens, updated_at FROM inbound_safety_buckets WHERE tenant_id = %s AND bucket = %s",
            (tenant_id, bucket),
        )
        prior = await cur.fetchone()
        elapsed = max(0, (now - prior["updated_at"]).total_seconds()) if prior else 0
        tokens = min(burst, prior["tokens"] + elapsed * rate / 60) if prior else burst
        if tokens < 1:
            reason = "tenant_rate_limit" if bucket == "tenant" else "sender_rate_limit"
            waits.append((reason, math.ceil((1 - tokens) * 60 / rate)))
        values.append((bucket, tokens))
    if waits:
        return [reason for reason, _ in waits], now + timedelta(seconds=max(seconds for _, seconds in waits))
    for bucket, tokens in values:
        await cur.execute(
            """
            INSERT INTO inbound_safety_buckets (tenant_id, bucket, tokens, updated_at)
            VALUES (%s, %s, %s, %s) ON CONFLICT (tenant_id, bucket) DO UPDATE
            SET tokens = EXCLUDED.tokens, updated_at = EXCLUDED.updated_at
            """, (tenant_id, bucket, tokens - 1, now),
        )
    return [], None


async def admit_ticket(state, config):
    tenant_id = state["tenant_id"]
    source = state.get("source")
    external = state.get("external_id")
    thread = state["thread_id"]
    signal = state.get("safety_context") or {}
    sender = normalize_sender(signal.get("sender_id") or state.get("sender"))
    scope = _key(source or "api", state.get("source_integration_id") or signal.get("account") or "")
    intake = _key(scope, external or thread)
    body = state["ticket_text"]
    decision = classify_inbound(
        body=body, subject=state.get("subject"), sender=sender, signals=signal.get("flags", ()),
        vip_senders=config.vip_senders, escalation_keywords=config.escalation_keywords,
    )
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        # Serializes same-tenant decisions, contact counts and both bucket updates.
        await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 32))", (str(tenant_id),))
        await cur.execute("SELECT clock_timestamp() AS now")
        now = (await cur.fetchone())["now"]
        await cur.execute(
            """SELECT id, status, intake_safety, intake_lease_until FROM tickets WHERE tenant_id = %s
               AND (intake_key = %s OR (%s::text IS NOT NULL AND source = %s AND external_id = %s))
               LIMIT 1""",
            (tenant_id, intake, external, source, external),
        )
        existing = await cur.fetchone()
        if existing:
            saved = existing["intake_safety"] or {}
            lease = existing["intake_lease_until"]
            retryable = existing["status"] == "failed" or (
                existing["status"] == "open" and lease is not None and lease <= now
            )
            if saved.get("disposition") == "continue" and retryable:
                await cur.execute(
                    """UPDATE tickets SET thread_id = %s, intake_lease_until = %s, status = 'open'
                       WHERE tenant_id = %s AND id = %s""",
                    (thread, now + timedelta(minutes=10), tenant_id, existing["id"]),
                )
                return existing["id"], saved, True
            return existing["id"], saved or {"disposition": "duplicate", "reasons": []}, False

        conversation = await _conversation(cur, tenant_id, scope, signal)
        reference = _bounded(signal.get("message_ref"))
        # An adapter-supplied Message-ID may establish a root for future resolved references.
        if not conversation and reference and not signal.get("references"):
            conversation = _key("message", reference)
        reasons = list(decision.reasons)
        disposition = decision.disposition
        retry_at = None
        if disposition not in {"ignored", "ignored_spam"} and conversation and sender:
            await cur.execute(
                """SELECT 1 FROM tickets WHERE tenant_id = %s AND safety_source_scope = %s
                   AND safety_conversation = %s AND safety_sender = %s
                   AND status NOT IN ('ignored', 'ignored_spam') OFFSET 1 LIMIT 1""",
                (tenant_id, scope, conversation, sender),
            )
            if await cur.fetchone():
                reasons.append("third_contact")
                disposition = "manual_review"
        if disposition == "continue":
            reasons, retry_at = await _reserve_admission(cur, tenant_id, scope, sender, config, now)
            if reasons:
                disposition = "manual_review"
        safety = {"disposition": disposition, "reasons": reasons}
        if disposition == "manual_review":
            safety["excerpt"] = body[:PREVIEW_CHARS].strip()
        if retry_at:
            safety["retry_at"] = retry_at.isoformat()
        if len(body) > MAX_TICKET_TEXT:
            safety["original_truncated"] = True
        status = {"continue": "open", "manual_review": "needs_human_reply"}.get(disposition, disposition)
        stored_body = body[:MAX_TICKET_TEXT] if disposition not in {"ignored", "ignored_spam"} else body[:PREVIEW_CHARS]
        await cur.execute(
            """INSERT INTO tickets (tenant_id, body, category, urgency, status, source, external_id,
                   thread_ref, thread_id, sender, subject, source_integration_id, source_resource_id,
                   external_ticket_id, external_thread_id, source_meta, intake_key, intake_safety,
                   safety_source_scope, safety_conversation, safety_sender, safety_message_ref, intake_lease_until)
               VALUES (%s,%s,'other','low',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               RETURNING id""",
            (tenant_id, stored_body, status, source, external, state.get("thread_ref"), thread, sender,
             (state.get("subject") or "")[:1024], state.get("source_integration_id"),
             state.get("source_resource_id"), state.get("external_ticket_id"), state.get("external_thread_id"),
             Jsonb(state.get("source_meta") or {}), intake, Jsonb(safety), scope, conversation, sender,
             reference, now + timedelta(minutes=10) if disposition == "continue" else None),
        )
        row = await cur.fetchone()
        return row["id"], safety, disposition == "continue"


async def record_safety_hold(ticket_id, tenant_id, reasons, *, manual=False):
    await db_pool.execute(
        """UPDATE tickets SET intake_safety = COALESCE(intake_safety, '{}'::jsonb)
               || jsonb_build_object('send_reasons', (
                   SELECT jsonb_agg(DISTINCT reason ORDER BY reason)
                   FROM jsonb_array_elements_text(
                       COALESCE(intake_safety->'send_reasons', '[]'::jsonb) || %s::jsonb
                   ) AS r(reason)
               )),
               status = CASE WHEN %s THEN 'needs_human_reply' ELSE status END
           WHERE id = %s AND tenant_id = %s""",
        (Jsonb(reasons), manual, ticket_id, tenant_id),
    )


async def reserve_send_attempt(cur, ticket_id, tenant_id, scope, conversation, turn_id=None, attempt_no=1):
    # A reopened ticket has a different row lock but uses the same daily budget.
    await cur.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 33))",
        (_key(tenant_id, scope, conversation),),
    )
    await cur.execute(
        """
        SELECT (clock_timestamp() AT TIME ZONE 'UTC')::date AS today,
               EXISTS (
                   SELECT 1 FROM safety_send_attempts
                   WHERE (turn_id = %s AND attempt_no = %s)
                      OR (ticket_id = %s AND turn_id IS NULL AND %s::uuid IS NULL)
               ) AS attempted
        """,
        (turn_id, attempt_no, ticket_id, turn_id),
    )
    reservation = await cur.fetchone()
    if reservation["attempted"]:
        return "send_claim_unavailable"
    await cur.execute(
        """SELECT count(*) AS attempts FROM safety_send_attempts
           WHERE tenant_id = %s AND source_scope = %s AND conversation = %s AND reply_day = %s""",
        (tenant_id, scope, conversation, reservation["today"]),
    )
    if (await cur.fetchone())["attempts"] >= 5:
        return "thread_reply_cap"
    await cur.execute(
        """INSERT INTO safety_send_attempts (
               ticket_id, tenant_id, source_scope, conversation, reply_day, turn_id, attempt_no
           ) VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (ticket_id, tenant_id, scope, conversation, reservation["today"], turn_id, attempt_no),
    )
    return None


async def reserve_outbound(ticket_id, tenant_id, final_text, final_hash, *, commerce=None):
    """Return None only to the single caller entitled to attempt delivery."""
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute(
            """SELECT safety_source_scope, safety_conversation, intake_safety, active_turn_id FROM tickets
               WHERE id = %s AND tenant_id = %s FOR UPDATE""", (ticket_id, tenant_id),
        )
        row = await cur.fetchone()
        if not row or not row["safety_conversation"] or not row["safety_source_scope"]:
            return "missing_conversation_key"
        if row["active_turn_id"] and row["active_turn_id"] != ticket_id:
            return "stale_turn"
        if (row["intake_safety"] or {}).get("disposition") != "continue":
            return "intake_blocks_send"
        if commerce:
            from connectors.commerce_rules import validate_commerce_claim
            blocked = await validate_commerce_claim(cur, tenant_id, ticket_id, final_text, commerce)
            if blocked:
                return blocked
        await cur.execute(
            """SELECT status, final_hash FROM ticket_send_claims
               WHERE ticket_id = %s AND tenant_id = %s FOR UPDATE""", (ticket_id, tenant_id),
        )
        claim = await cur.fetchone()
        if claim and (claim["status"] != "claimed" or claim["final_hash"] != final_hash):
            return "send_claim_unavailable"
        blocked = await reserve_send_attempt(
            cur, ticket_id, tenant_id, row["safety_source_scope"], row["safety_conversation"]
        )
        if blocked:
            return blocked
        if not claim:
            await cur.execute(
                """INSERT INTO ticket_send_claims (ticket_id, tenant_id, status, final_message, final_hash, claimed_by)
                   VALUES (%s,%s,'claimed',%s,%s,'auto_send')""",
                (ticket_id, tenant_id, final_text, final_hash),
            )
        return None


async def prune_inactive_buckets():
    # Even at the minimum refill rate, all allowed bursts refill long before this cutoff.
    await db_pool.execute(
        """DELETE FROM inbound_safety_buckets WHERE (tenant_id, bucket) IN (
               SELECT tenant_id, bucket FROM inbound_safety_buckets
               WHERE updated_at < now() - interval '1 day' LIMIT 1000 FOR UPDATE SKIP LOCKED
           )"""
    )


async def needs_intake_recovery(tenant_id, source, external_id):
    """Gmail polls keep their duplicate fast path, except for recoverable admission."""
    if db_pool.pool is None:
        return False
    return bool(await db_pool.fetch_one(
        """SELECT 1 FROM tickets WHERE tenant_id = %s AND source = %s AND external_id = %s
           AND intake_safety->>'disposition' = 'continue'
           AND (status = 'failed' OR (status = 'open' AND intake_lease_until <= now()))""",
        (tenant_id, source, external_id),
    ))
