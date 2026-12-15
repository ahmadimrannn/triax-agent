from typing import Any
from uuid import UUID

from tools.db_pool import execute, fetch_all, fetch_one
from utils.resilience import with_resilience


@with_resilience()
async def log_token_usage(
    ticket_id: UUID,
    tenant_id: UUID,
    node_name: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    total_tokens: int,
) -> None:
    """Record LLM token usage for a ticket node, tagged with tenant_id."""
    await execute(
        """
        INSERT INTO token_usage_log (
            ticket_id, tenant_id, node_name, model,
            input_tokens, output_tokens, total_tokens
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (ticket_id, tenant_id, node_name, model, input_tokens, output_tokens, total_tokens),
    )


@with_resilience()
async def get_ticket_token_usage(ticket_id: UUID, tenant_id: UUID) -> list[dict]:
    """Return all token_usage_log rows for a ticket, strictly scoped by tenant_id."""
    return await fetch_all(
        """
        SELECT node_name, model, input_tokens, output_tokens, total_tokens, created_at
        FROM token_usage_log
        WHERE ticket_id = %s AND tenant_id = %s
        ORDER BY created_at ASC
        """,
        (ticket_id, tenant_id),
    )


@with_resilience()
async def get_tenant_token_rollup(tenant_id: UUID) -> dict[str, Any]:
    """
    Roll up total token usage and ticket count across all tickets for a tenant.
    """
    totals = await fetch_one(
        """
        SELECT
            COALESCE(SUM(input_tokens), 0)::bigint AS input_tokens,
            COALESCE(SUM(output_tokens), 0)::bigint AS output_tokens,
            COALESCE(SUM(total_tokens), 0)::bigint AS total_tokens,
            COUNT(DISTINCT ticket_id)::bigint AS ticket_count
        FROM token_usage_log
        WHERE tenant_id = %s
        """,
        (tenant_id,),
    )
    by_model = await fetch_all(
        """
        SELECT
            model,
            node_name,
            COALESCE(SUM(input_tokens), 0)::bigint AS input_tokens,
            COALESCE(SUM(output_tokens), 0)::bigint AS output_tokens,
            COALESCE(SUM(total_tokens), 0)::bigint AS total_tokens
        FROM token_usage_log
        WHERE tenant_id = %s
        GROUP BY model, node_name
        ORDER BY model, node_name
        """,
        (tenant_id,),
    )
    return {
        "tenant_id": str(tenant_id),
        **(totals or {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "ticket_count": 0}),
        "breakdown": by_model,
    }


@with_resilience()
async def get_tenant_billing_report(
    tenant_id: UUID,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """
    Phase 27: Billing-ready usage report per tenant per billing period:
    ticket volume, token cost, and auto-send vs human-review split.
    """
    date_filter = ""
    params: list[Any] = [tenant_id]
    if start_date:
        date_filter += " AND created_at >= %s::timestamptz"
        params.append(start_date)
    if end_date:
        date_filter += " AND created_at < (%s::date + interval '1 day')::timestamptz"
        params.append(end_date)

    ticket_row = await fetch_one(
        f"""
        SELECT COUNT(*)::bigint AS ticket_volume
        FROM tickets
        WHERE tenant_id = %s {date_filter}
        """,
        tuple(params),
    )

    split_row = await fetch_one(
        f"""
        SELECT
            COUNT(DISTINCT CASE
                WHEN p.would_auto_send IS TRUE AND p.decided_by IS NULL AND t.status != 'failed' THEN t.id
                WHEN o.id IS NOT NULL AND p.decided_by IS NULL THEN t.id
            END)::bigint AS auto_sent_count,
            COUNT(DISTINCT CASE
                WHEN p.status IN ('drafted', 'failed') AND NOT EXISTS (
                    SELECT 1 FROM ticket_send_claims tsc WHERE tsc.ticket_id = t.id
                ) THEN t.id
            END)::bigint AS pending_review_count
        FROM tickets t
        LEFT JOIN proposals p ON p.ticket_id = t.id AND p.tenant_id = t.tenant_id
        LEFT JOIN outbound_log o ON o.ticket_id = t.id
        WHERE t.tenant_id = %s {date_filter.replace('created_at', 't.created_at')}
        """,
        tuple(params),
    )

    token_row = await fetch_one(
        f"""
        SELECT
            COALESCE(SUM(input_tokens), 0)::bigint AS input_tokens,
            COALESCE(SUM(output_tokens), 0)::bigint AS output_tokens,
            COALESCE(SUM(total_tokens), 0)::bigint AS total_tokens
        FROM token_usage_log
        WHERE tenant_id = %s {date_filter}
        """,
        tuple(params),
    )

    by_model = await fetch_all(
        f"""
        SELECT
            model,
            COALESCE(SUM(input_tokens), 0)::bigint AS input_tokens,
            COALESCE(SUM(output_tokens), 0)::bigint AS output_tokens,
            COALESCE(SUM(total_tokens), 0)::bigint AS total_tokens
        FROM token_usage_log
        WHERE tenant_id = %s {date_filter}
        GROUP BY model
        ORDER BY model
        """,
        tuple(params),
    )

    in_tok = int((token_row or {}).get("input_tokens") or 0)
    out_tok = int((token_row or {}).get("output_tokens") or 0)
    # Gemini Flash-Lite blended reference pricing ($0.075 / 1M input, $0.30 / 1M output)
    est_cost = round((in_tok / 1_000_000) * 0.075 + (out_tok / 1_000_000) * 0.30, 6)

    volume = int((ticket_row or {}).get("ticket_volume") or 0)
    auto_sent = int((split_row or {}).get("auto_sent_count") or 0)
    pending_review = int((split_row or {}).get("pending_review_count") or 0)
    human_review = max(0, volume - auto_sent) if volume else 0
    auto_rate = round((auto_sent / volume) * 100, 1) if volume > 0 else 0.0

    failed_row = await fetch_one(
        f"""
        SELECT COUNT(*)::bigint AS failed_count
        FROM tickets
        WHERE tenant_id = %s AND status = 'failed' {date_filter}
        """,
        tuple(params),
    )
    failed_count = int((failed_row or {}).get("failed_count") or 0)

    quality_row = await fetch_one(
        f"""
        SELECT
            COUNT(*) FILTER (WHERE status = 'approved')::bigint AS approved_count,
            COUNT(*) FILTER (WHERE status = 'approved' AND was_edited IS FALSE)::bigint AS approved_unedited,
            COUNT(*) FILTER (WHERE shadow_verdict = 'correct')::bigint AS shadow_correct,
            COUNT(*) FILTER (WHERE shadow_verdict = 'wrong')::bigint AS shadow_wrong
        FROM proposals
        WHERE tenant_id = %s {date_filter}
        """,
        tuple(params),
    )
    top_categories = await fetch_all(
        f"""
        SELECT category, COUNT(*)::bigint AS count
        FROM tickets
        WHERE tenant_id = %s {date_filter}
        GROUP BY category
        ORDER BY count DESC
        LIMIT 10
        """,
        tuple(params),
    )

    approved_count = int((quality_row or {}).get("approved_count") or 0)
    approved_unedited = int((quality_row or {}).get("approved_unedited") or 0)
    shadow_correct = int((quality_row or {}).get("shadow_correct") or 0)
    shadow_wrong = int((quality_row or {}).get("shadow_wrong") or 0)

    resolved_count = auto_sent + approved_count
    cost_per_resolved = round(est_cost / resolved_count, 6) if resolved_count > 0 else 0.0
    approval_without_edit_pct = (
        round((approved_unedited / approved_count) * 100, 1) if approved_count > 0 else 100.0
    )
    shadow_total = shadow_correct + shadow_wrong
    shadow_accuracy_pct = (
        round((shadow_correct / shadow_total) * 100, 1) if shadow_total > 0 else None
    )
    estimated_hours_saved = round((auto_sent * 6 + approved_unedited * 4) / 60, 2)

    return {
        "tenant_id": str(tenant_id),
        "start_date": start_date,
        "end_date": end_date,
        "ticket_volume": volume,
        "auto_sent_count": auto_sent,
        "human_review_count": human_review,
        "pending_review_count": pending_review,
        "failed_count": failed_count,
        "auto_send_rate_pct": auto_rate,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": int((token_row or {}).get("total_tokens") or 0),
        "estimated_cost_usd": est_cost,
        "cost_per_resolved_ticket_usd": cost_per_resolved,
        "approval_without_edit_rate_pct": approval_without_edit_pct,
        "shadow_accuracy_pct": shadow_accuracy_pct,
        "estimated_hours_saved": estimated_hours_saved,
        "top_categories": top_categories,
        "by_model": by_model,
    }
