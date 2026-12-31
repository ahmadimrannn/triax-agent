"""Scoped conversation intake and turn-level provider send claims."""

from datetime import timedelta
import re
from uuid import uuid4
from uuid import UUID

from psycopg.types.json import Jsonb

from graph.inbound_automation import classify_inbound
from graph.inbound_safety import MAX_TICKET_TEXT, PREVIEW_CHARS, normalize_sender
from graph.language import select_language
from tools import db_pool
from tools.database.inbound_safety import _bounded, _key, _reserve_admission, reserve_send_attempt


LEASE = timedelta(minutes=10)
REOPEN_WINDOW = timedelta(days=30)
_ACK_ONLY = re.compile(r"(?:thanks(?: so much| a lot)?|thank you(?: so much)?|thx|ok(?:ay)?|got it)[\s.!]*", re.I)


async def read_evidence_chunks(tenant_id, chunk_ids):
    valid = []
    for value in chunk_ids or []:
        try:
            valid.append(str(UUID(str(value))))
        except (ValueError, TypeError, AttributeError):
            continue
    if not valid:
        return ""
    rows = await db_pool.fetch_all(
        "SELECT chunk_text FROM document_chunks WHERE tenant_id = %s AND id::text = ANY(%s)",
        (tenant_id, valid),
    )
    return "\n".join(str(row.get("chunk_text") or "") for row in rows)


async def _prior_confident_language(cur, ticket_id, tenant_id, sender, *, before=None, exclude=None):
    await cur.execute(
        """WITH RECURSIVE ancestry AS (
             SELECT id, previous_ticket_id, safety_sender, safety_source_scope, safety_conversation, ARRAY[id] AS seen
             FROM tickets WHERE id = %s AND tenant_id = %s
             UNION ALL
             SELECT p.id, p.previous_ticket_id, p.safety_sender, p.safety_source_scope, p.safety_conversation,
                    a.seen || p.id
             FROM tickets p JOIN ancestry a ON p.id = a.previous_ticket_id
             WHERE p.tenant_id = %s AND p.id <> ALL(a.seen)
               AND p.safety_sender IS NOT DISTINCT FROM a.safety_sender
               AND p.safety_source_scope IS NOT DISTINCT FROM a.safety_source_scope
               AND p.safety_conversation IS NOT DISTINCT FROM a.safety_conversation
           )
           SELECT m.detected_language FROM conversation_messages m JOIN ancestry a ON a.id = m.ticket_id
           WHERE m.tenant_id = %s AND m.direction = 'inbound' AND m.sender_role = 'customer'
             AND m.sender_key = %s AND m.language_confident AND m.admission->>'disposition' = 'continue'
             AND (%s::timestamptz IS NULL OR m.recorded_at < %s)
             AND (%s::uuid IS NULL OR m.id <> %s)
           ORDER BY m.recorded_at DESC, m.id DESC LIMIT 1""",
        (ticket_id, tenant_id, tenant_id, tenant_id, sender, before, before, exclude, exclude),
    )
    row = await cur.fetchone()
    return row["detected_language"] if row else None


async def _delivery_conversation(cur, tenant_id, scope, signal):
    native = _bounded(signal.get("native_thread"))
    if native:
        return _key("native", native)

    refs = list(dict.fromkeys(ref for value in (signal.get("references") or [])[:20]
                              if (ref := _bounded(value))))
    if not refs:
        reference = _bounded(signal.get("message_ref"))
        return _key("message", reference) if reference else None

    await cur.execute(
        """SELECT m.message_reference, t.safety_conversation
           FROM conversation_messages m JOIN tickets t ON t.id = m.ticket_id AND t.tenant_id = m.tenant_id
           WHERE m.tenant_id = %s AND m.source_scope = %s AND m.message_reference = ANY(%s)
           LIMIT 41""",
        (tenant_id, scope, refs),
    )
    matches = await cur.fetchall()
    keys = {row["safety_conversation"] for row in matches}
    if len(keys) == 1 and len(matches) == len({row["message_reference"] for row in matches}):
        return next(iter(keys))
    return None


async def _find_duplicate(cur, tenant_id, scope, provider_id, channel, direction):
    await cur.execute(
        """SELECT m.id, m.ticket_id, m.turn_id, m.admission AS safety,
                  v.revision, v.processing_lease_until, v.status, v.trigger_message_id, t.active_turn_id
           FROM conversation_messages m
           JOIN tickets t ON t.id = m.ticket_id AND t.tenant_id = m.tenant_id
           LEFT JOIN conversation_turns v ON v.id = m.turn_id AND v.ticket_id = t.id
           WHERE m.tenant_id = %s AND m.source_scope = %s AND m.provider_message_id = %s
             AND COALESCE(m.channel_id, '') = %s AND m.direction = %s
           FOR UPDATE OF t""",
        (tenant_id, scope, provider_id, channel, direction),
    )
    return await cur.fetchone()


async def _create_ticket(cur, state, scope, conversation, sender, safety, status, previous_ticket_id=None):
    await cur.execute(
        """INSERT INTO tickets (
               tenant_id, body, category, urgency, status, source, external_id, thread_ref, thread_id,
               sender, subject, source_integration_id, source_resource_id, external_ticket_id,
               external_thread_id, source_meta, intake_safety, safety_source_scope, safety_conversation,
               safety_sender, safety_message_ref, conversation_current, previous_ticket_id
           ) VALUES (%s,%s,'other','low',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           RETURNING id""",
        (state["tenant_id"], state["ticket_text"][:MAX_TICKET_TEXT], status, state["source"],
         _key(scope, state["external_id"]), state.get("thread_ref"), state["thread_id"],
         state.get("sender"), state.get("subject"), state.get("source_integration_id"),
         state.get("source_resource_id"), state.get("external_ticket_id"), state.get("external_thread_id"),
         Jsonb(state.get("source_meta") or {}), Jsonb(safety), scope, conversation, sender,
         _bounded((state.get("safety_context") or {}).get("message_ref")), bool(conversation), previous_ticket_id),
    )
    return (await cur.fetchone())["id"]


async def _decide_delivery(cur, config, tenant_id, scope, conversation, sender, role, reason, state, now):
    signal = state["safety_context"]
    decision = classify_inbound(
        body=state["ticket_text"], subject=state.get("subject"), sender=sender,
        signals=signal.get("flags", ()), vip_senders=config.vip_senders,
        escalation_keywords=config.escalation_keywords,
    )
    reasons = list(decision.reasons)
    disposition = decision.disposition
    retry_at = None
    if role != "customer" or reason:
        disposition = "ignored_spam" if disposition == "ignored_spam" else "ignored"
        reasons = list(dict.fromkeys([*reasons, *([reason] if reason else [])]))
    if disposition not in {"ignored", "ignored_spam"} and conversation and sender:
        await cur.execute(
            """SELECT 1 FROM conversation_messages m
               JOIN tickets t ON t.id = m.ticket_id AND t.tenant_id = m.tenant_id
               WHERE m.tenant_id = %s AND m.source_scope = %s AND t.safety_conversation = %s
                 AND m.sender_key = %s AND m.sender_role = 'customer' AND m.direction = 'inbound'
                 AND (m.admission->>'disposition' IN ('continue', 'manual_review') OR m.admission = '{}'::jsonb)
               OFFSET 1 LIMIT 1""",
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
        safety["excerpt"] = state["ticket_text"][:PREVIEW_CHARS].strip()
    if retry_at:
        safety["retry_at"] = retry_at.isoformat()
    if len(state["ticket_text"]) > MAX_TICKET_TEXT:
        safety["original_truncated"] = True
    return safety


async def admit_delivery(state, config):
    """Commit one delivery, its admission decision and any turn change together."""
    tenant_id = state["tenant_id"]
    signal = state["safety_context"]
    sender = normalize_sender(signal.get("sender_id") or state.get("sender"))
    scope = _key(state["source"], state.get("source_integration_id") or signal.get("account") or "")
    channel = str((state.get("source_meta") or {}).get("channel_id") or "")
    provider_id = state.get("provider_message_id") or state["external_id"]
    direction = state.get("message_direction") or "inbound"
    role = state.get("sender_role") or "customer"
    reason = signal.get("excluded_reason")
    message_id = uuid4()

    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        # Tenant lock protects shared admission buckets and first-ticket creation.
        # Existing ticket mutations also take the row lock shared with send claims.
        await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 32))", (str(tenant_id),))
        await cur.execute("SELECT clock_timestamp() AS now")
        now = (await cur.fetchone())["now"]
        duplicate = await _find_duplicate(cur, tenant_id, scope, provider_id, channel, direction)
        if duplicate:
            recover = (
                duplicate["turn_id"] is not None
                and duplicate["turn_id"] == duplicate["active_turn_id"]
                and duplicate["id"] == duplicate["trigger_message_id"]
                and (duplicate["status"] == "failed" or (
                    duplicate["status"] == "open" and duplicate["processing_lease_until"] is not None
                    and duplicate["processing_lease_until"] <= now
                ))
            )
            if recover:
                await cur.execute(
                    """UPDATE conversation_turns SET revision = revision + 1, status = 'open',
                           checkpoint_thread_id = %s, processing_lease_until = %s WHERE id = %s
                       RETURNING revision""",
                    (state["thread_id"], now + LEASE, duplicate["turn_id"]),
                )
                revision = (await cur.fetchone())["revision"]
                await cur.execute(
                    "UPDATE tickets SET status = 'open', thread_id = %s WHERE id = %s AND tenant_id = %s",
                    (state["thread_id"], duplicate["ticket_id"], tenant_id),
                )
                return duplicate["ticket_id"], duplicate["safety"], duplicate["turn_id"], revision, True
            return duplicate["ticket_id"], {"disposition": "duplicate", "reasons": []}, None, None, False

        conversation = await _delivery_conversation(cur, tenant_id, scope, signal)
        await cur.execute(
            """SELECT t.id, t.status, t.safety_sender, t.active_turn_id, t.resolved_at,
                      v.status AS turn_status, v.pending_question, v.required_field,
                      EXISTS (SELECT 1 FROM conversation_turn_claims c WHERE c.turn_id = t.active_turn_id) AS claimed
               FROM tickets t
               LEFT JOIN conversation_turns v ON v.ticket_id = t.id AND v.id = t.active_turn_id
               WHERE t.tenant_id = %s AND t.safety_source_scope = %s AND t.safety_conversation = %s
                 AND t.conversation_current
               FOR UPDATE OF t""",
            (tenant_id, scope, conversation),
        )
        ticket = await cur.fetchone()
        owner = ticket["safety_sender"] if ticket else None
        if signal.get("slack_thread_reply") and role == "customer":
            if not owner:
                reason = reason or "unknown_slack_thread"
            elif sender != owner:
                role = "staff" if signal.get("slack_internal_author") else "customer"
                reason = reason or ("staff_reply" if role == "staff" else "different_conversation_sender")
        elif owner and sender != owner and role == "customer":
            reason = reason or "different_conversation_sender"
        if direction == "outbound":
            role = "system"
        resolved = ticket and ticket["status"] == "resolved"
        if resolved and role == "customer" and _ACK_ONLY.fullmatch(
            str(state.get("message_body") or state["ticket_text"]).strip()
        ):
            reason = reason or "resolved_acknowledgement"
        safety = await _decide_delivery(cur, config, tenant_id, scope, conversation, sender, role, reason, state, now)
        if set(safety["reasons"]) & {"automated_reply", "out_of_office", "system_sender", "possible_automation"}:
            role = "system"
        proceed = role == "customer" and safety["disposition"] == "continue"
        status = {"continue": "open", "manual_review": "needs_human_reply"}.get(
            safety["disposition"], safety["disposition"]
        )
        if not ticket:
            owner = sender if role == "customer" and not reason else None
            ticket_id = await _create_ticket(cur, state, scope, conversation, owner, safety, status)
        else:
            ticket_id = ticket["id"]
            if resolved and role == "customer" and safety["disposition"] in {"continue", "manual_review"}:
                if ticket["resolved_at"] is not None and now - ticket["resolved_at"] >= REOPEN_WINDOW:
                    await cur.execute("UPDATE tickets SET conversation_current = FALSE WHERE id = %s AND tenant_id = %s", (ticket_id, tenant_id))
                    ticket_id = await _create_ticket(
                        cur, state, scope, conversation, owner or sender, safety, status, ticket_id,
                    )
                    ticket = None
                elif not proceed:
                    await cur.execute(
                        """UPDATE tickets SET status = 'needs_human_reply', intake_safety = %s, resolved_at = NULL
                           WHERE id = %s AND tenant_id = %s""",
                        (Jsonb(safety), ticket_id, tenant_id),
                    )

        turn_id = revision = None
        if proceed:
            prior = ticket and ticket["active_turn_id"]
            pending_question = ticket["pending_question"] if ticket and ticket["turn_status"] in {
                "waiting_on_customer", "open", "draft_pending", "needs_human_reply"
            } else None
            required_field = ticket["required_field"] if pending_question else None
            # A historical turn keeps its former single-ticket review semantics.
            fold = prior and prior != ticket_id and not ticket["claimed"] and ticket["status"] != "resolved"
            if fold:
                turn_id = prior
                await cur.execute(
                    """UPDATE conversation_turns SET revision = revision + 1, status = 'open',
                           checkpoint_thread_id = %s, processing_lease_until = %s,
                           trigger_message_id = %s, admission = %s, draft_hash = NULL, review_lease_until = NULL
                       WHERE id = %s RETURNING revision""",
                    (state["thread_id"], now + LEASE, message_id, Jsonb(safety), turn_id),
                )
                revision = (await cur.fetchone())["revision"]
            else:
                await cur.execute(
                    """INSERT INTO conversation_turns (
                           ticket_id, checkpoint_thread_id, processing_lease_until, trigger_message_id, admission,
                           pending_question, required_field
                       ) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id, revision""",
                    (ticket_id, state["thread_id"], now + LEASE, message_id, Jsonb(safety), pending_question, required_field),
                )
                turn = await cur.fetchone()
                turn_id, revision = turn["id"], turn["revision"]
            await cur.execute(
                """UPDATE tickets SET status = 'open', active_turn_id = %s, thread_id = %s,
                       body = %s, sender = %s, subject = %s, safety_sender = %s, intake_safety = %s,
                       last_error = NULL, resolved_at = NULL
                   WHERE id = %s AND tenant_id = %s""",
                (turn_id, state["thread_id"], state["ticket_text"][:MAX_TICKET_TEXT], state.get("sender"),
                 state.get("subject"), owner or sender, Jsonb(safety), ticket_id, tenant_id),
            )

        message_body = (state.get("message_body") or state["ticket_text"])[:MAX_TICKET_TEXT]
        prior_language = None
        if direction == "inbound" and role == "customer":
            prior_language = await _prior_confident_language(cur, ticket_id, tenant_id, sender or None)
        language, confident = select_language(message_body, None, True, prior_language)
        await cur.execute(
            """INSERT INTO conversation_messages (
                   id, ticket_id, turn_id, tenant_id, direction, sender_role, sender, subject, body,
                   source_scope, channel_id, provider_message_id, message_reference, sender_key,
                   provider_timestamp, recorded_at, admission, detected_language, language_confident
               ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT DO NOTHING""",
            (message_id, ticket_id, turn_id, tenant_id, direction, role, state.get("sender"),
             state.get("subject"), message_body,
             scope, channel or None, provider_id, _bounded(signal.get("message_ref")), sender or None,
             state.get("provider_timestamp"), now, Jsonb(safety), language, confident),
        )
        return ticket_id, safety, turn_id, revision, proceed


async def reserve_turn_send(ticket_id, tenant_id, turn_id, revision, final_text, final_hash, *, route=None, commerce=None):
    """Only the current turn revision can claim a provider send."""
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute(
            """SELECT t.safety_source_scope, t.safety_conversation, v.admission, v.revision
               FROM tickets t
               JOIN conversation_turns v ON v.ticket_id = t.id AND v.id = t.active_turn_id
               WHERE t.id = %s AND t.tenant_id = %s AND v.id = %s
               FOR UPDATE OF t""",
            (ticket_id, tenant_id, turn_id),
        )
        row = await cur.fetchone()
        if not row or row["revision"] != revision:
            return "stale_turn"
        if row["admission"].get("disposition") != "continue":
            return "intake_blocks_send"
        if not row["safety_conversation"] or not row["safety_source_scope"]:
            return "missing_conversation_key"
        if commerce:
            from connectors.commerce_rules import validate_commerce_claim
            blocked = await validate_commerce_claim(cur, tenant_id, ticket_id, final_text, commerce)
            if blocked:
                return blocked
        blocked = await reserve_send_attempt(
            cur, ticket_id, tenant_id, row["safety_source_scope"], row["safety_conversation"], turn_id,
        )
        if blocked:
            return blocked
        await cur.execute(
            """INSERT INTO conversation_turn_claims (turn_id, revision, final_message, final_hash, delivery_route)
               VALUES (%s,%s,%s,%s,%s)""",
            (turn_id, revision, final_text, final_hash, Jsonb(route or {})),
        )
        await cur.execute(
            "UPDATE conversation_turns SET status = 'sending', processing_lease_until = NULL WHERE id = %s",
            (turn_id,),
        )
        return None


async def load_recent_messages(ticket_id, tenant_id, turn_id, revision):
    return await db_pool.fetch_all(
        """SELECT m.sender_role, m.direction, left(m.subject, 1024) AS subject, left(m.body, 8192) AS body
           FROM tickets t
           JOIN conversation_turns v ON v.ticket_id = t.id AND v.id = t.active_turn_id
           JOIN conversation_messages m ON m.ticket_id = t.id AND m.tenant_id = t.tenant_id
           WHERE t.id = %s AND t.tenant_id = %s AND v.id = %s AND v.revision = %s
             AND m.id IS DISTINCT FROM v.trigger_message_id
             AND (
                 (m.direction = 'inbound' AND m.sender_role = 'customer'
                  AND m.sender_key = t.safety_sender AND m.admission->>'disposition' = 'continue')
                 OR (m.direction = 'outbound' AND (m.turn_id IS NOT NULL OR m.legacy_key LIKE 'outbound:%%'))
             )
           ORDER BY COALESCE(m.provider_timestamp, m.recorded_at) DESC, m.recorded_at DESC, m.id DESC
           LIMIT 20""",
        (ticket_id, tenant_id, turn_id, revision),
    )


async def load_continuation(ticket_id, tenant_id, turn_id, revision):
    return await db_pool.fetch_one(
        """SELECT v.pending_question, v.required_field FROM conversation_turns v
           JOIN tickets t ON t.id = v.ticket_id AND t.active_turn_id = v.id
           WHERE t.id = %s AND t.tenant_id = %s AND v.id = %s AND v.revision = %s""",
        (ticket_id, tenant_id, turn_id, revision),
    )


async def persist_turn_language(state, model_language, model_unsure):
    """Read the prior language and update only the active trigger message."""
    from graph.language import select_language

    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute(
            """SELECT v.trigger_message_id, m.body, m.recorded_at, m.sender_key,
                      m.detected_language, m.language_confident
               FROM tickets t JOIN conversation_turns v ON v.id = t.active_turn_id
               JOIN conversation_messages m ON m.id = v.trigger_message_id
                    AND m.ticket_id = t.id AND m.tenant_id = t.tenant_id
               WHERE t.id = %s AND t.tenant_id = %s AND v.id = %s AND v.revision = %s
               FOR UPDATE OF t""",
            (state["ticket_id"], state["tenant_id"], state["turn_id"], state["turn_revision"]),
        )
        current = await cur.fetchone()
        if not current:
            raise RuntimeError("Cannot detect language for a superseded turn")
        previous = await _prior_confident_language(cur, state["ticket_id"], state["tenant_id"], current["sender_key"],
                                                    before=current["recorded_at"], exclude=current["trigger_message_id"])
        if current["language_confident"] and len((current["body"] or "").split()) < 4:
            previous = current["detected_language"]
        language, confident = select_language(current["body"] or "", model_language, model_unsure,
                                               previous)
        await cur.execute(
            """UPDATE conversation_messages SET detected_language = %s, language_confident = %s
               WHERE id = %s AND ticket_id = %s AND tenant_id = %s""",
            (language, confident, current["trigger_message_id"], state["ticket_id"], state["tenant_id"]),
        )
        return language, confident


async def persist_turn_issues(state, primary, issues):
    ticket_id, tenant_id = state["ticket_id"], state["tenant_id"]
    turn_id, revision = state["turn_id"], state["turn_revision"]
    async with db_pool.get_db_connection() as conn, conn.transaction():
        ticket = await conn.execute(
            """SELECT t.id FROM tickets t JOIN conversation_turns v ON v.id = t.active_turn_id
               WHERE t.id = %s AND t.tenant_id = %s AND v.id = %s AND v.revision = %s FOR UPDATE OF t""",
            (ticket_id, tenant_id, turn_id, revision),
        )
        if not await ticket.fetchone():
            return
        await conn.execute(
            "UPDATE tickets SET category = %s, urgency = %s WHERE id = %s AND tenant_id = %s",
            (primary["category"], primary["urgency"], ticket_id, tenant_id),
        )
        for index, issue in enumerate(issues):
            await conn.execute(
                """INSERT INTO ticket_issues (
                       ticket_id, category, urgency, summary, intent, smalltalk_kind, source_text,
                       intent_overridden, override_reason, turn_id, turn_revision, issue_id
                   ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (ticket_id, issue["category"], issue["urgency"], issue["summary"], issue["intent"],
                 issue.get("smalltalk_kind"), issue.get("source_text"), bool(issue.get("intent_overridden")),
                 issue.get("override_reason"), turn_id, revision, str(index)),
            )


async def publish_turn_review(state, draft_hash):
    async with db_pool.get_db_connection() as conn, conn.transaction():
        result = await conn.execute(
            """SELECT v.draft_hash FROM tickets t JOIN conversation_turns v ON v.id = t.active_turn_id
               WHERE t.id = %s AND t.tenant_id = %s AND v.id = %s AND v.revision = %s
               FOR UPDATE OF t""",
            (state["ticket_id"], state["tenant_id"], state["turn_id"], state["turn_revision"]),
        )
        active = await result.fetchone()
        if not active:
            return "stale"
        if active["draft_hash"] is not None:
            return "published"
        await conn.execute(
            """UPDATE conversation_turns SET status = 'draft_pending', draft_hash = %s,
                   processing_lease_until = NULL WHERE id = %s""",
            (draft_hash, state["turn_id"]),
        )
        connector_reason = next((reason for reason in state.get("connector_holds", []) if reason.startswith("held_connector:")), None)
        await conn.execute("""UPDATE tickets SET status = %s, connector_hold_reason = %s, connector_hold_id = %s
            WHERE id = %s AND tenant_id = %s""", ("held_connector" if connector_reason else "draft_pending",
            connector_reason, state.get("connector_hold_id") if connector_reason else None, state["ticket_id"], state["tenant_id"]))
        return "new"


def approval_ref(turn_id, revision):
    return f"{turn_id}:{revision}" if turn_id and revision is not None else None


async def active_turn_review(ticket_id, tenant_id):
    return await db_pool.fetch_one(
        """SELECT v.id AS turn_id, v.revision, v.draft_hash, v.checkpoint_thread_id, v.status
           FROM tickets t JOIN conversation_turns v ON v.ticket_id = t.id AND v.id = t.active_turn_id
           WHERE t.id = %s AND t.tenant_id = %s AND v.id <> t.id""",
        (ticket_id, tenant_id),
    )


async def record_turn_review_decision(ticket_id, tenant_id, review_ref, issue_id, decision, reviewer, edit, reason):
    async with db_pool.get_db_connection() as conn, conn.transaction():
        result = await conn.execute(
            """SELECT v.id, v.revision FROM tickets t
               JOIN conversation_turns v ON v.ticket_id = t.id AND v.id = t.active_turn_id
               WHERE t.id = %s AND t.tenant_id = %s AND v.status = 'draft_pending'
                 AND (v.review_lease_until IS NULL OR v.review_lease_until <= clock_timestamp())
               FOR UPDATE OF t""",
            (ticket_id, tenant_id),
        )
        current = await result.fetchone()
        if not current or approval_ref(current["id"], current["revision"]) != review_ref:
            return False
        result = await conn.execute(
            """INSERT INTO issue_decisions (
                   ticket_id, issue_id, tenant_id, decision, edited_text, reject_reason, decided_by,
                   turn_id, turn_revision
               )
               SELECT ticket_id, issue_id, tenant_id, %s, %s, %s, %s, turn_id, turn_revision
               FROM active_ticket_proposals
               WHERE ticket_id = %s AND tenant_id = %s AND issue_id = %s AND status IN ('drafted', 'failed')
               ON CONFLICT (turn_id, turn_revision, issue_id) WHERE turn_revision IS NOT NULL DO UPDATE
               SET decision = EXCLUDED.decision, edited_text = EXCLUDED.edited_text,
                   reject_reason = EXCLUDED.reject_reason, decided_by = EXCLUDED.decided_by, decided_at = now()
               RETURNING id""",
            (decision, edit, reason, reviewer, ticket_id, tenant_id, issue_id),
        )
        return bool(await result.fetchone())


async def begin_turn_review(ticket_id, tenant_id, turn_id, revision):
    """Lease finalization before reading issue decisions for a single checkpoint resume."""
    async with db_pool.get_db_connection() as conn, conn.transaction():
        locked = await conn.execute(
            """SELECT t.id FROM tickets t JOIN conversation_turns v ON v.ticket_id = t.id AND v.id = t.active_turn_id
               WHERE t.id = %s AND t.tenant_id = %s AND v.id = %s AND v.revision = %s
               FOR UPDATE OF t""",
            (ticket_id, tenant_id, turn_id, revision),
        )
        if not await locked.fetchone():
            return None
        result = await conn.execute(
            """UPDATE conversation_turns SET review_lease_until = clock_timestamp() + INTERVAL '10 minutes'
               WHERE id = %s AND revision = %s AND status = 'draft_pending'
                 AND (review_lease_until IS NULL OR review_lease_until <= clock_timestamp())
               RETURNING checkpoint_thread_id""",
            (turn_id, revision),
        )
        row = await result.fetchone()
        return row["checkpoint_thread_id"] if row else None


async def end_turn_review(ticket_id, tenant_id, turn_id, revision, status=None):
    async with db_pool.get_db_connection() as conn, conn.transaction():
        locked = await conn.execute(
            "SELECT id FROM tickets WHERE id = %s AND tenant_id = %s AND active_turn_id = %s FOR UPDATE",
            (ticket_id, tenant_id, turn_id),
        )
        if not await locked.fetchone():
            return
        result = await conn.execute(
            """UPDATE conversation_turns SET review_lease_until = NULL, status = COALESCE(%s, status)
               WHERE id = %s AND revision = %s AND status = 'draft_pending' RETURNING id""",
            (status, turn_id, revision),
        )
        if status and await result.fetchone():
            await conn.execute("UPDATE tickets SET status = %s WHERE id = %s AND tenant_id = %s", (status, ticket_id, tenant_id))


async def fail_turn(ticket_id, tenant_id, turn_id, revision, error):
    async with db_pool.get_db_connection() as conn, conn.transaction():
        locked = await conn.execute(
            "SELECT id FROM tickets WHERE id = %s AND tenant_id = %s AND active_turn_id = %s FOR UPDATE",
            (ticket_id, tenant_id, turn_id),
        )
        if not await locked.fetchone():
            return
        updated = await conn.execute(
            """UPDATE conversation_turns SET status = 'failed', processing_lease_until = NULL
               WHERE ticket_id = %s AND id = %s AND revision = %s AND status = 'open'
                 AND NOT EXISTS (SELECT 1 FROM conversation_turn_claims WHERE turn_id = %s)""",
            (ticket_id, turn_id, revision, turn_id),
        )
        if updated.rowcount:
            await conn.execute(
                """UPDATE tickets SET status = 'failed', last_error = %s
                   WHERE tenant_id = %s AND id = %s AND active_turn_id = %s""",
                (error[:1000], tenant_id, ticket_id, turn_id),
            )


async def finish_turn_send(state, reply_text, provider_message_id, *, confirmed_by=None):
    """Record confirmed outbound and its state, or persist an uncertain claim."""
    ticket_id, tenant_id, turn_id = state["ticket_id"], state["tenant_id"], state["turn_id"]
    source = state["source"]
    subject = state.get("subject") or None
    if source in {"gmail", "email_forward"}:
        subject = subject if subject and subject.lower().startswith("re:") else f"Re: {subject or 'Your support request'}"
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute(
            """SELECT safety_source_scope FROM tickets WHERE id = %s AND tenant_id = %s
               FOR UPDATE""",
            (ticket_id, tenant_id),
        )
        ticket = await cur.fetchone()
        if not ticket:
            return
        await cur.execute(
            """UPDATE conversation_turn_claims
               SET status = %s, provider_message_id = %s,
                   reconciliation = CASE WHEN %s::text IS NULL THEN reconciliation
                       ELSE reconciliation || jsonb_build_object('confirmed_by', %s::text, 'confirmed_at', now()) END
               WHERE turn_id = %s AND revision = %s AND attempt_no = %s AND (
                   (%s::text IS NULL AND (status = 'claimed' OR (status = 'uncertain' AND %s::text IS NOT NULL)))
                   OR (%s::text IS NOT NULL AND reconciliation->>'status' = 'found'
                       AND reconciliation->>'provider_message_id' = %s
                       AND (status = 'uncertain' OR (status = 'claimed' AND claimed_at <= now() - interval '10 minutes')))
               )
               RETURNING turn_id""",
            ("sent" if provider_message_id else "uncertain", provider_message_id, confirmed_by, confirmed_by,
             turn_id, state["turn_revision"], state.get("attempt_no", 1), confirmed_by, provider_message_id,
             confirmed_by, provider_message_id),
        )
        if not await cur.fetchone():
            return False
        clarification_field = state.get("clarification_field") if state.get("human_review_reason") else None
        waiting = bool(provider_message_id and clarification_field)
        delivered_status = state.get("final_ticket_status") or "resolved"
        if waiting and str(clarification_field).startswith("procedure:"):
            try:
                _, run_part, customer_part = clarification_field.split(":")
                run_id, customer_id = UUID(run_part), UUID(customer_part)
                days = state.get("procedure_wait_days", (state.get("tenant_config") or {}).get("procedure_wait_days", 3))
                if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 365:
                    raise ValueError("Invalid procedure wait duration")
                await cur.execute(
                    """UPDATE procedure_runs r SET deadline_at = now() + (%s * interval '1 day'),
                              updated_at = now() FROM tickets t
                       WHERE r.tenant_id = %s AND r.id = %s AND r.ticket_id = %s
                         AND r.thread_id = %s AND r.status = 'waiting_customer' AND NOT r.question_queued
                         AND t.tenant_id = r.tenant_id AND t.id = r.ticket_id AND t.customer_id = %s
                       RETURNING r.id""",
                    (days, tenant_id, run_id, ticket_id, state.get("thread_id"), customer_id),
                )
                if not await cur.fetchone():
                    waiting, delivered_status = False, "needs_human_reply"
            except (TypeError, ValueError):
                waiting, delivered_status = False, "needs_human_reply"
        turn_status = "waiting_on_customer" if waiting else "resolved" if provider_message_id else "uncertain"
        if provider_message_id and not waiting and delivered_status == "needs_human_reply":
            turn_status = "needs_human_reply"
        if provider_message_id:
            await cur.execute(
                """INSERT INTO conversation_messages (
                       ticket_id, turn_id, tenant_id, direction, sender_role, sender, subject, body,
                       source_scope, channel_id, provider_message_id
                   ) VALUES (%s,%s,%s,'outbound','system',%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (ticket_id, provider_message_id)
                   WHERE direction = 'outbound' AND provider_message_id IS NOT NULL
                   DO UPDATE SET turn_id = EXCLUDED.turn_id,
                                 sender = COALESCE(conversation_messages.sender, EXCLUDED.sender),
                                 subject = COALESCE(conversation_messages.subject, EXCLUDED.subject)""",
                (ticket_id, turn_id, tenant_id, (state.get("ticket_meta") or {}).get("mailbox_sender"),
                 subject, reply_text, ticket["safety_source_scope"],
                 (state.get("source_meta") or {}).get("channel_id"), provider_message_id),
            )
            await cur.execute(
                "INSERT INTO outbound_log (ticket_id, source, message_id) VALUES (%s,%s,%s)",
                (ticket_id, source, provider_message_id),
            )
        await cur.execute(
            """UPDATE conversation_turns SET status = %s, pending_question = %s, required_field = %s
               WHERE id = %s""",
            (turn_status, reply_text if waiting else None, clarification_field if waiting else None, turn_id),
        )
        await cur.execute(
            """UPDATE tickets SET status = %s, last_error = %s,
                   resolved_at = CASE WHEN %s THEN clock_timestamp() ELSE resolved_at END
               WHERE id = %s AND active_turn_id = %s AND tenant_id = %s""",
            ("open" if waiting else delivered_status if provider_message_id else "send_failed",
             None if provider_message_id else "Provider delivery could not be confirmed.",
             bool(provider_message_id and not waiting and delivered_status == "resolved"), ticket_id, turn_id, tenant_id),
        )
        if provider_message_id and not waiting:
            await cur.execute("""INSERT INTO jobs (tenant_id, job_type, idempotency_key, payload, status, max_attempts)
                SELECT t.tenant_id, 'crm_note', 'crm-note:' || t.id::text || ':' || (t.crm_context->>'connector_id'),
                       jsonb_build_object('ticket_id', t.id, 'outcome', %s, 'connector_id', t.crm_context->>'connector_id', 'connector_generation', t.crm_context->'connector_generation', 'contact_id', t.crm_context->>'contact_id'), 'pending', 3
                FROM tickets t WHERE t.tenant_id = %s AND t.id = %s
                  AND t.crm_context->>'connector_id' IS NOT NULL AND t.crm_context->>'contact_id' IS NOT NULL
                ON CONFLICT (tenant_id, idempotency_key) DO NOTHING""",
                ("human-approved" if state.get("human_review_reason") else "auto-answered", tenant_id, ticket_id))
        return True


async def find_unconfirmed_delivery(ticket_id, tenant_id, turn_id):
    return await db_pool.fetch_one(
        """SELECT c.turn_id, c.revision, c.final_message, c.final_hash, c.provider_message_id, c.claimed_at, c.attempt_no,
                  c.delivery_route, c.reconciliation, t.safety_source_scope, m.body AS trigger_message_body
           FROM tickets t JOIN conversation_turns v ON v.ticket_id = t.id
           JOIN conversation_turn_claims c ON c.turn_id = v.id
           LEFT JOIN conversation_messages m ON m.id = v.trigger_message_id AND m.tenant_id = t.tenant_id
           WHERE t.id = %s AND t.tenant_id = %s AND v.id = %s
             AND (c.status = 'uncertain' OR (c.status = 'claimed' AND c.claimed_at <= now() - interval '10 minutes'))""",
        (ticket_id, tenant_id, turn_id),
    )


async def save_delivery_reconciliation(ticket_id, tenant_id, turn_id, attempt_no, evidence):
    return await db_pool.fetch_one(
        """UPDATE conversation_turn_claims c
           SET reconciliation = %s::jsonb || jsonb_build_object('observed_at', now()), status = 'uncertain'
           FROM conversation_turns v JOIN tickets t ON t.id = v.ticket_id
           WHERE c.turn_id = v.id AND v.id = %s AND t.id = %s AND t.tenant_id = %s AND c.attempt_no = %s
             AND (c.status = 'uncertain' OR (c.status = 'claimed' AND c.claimed_at <= now() - interval '10 minutes'))
           RETURNING c.reconciliation""",
        (Jsonb(evidence), turn_id, ticket_id, tenant_id, attempt_no),
    )


async def reserve_delivery_retry(ticket_id, tenant_id, turn_id, lookup_id, reviewer, expected_text, expected_hash):
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute(
            """SELECT t.safety_source_scope, t.safety_conversation, c.final_message, c.revision, c.delivery_route
               FROM tickets t JOIN conversation_turns v ON v.ticket_id = t.id AND v.id = t.active_turn_id
               JOIN conversation_turn_claims c ON c.turn_id = v.id
               WHERE t.id = %s AND t.tenant_id = %s AND v.id = %s AND c.attempt_no = 1
                 AND c.status = 'uncertain' AND c.reconciliation->>'status' = 'no_match'
                 AND c.reconciliation->>'lookup_id' = %s
                 AND c.final_message = %s AND c.final_hash = %s
                 AND (c.reconciliation->>'observed_at')::timestamptz > now() - interval '5 minutes'
               FOR UPDATE OF t, c""",
            (ticket_id, tenant_id, turn_id, lookup_id, expected_text, expected_hash),
        )
        row = await cur.fetchone()
        if not row:
            return None, "retry_requires_current_no_match"
        commerce = (row.get("delivery_route") or {}).get("commerce")
        if commerce:
            from connectors.commerce_rules import validate_commerce_claim
            blocked = await validate_commerce_claim(cur, tenant_id, ticket_id, expected_text, commerce)
            if blocked:
                return None, blocked
        blocked = await reserve_send_attempt(
            cur, ticket_id, tenant_id, row["safety_source_scope"], row["safety_conversation"], turn_id, attempt_no=2,
        )
        if blocked:
            return None, blocked
        await cur.execute(
            """UPDATE conversation_turn_claims SET status = 'claimed', attempt_no = 2, claimed_at = now(),
                   reconciliation = reconciliation || jsonb_build_object(
                       'status', 'retry_confirmed', 'confirmed_by', %s::text, 'confirmed_at', now())
               WHERE turn_id = %s""",
            (reviewer, turn_id),
        )
        await cur.execute("UPDATE conversation_turns SET status = 'sending' WHERE id = %s", (turn_id,))
        return row, None


async def record_turn_hold(state, reasons, *, manual=False):
    async with db_pool.get_db_connection() as conn, conn.transaction():
        locked = await conn.execute(
            """SELECT t.id FROM tickets t JOIN conversation_turns v ON v.id = t.active_turn_id
               WHERE t.id = %s AND t.tenant_id = %s AND v.id = %s AND v.revision = %s FOR UPDATE OF t""",
            (state["ticket_id"], state["tenant_id"], state["turn_id"], state["turn_revision"]),
        )
        if not await locked.fetchone():
            return
        await conn.execute(
            """UPDATE tickets SET intake_safety = COALESCE(intake_safety, '{}'::jsonb) ||
                   jsonb_build_object('send_reasons', COALESCE(intake_safety->'send_reasons', '[]'::jsonb) || %s::jsonb)
                   || CASE WHEN %s THEN jsonb_build_object('send_retry_at',
                       (date_trunc('day', now() AT TIME ZONE 'UTC') + interval '1 day') AT TIME ZONE 'UTC')
                      ELSE '{}'::jsonb END,
                   status = CASE WHEN %s THEN 'needs_human_reply' ELSE status END WHERE id = %s AND tenant_id = %s""",
            (Jsonb(reasons), "thread_reply_cap" in reasons, manual, state["ticket_id"], state["tenant_id"]),
        )
        if manual:
            await conn.execute(
                """UPDATE conversation_turns SET status = 'needs_human_reply', processing_lease_until = NULL
                   WHERE id = %s AND status IN ('open', 'draft_pending')""",
                (state["turn_id"],),
            )


async def get_conversation_messages(ticket_id, tenant_id, before=None, page_size=50):
    rows = await db_pool.fetch_all(
        """WITH RECURSIVE lineage AS (
               SELECT id, previous_ticket_id FROM tickets WHERE id = %s AND tenant_id = %s
               UNION
               SELECT t.id, t.previous_ticket_id FROM tickets t JOIN lineage l ON t.id = l.previous_ticket_id
               WHERE t.tenant_id = %s
           ), cursor_message AS (
               SELECT m.id, m.recorded_at, COALESCE(m.provider_timestamp, m.recorded_at) AS occurred_at
               FROM conversation_messages m JOIN lineage l ON l.id = m.ticket_id
               WHERE m.id = %s AND m.tenant_id = %s
           )
           SELECT m.id, m.ticket_id, m.direction, m.sender_role, m.sender, m.subject, m.body,
                  m.provider_message_id, m.provider_timestamp, m.recorded_at, m.admission
           FROM conversation_messages m JOIN lineage l ON l.id = m.ticket_id
           WHERE m.tenant_id = %s AND (%s::uuid IS NULL OR
                 (COALESCE(m.provider_timestamp, m.recorded_at), m.recorded_at, m.id) <
                 (SELECT occurred_at, recorded_at, id FROM cursor_message))
           ORDER BY COALESCE(m.provider_timestamp, m.recorded_at) DESC, m.recorded_at DESC, m.id DESC
           LIMIT %s""",
        (ticket_id, tenant_id, tenant_id, before, tenant_id, tenant_id, before, page_size + 1),
    )
    return {
        "messages": list(reversed(rows[:page_size])),
        "next_before": rows[page_size - 1]["id"] if len(rows) > page_size else None,
    }


async def get_unconfirmed_deliveries(ticket_id, tenant_id):
    return await db_pool.fetch_all(
        """SELECT c.turn_id, c.claimed_at, c.status, c.reconciliation, c.attempt_no,
                  (c.status = 'uncertain' AND c.attempt_no = 1 AND t.active_turn_id = c.turn_id) AS retry_eligible
           FROM conversation_turn_claims c JOIN conversation_turns v ON v.id = c.turn_id
           JOIN tickets t ON t.id = v.ticket_id
           WHERE t.id = %s AND t.tenant_id = %s
             AND (c.status = 'uncertain' OR (c.status = 'claimed' AND c.claimed_at <= now() - interval '10 minutes'))
           ORDER BY c.claimed_at DESC""",
        (ticket_id, tenant_id),
    )
