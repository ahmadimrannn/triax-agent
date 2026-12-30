from datetime import datetime, timezone
import hashlib
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from config.tenant_config import TenantConfig, get_tenant_config
from evals.regression import list_eval_runs, run_tenant_regression_eval
from graph.assembler import assemble_ticket_reply, message_fingerprint
from graph.gate import normalize_uncovered_aspects
from graph.graph_executor import execute_graph, resume_graph
from tools.database.conversations import approval_ref, get_conversation_messages, get_unconfirmed_deliveries
from tools import db_pool
from tools.database.admins import get_admin_by_email
from tools.database.documents import (
    create_document_with_chunks,
    delete_tenant_document,
    list_tenant_documents,
    replace_document_chunks,
)
from tools.database.outbound_log import get_outbound_logs
from tools.database.proposals import (
    claim_proposal_decision,
    finalize_ticket_send_state,
    get_issue_decisions,
    get_ticket_thread_id,
    label_proposal_shadow,
    try_claim_ticket_send,
    upsert_issue_decision,
)
from services.review_service import (
    ReviewDecisionError,
    _review_language,
    enqueue_slack_review_refresh_if_message_exists,
    finalize_if_all_decided,
    submit_issue_decision,
)
from services.delivery_reconciliation import confirm_delivery, lookup_delivery, retry_delivery
from tools.database.tenants import get_tenant, update_tenant_config
# Import tenant template helpers for the intent settings API.
from tools.database.tenant_templates import list_tenant_templates, upsert_tenant_template
from tools.database.token_usage import get_tenant_billing_report, get_ticket_token_usage
from utils.auth import (
    AuthenticatedAdmin,
    create_access_token,
    get_current_admin,
    verify_password,
)
from utils.chunk_text import chunk_text
from utils.extract_text import extract_text
from utils.get_embeddings import get_embeddings

logger = logging.getLogger(__name__)

router = APIRouter()


class LoginRequest(BaseModel):
    email: str
    password: str = Field(repr=False)


class DashboardDecisionRequest(BaseModel):
    issue_id: str = "0"
    action: str
    edited_text: str | None = None
    reject_reason: str | None = None
    note: str | None = None
    review_ref: str | None = None


class ConfirmDeliveryRequest(BaseModel):
    provider_message_id: str = Field(min_length=1, max_length=320)


class RetryDeliveryRequest(BaseModel):
    lookup_id: UUID


class ShadowLabelRequest(BaseModel):
    verdict: str
    note: str | None = None


class BulkDecisionRequest(BaseModel):
    ticket_ids: list[UUID]
    action: str = "approve"


class DashboardTicketRequest(BaseModel):
    ticket_text: str = Field(min_length=1, max_length=128_000)


# One template row in an intent settings update.
class IntentTemplateUpdate(BaseModel):
    # Template kind.
    kind: str
    # Template language.
    language: str = "en"
    # Template body.
    text: str


# Admin request for reading or updating tenant intent settings.
class IntentSettingsRequest(BaseModel):
    # Optional tenant id for an explicit cross tenant check.
    tenant_id: UUID | None = None
    # Short tenant scope description.
    scope_description: str | None = None
    # Allow social auto-send switch.
    smalltalk_auto_send: bool | None = None
    # Extra tenant business words.
    extra_business_words: list[str] | None = None
    # Optional template updates.
    templates: list[IntentTemplateUpdate] | None = None


@router.post("/auth/login")
async def login_admin(payload: LoginRequest):
    """Phase 23: Tenant admin login returning a signed tenant-scoped Bearer token."""
    admin = await get_admin_by_email(payload.email)
    if not admin or not verify_password(payload.password, admin["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    tenant = await get_tenant(admin["tenant_id"])
    if not tenant or tenant["status"] != "active":
        raise HTTPException(status_code=403, detail="Workspace is unavailable.")
    token = create_access_token(admin)
    return {
        "access_token": token,
        "token_type": "bearer",
        "admin": {
            "id": str(admin["id"]),
            "email": admin["email"],
            "name": admin["name"],
            "role": admin["role"],
            "tenant_id": str(admin["tenant_id"]),
            "tenant_name": (tenant or {}).get("name", ""),
        },
    }


@router.get("/auth/me")
async def get_me(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Phase 23: Return current authenticated admin and tenant context."""
    tenant = await get_tenant(admin.tenant_id)
    return {
        "id": str(admin.admin_id),
        "email": admin.email,
        "name": admin.name,
        "role": admin.role,
        "tenant_id": str(admin.tenant_id),
        "tenant_name": (tenant or {}).get("name", ""),
    }


_URGENCY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


async def _fetch_chunks_with_docs(
    tenant_id: UUID,
    chunk_ids: list[str],
    distances: dict[str, float],
) -> list[dict]:
    if not chunk_ids:
        return []
    rows = await db_pool.fetch_all(
        """
        SELECT dc.id, dc.chunk_text, dc.chunk_index, d.title AS document_title
        FROM document_chunks dc
        LEFT JOIN documents d ON d.id = dc.document_id AND d.tenant_id = dc.tenant_id
        WHERE dc.tenant_id = %s AND dc.id = ANY(%s::uuid[])
        """,
        (tenant_id, chunk_ids),
    )
    by_id = {str(r["id"]): r for r in rows}
    ordered = []
    for cid in chunk_ids:
        row = by_id.get(str(cid))
        if row:
            ordered.append({
                "id": str(row["id"]),
                "chunk_text": row["chunk_text"],
                "chunk_index": row["chunk_index"],
                "document_title": row.get("document_title"),
                "distance": distances.get(str(cid)),
            })
    return ordered


@router.get("/dashboard/review-queue")
async def get_review_queue(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Phase 3: List pending human-review tickets (one row per ticket) with per-issue details."""
    cfg = await get_tenant_config(admin.tenant_id)
    rows = await db_pool.fetch_all(
        """
        SELECT
            p.proposal_id,
            p.ticket_id,
            p.issue_id,
            p.turn_id,
            p.turn_revision,
            p.category,
            p.urgency,
            p.draft_text,
            p.citations,
            p.grounding_status,
            p.uncovered_aspects,
            p.retrieved_chunk_ids,
            p.retrieved_distances,
            p.status,
            p.created_at,
            p.reviewer_note,
            p_extra.tool_citations,
            p_extra.would_auto_send,
            p_extra.category_autonomy,
            t.body AS ticket_body,
            t.source AS ticket_source,
            t.connector_hold_reason,
            t.gate_reasons,
            CASE WHEN t.tool_facts_turn_id IS NOT DISTINCT FROM t.active_turn_id AND
                (t.active_turn_id IS NULL OR t.tool_facts_turn_revision = (SELECT revision FROM conversation_turns WHERE id = t.active_turn_id))
                THEN t.tool_facts ELSE '[]'::jsonb END AS tool_facts,
            t.sender,
            t.subject,
            t.source_meta,
            t.external_thread_id,
            t.external_ticket_id,
            t.created_at AS ticket_created_at,
            ti.summary AS issue_summary,
            ti.intent AS issue_intent,
            ti.smalltalk_kind AS issue_smalltalk_kind,
            d.decision,
            d.edited_text,
            d.reject_reason,
            d.decided_by,
            d.decided_at
        FROM active_ticket_proposals p
        JOIN proposals p_extra ON p_extra.proposal_id = p.proposal_id AND p_extra.tenant_id = p.tenant_id
        JOIN tickets t ON t.id = p.ticket_id AND t.tenant_id = p.tenant_id
        LEFT JOIN active_ticket_issue_decisions d
          ON d.ticket_id = p.ticket_id AND d.issue_id = p.issue_id AND d.tenant_id = p.tenant_id
        LEFT JOIN (
            SELECT
                ti.ticket_id,
                COALESCE(ti.issue_id, (ROW_NUMBER() OVER (PARTITION BY ti.ticket_id ORDER BY ti.created_at, ti.id) - 1)::text) AS issue_id,
                ti.summary,
                ti.intent,
                ti.smalltalk_kind
            FROM active_ticket_issues ti
            JOIN tickets t2 ON t2.id = ti.ticket_id
            WHERE t2.tenant_id = %s
        ) ti ON ti.ticket_id = p.ticket_id AND ti.issue_id = p.issue_id
        WHERE p.tenant_id = %s
          AND p.status IN ('drafted', 'failed')
          AND (p.turn_revision IS NULL OR EXISTS (
              SELECT 1 FROM conversation_turns v WHERE v.id = p.turn_id AND v.status = 'draft_pending'
          ))
          AND NOT EXISTS (
              SELECT 1 FROM active_ticket_claims tsc
              WHERE tsc.ticket_id = p.ticket_id AND tsc.tenant_id = p.tenant_id
          )
        ORDER BY p.ticket_id, p.issue_id ASC
        """,
        (admin.tenant_id, admin.tenant_id),
    )

    now_utc = datetime.now(timezone.utc)
    tickets_map: dict[str, dict] = {}
    for row in rows:
        tid_str = str(row["ticket_id"])
        raw_ret_ids = row.get("retrieved_chunk_ids") or []
        cited_ids = [str(c) for c in (row.get("citations") or [])]
        chunk_ids = [str(c) for c in raw_ret_ids] if raw_ret_ids else cited_ids
        distances = row.get("retrieved_distances") or {}
        chunks = await _fetch_chunks_with_docs(admin.tenant_id, chunk_ids, distances)

        issue_obj = {
            "issue_id": str(row["issue_id"]),
            "proposal_id": str(row["proposal_id"]),
            "review_ref": approval_ref(row.get("turn_id"), row.get("turn_revision")),
            "category": row["category"],
            "urgency": row["urgency"],
            "summary": row.get("issue_summary"),
            # Default old rows to real_issue.
            "intent": row.get("issue_intent") or "real_issue",
            # Smalltalk kind is null for non social issues.
            "smalltalk_kind": row.get("issue_smalltalk_kind"),
            "draft_text": row.get("draft_text"),
            # Reviewer note is stored on the proposal.
            "reviewer_note": row.get("reviewer_note"),
            "grounding_status": row.get("grounding_status"),
            "status": row.get("status"),
            "citations": cited_ids,
            "tool_citations": row.get("tool_citations") or [],
            "gate_passed": bool(row.get("would_auto_send") and row.get("category_autonomy") == "suggest"),
            "uncovered_aspects": normalize_uncovered_aspects(row.get("uncovered_aspects")),
            "retrieved_chunks": chunks,
            "decision": row.get("decision"),
            "edited_text": row.get("edited_text"),
            "reject_reason": row.get("reject_reason"),
            "decided_by": row.get("decided_by"),
            "decided_at": row.get("decided_at"),
        }

        if tid_str not in tickets_map:
            t_created = row.get("ticket_created_at") or row.get("created_at")
            source_meta = row.get("source_meta") or {}
            tickets_map[tid_str] = {
                "ticket_id": tid_str,
                "ticket_body": row["ticket_body"],
                "ticket_source": row.get("ticket_source"),
                "connector_hold_reason": row.get("connector_hold_reason"),
                "gate_reasons": row.get("gate_reasons") or [],
                "tool_facts": row.get("tool_facts") or [],
                "sender": row.get("sender"),
                "subject": row.get("subject"),
                "source_meta": source_meta,
                "channel_name": source_meta.get("channel_name"),
                "external_thread_id": row.get("external_thread_id"),
                "external_ticket_id": row.get("external_ticket_id"),
                "created_at": t_created,
                "threshold": cfg.auto_send_max_distance,
                "issues": [],
            }
        tickets_map[tid_str]["issues"].append(issue_obj)

    items = []
    for ticket in tickets_map.values():
        issues = ticket["issues"]
        decided_count = sum(1 for i in issues if i["decision"] in ("approved", "rejected"))
        created_dt = ticket["created_at"]
        if isinstance(created_dt, datetime):
            dt_aware = created_dt if created_dt.tzinfo else created_dt.replace(tzinfo=timezone.utc)
            age_min = (now_utc - dt_aware).total_seconds() / 60.0
        else:
            age_min = 0.0
        sla_breached = age_min >= 60.0 and decided_count < len(issues)
        ticket["sla_breached"] = sla_breached
        ticket["decided_count"] = decided_count
        ticket["total_issues"] = len(issues)
        best_urgency = min((_URGENCY_RANK.get(str(i["urgency"]).lower(), 9) for i in issues), default=9)
        ticket["_sort_key"] = (
            0 if sla_breached else 1,
            best_urgency,
            created_dt.isoformat() if isinstance(created_dt, datetime) else str(created_dt),
        )
        items.append(ticket)

    items.sort(key=lambda t: t["_sort_key"])
    for t in items:
        t.pop("_sort_key", None)

    return {"items": items}


@router.get("/dashboard/review-queue/{ticket_id}/preview")
async def preview_review_reply(
    ticket_id: UUID,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Return the assembled reply preview from current per-issue decisions."""
    proposals = await db_pool.fetch_all(
        """
        SELECT p.issue_id, p.category, p.draft_text, p.grounding_status, p.reviewer_note,
               ti.summary, ti.intent, ti.smalltalk_kind
        FROM active_ticket_proposals p
        LEFT JOIN (
            SELECT
                ti.ticket_id,
                COALESCE(ti.issue_id, (ROW_NUMBER() OVER (PARTITION BY ti.ticket_id ORDER BY ti.created_at, ti.id) - 1)::text) AS issue_id,
                ti.summary,
                ti.intent,
                ti.smalltalk_kind
            FROM active_ticket_issues ti
            JOIN tickets t2 ON t2.id = ti.ticket_id
            WHERE t2.tenant_id = %s
        ) ti ON ti.ticket_id = p.ticket_id AND ti.issue_id = p.issue_id
        WHERE p.ticket_id = %s AND p.tenant_id = %s
        ORDER BY p.issue_id ASC
        """,
        (admin.tenant_id, ticket_id, admin.tenant_id),
    )
    if not proposals:
        raise HTTPException(status_code=404, detail="Ticket proposals not found for your tenant.")

    decisions = await get_issue_decisions(ticket_id, admin.tenant_id)
    cfg = await get_tenant_config(admin.tenant_id)
    proposals_by_issue = {str(p["issue_id"]): p for p in proposals}
    try:
        language = await _review_language(ticket_id, admin.tenant_id)
    except ReviewDecisionError:
        language = "en"
    violations = []
    final_message, target_status = assemble_ticket_reply(
        issues=proposals,
        proposals_by_issue=proposals_by_issue,
        decisions_by_issue=decisions,
        tenant_config=cfg.model_dump(),
        language=language, violations=violations,
    )
    return {
        "ticket_id": str(ticket_id),
        "final_message": final_message,
        "ticket_status": target_status,
        "decided_count": len(decisions),
        "total_issues": len(proposals),
        "all_decided": len(decisions) >= len(proposals),
        "style_violations": violations,
    }


@router.post("/dashboard/review-queue/{ticket_id}/decide")
async def decide_review_item(
    request: Request,
    ticket_id: UUID,
    body: DashboardDecisionRequest,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Record per-issue decision using the shared service; finalize when every issue is decided."""
    decided_by = f"admin:{admin.email}"
    reason = body.reject_reason or body.note or ""
    try:
        decision_result = await submit_issue_decision(
            ticket_id=ticket_id,
            issue_id=str(body.issue_id),
            tenant_id=admin.tenant_id,
            action=body.action,
            decided_by=decided_by,
            edited_text=body.edited_text,
            reject_reason=reason,
            **({"review_ref": body.review_ref} if body.review_ref else {}),
        )
        if not decision_result["all_decided"]:
            await enqueue_slack_review_refresh_if_message_exists(ticket_id, admin.tenant_id)
            return decision_result

        finalize_result = await finalize_if_all_decided(
            ticket_id=ticket_id,
            tenant_id=admin.tenant_id,
            graph=request.app.state.graph,
            decided_by=decided_by,
            idempotent=False,
        )
        await enqueue_slack_review_refresh_if_message_exists(ticket_id, admin.tenant_id)
        return {
            "ok": True,
            "ticket_id": str(ticket_id),
            "issue_id": str(body.issue_id),
            "status": decision_result["status"],
            "all_decided": True,
            "decided_count": finalize_result.get("decided_count", decision_result["decided_count"]),
            "total_issues": finalize_result.get("total_issues", decision_result["total_issues"]),
            "ticket_status": finalize_result.get("ticket_status"),
            "final_message": finalize_result.get("final_message"),
            "resumed": bool(finalize_result.get("resumed")),
            "sent": bool(finalize_result.get("sent")),
            "outbound_blocked": finalize_result.get("outbound_blocked"),
        }
    except ReviewDecisionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/dashboard/tickets")
async def list_dashboard_tickets(
    limit: int = 25,
    status: str | None = None,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Phase 24: List recent tickets for the authenticated admin's tenant."""
    if status == "needs_human_reply":
        rows = await db_pool.fetch_all(
            """
            SELECT id, body, category, urgency, status, source, sender, subject, last_error, created_at
            FROM tickets
            WHERE tenant_id = %s
              AND status IN ('needs_human_reply', 'partially_resolved', 'failed', 'send_failed', 'held_connector')
            ORDER BY created_at DESC
            LIMIT %s
            """,
            (admin.tenant_id, limit),
        )
    elif status == "ignored":
        rows = await db_pool.fetch_all(
            """SELECT id, body, category, urgency, status, source, sender, subject, last_error, created_at
               FROM tickets WHERE tenant_id = %s AND status IN ('ignored', 'ignored_spam')
               ORDER BY created_at DESC LIMIT %s""",
            (admin.tenant_id, limit),
        )
    elif status:
        rows = await db_pool.fetch_all(
            """
            SELECT id, body, category, urgency, status, source, sender, subject, last_error, created_at
            FROM tickets
            WHERE tenant_id = %s AND status = %s
            ORDER BY created_at DESC
            LIMIT %s
            """,
            (admin.tenant_id, status, limit),
        )
    else:
        rows = await db_pool.fetch_all(
            """
            SELECT id, body, category, urgency, status, source, sender, subject, last_error, created_at
            FROM tickets
            WHERE tenant_id = %s AND status NOT IN ('ignored', 'ignored_spam')
            ORDER BY created_at DESC
            LIMIT %s
            """,
            (admin.tenant_id, limit),
        )
    return {"tickets": rows}


@router.post("/dashboard/tickets")
async def submit_dashboard_ticket(
    request: Request,
    payload: DashboardTicketRequest,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Phase 24: Submit a ticket scoped strictly to admin.tenant_id."""
    import uuid

    result = await execute_graph(
        graph=request.app.state.graph,
        ticket_text=payload.ticket_text,
        tenant_id=admin.tenant_id,
        thread_id=str(uuid.uuid4()),
    )
    return {
        "ticket_id": str(result.get("ticket_id", "")),
        "gate_decision": result.get("gate_decision"),
        "issues": result.get("issues"),
    }


@router.get("/dashboard/documents")
async def get_dashboard_documents(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Phase 25: List knowledge base documents for the authenticated admin's tenant."""
    docs = await list_tenant_documents(admin.tenant_id)
    return {"documents": docs}


async def _extract_and_embed(file: UploadFile) -> tuple[str, list[tuple[str, list[float], int]]]:
    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    content_hash = hashlib.sha256(file_bytes).hexdigest()
    text = extract_text(file_bytes, file.filename or "doc.txt")
    chunks = chunk_text(text)
    if not chunks:
        raise HTTPException(status_code=400, detail="No meaningful text chunks extracted from file.")

    embedded: list[tuple[str, list[float], int]] = []
    for idx, ch in enumerate(chunks):
        emb = await get_embeddings(ch["text"])
        embedded.append((ch["text"], emb, idx))
    return content_hash, embedded


@router.post("/dashboard/documents")
async def upload_dashboard_document(
    file: UploadFile,
    title: str = Form(...),
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Phase 25: Upload and embed a new knowledge base document for admin.tenant_id."""
    content_hash, embedded = await _extract_and_embed(file)
    existing = await db_pool.fetch_one(
        "SELECT id FROM documents WHERE tenant_id = %s AND content_hash = %s",
        (admin.tenant_id, content_hash),
    )
    if existing:
        raise HTTPException(status_code=409, detail="Document with identical content already exists.")

    source = f"dashboard/{admin.tenant_id}/{file.filename}"
    doc_id = await create_document_with_chunks(admin.tenant_id, title, source, content_hash, embedded)
    return {"document_id": str(doc_id), "chunks_created": len(embedded)}


@router.put("/dashboard/documents/{doc_id}")
async def update_dashboard_document(
    doc_id: UUID,
    file: UploadFile,
    title: str = Form(...),
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """
    Phase 25 & 28: Replace document content, purge all old chunks, re-embed new chunks,
    and run a regression eval against the updated KB.
    """
    content_hash, embedded = await _extract_and_embed(file)
    source = f"dashboard/{admin.tenant_id}/{file.filename}"
    updated = await replace_document_chunks(admin.tenant_id, doc_id, title, source, content_hash, embedded)
    if not updated:
        raise HTTPException(status_code=404, detail="Document not found for your tenant.")

    cfg = await get_tenant_config(admin.tenant_id)
    eval_result = await run_tenant_regression_eval(admin.tenant_id, cfg, trigger_type="doc_update")
    return {"document_id": str(doc_id), "chunks_created": len(embedded), "eval_run": eval_result}


@router.delete("/dashboard/documents/{doc_id}")
async def delete_dashboard_document(
    doc_id: UUID,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Phase 25 & 28: Delete a document and all its chunks for admin.tenant_id."""
    deleted = await delete_tenant_document(admin.tenant_id, doc_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found for your tenant.")

    cfg = await get_tenant_config(admin.tenant_id)
    eval_result = await run_tenant_regression_eval(admin.tenant_id, cfg, trigger_type="doc_delete")
    return {"deleted": True, "document_id": str(doc_id), "eval_run": eval_result}


@router.get("/dashboard/config")
async def get_dashboard_config(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Phase 26: Get per-tenant config."""
    cfg = await get_tenant_config(admin.tenant_id)
    return cfg.model_dump()


@router.get("/dashboard/intent-settings")
async def get_intent_settings(
    tenant_id: UUID | None = None,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Read tenant intent settings and templates for the authenticated tenant."""
    # Reject a cross tenant query.
    if tenant_id is not None and tenant_id != admin.tenant_id:
        # Return a clear forbidden error.
        raise HTTPException(status_code=403, detail="Cross-tenant access denied.")
    # Load the tenant config.
    cfg = await get_tenant_config(admin.tenant_id)
    # Load tenant scoped templates.
    templates = await list_tenant_templates(admin.tenant_id)
    # Return the intent fields and templates.
    return {
        "tenant_id": str(admin.tenant_id),
        "scope_description": cfg.scope_description,
        "smalltalk_auto_send": cfg.smalltalk_auto_send,
        "extra_business_words": cfg.extra_business_words,
        "templates": templates,
    }


@router.put("/dashboard/intent-settings")
async def update_intent_settings(
    payload: IntentSettingsRequest,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Update tenant intent settings and templates for the authenticated tenant only."""
    # Reject a cross tenant payload.
    if payload.tenant_id is not None and payload.tenant_id != admin.tenant_id:
        # Return a clear forbidden error.
        raise HTTPException(status_code=403, detail="Cross-tenant access denied.")
    # Read only provided fields.
    fields = payload.model_dump(exclude_unset=True)
    # Remove the tenant id before saving config.
    fields.pop("tenant_id", None)
    # Remove templates from the config patch.
    templates = fields.pop("templates", None)
    # Save config keys when any were provided.
    if fields:
        # Merge into tenant config JSONB.
        await update_tenant_config(admin.tenant_id, fields)
    # Save each template update.
    for template in templates or []:
        # Catch invalid kinds.
        try:
            # Upsert one template for this tenant.
            await upsert_tenant_template(
                admin.tenant_id,
                template["kind"],
                template["text"],
                template.get("language") or "en",
            )
        # Convert validation errors to 400.
        except ValueError as exc:
            # Return a clear error.
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Reload the saved config.
    cfg = await get_tenant_config(admin.tenant_id)
    # Reload templates.
    saved_templates = await list_tenant_templates(admin.tenant_id)
    # Return the saved state.
    return {
        "tenant_id": str(admin.tenant_id),
        "scope_description": cfg.scope_description,
        "smalltalk_auto_send": cfg.smalltalk_auto_send,
        "extra_business_words": cfg.extra_business_words,
        "templates": saved_templates,
    }


@router.put("/dashboard/config")
async def update_dashboard_config(
    payload: TenantConfig,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
    x_promotion_confirmation: str | None = Header(default=None),
):
    """
    Phase 26 & 28: Run automated regression eval against candidate config before
    applying it live; blocks with 422 if quality regresses.
    """
    from connectors.shadow_report import validate_promotion
    existing = await get_tenant(admin.tenant_id)
    await validate_promotion(admin.tenant_id, (existing or {}).get("config") or {}, payload.model_dump(), x_promotion_confirmation)
    eval_result = await run_tenant_regression_eval(admin.tenant_id, payload, trigger_type="config_update")
    if not eval_result["passed"]:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Config update blocked by automated regression eval.",
                "eval_run": eval_result,
            },
        )

    await update_tenant_config(admin.tenant_id, payload.model_dump())
    return {"config": payload.model_dump(), "eval_run": eval_result}


@router.get("/dashboard/shadow-report")
async def get_shadow_report(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    from connectors.shadow_report import shadow_report
    return await shadow_report(admin.tenant_id)


@router.get("/dashboard/usage")
async def get_dashboard_usage(
    start_date: str | None = None,
    end_date: str | None = None,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Phase 27: Billing-ready usage report for admin.tenant_id."""
    return await get_tenant_billing_report(admin.tenant_id, start_date=start_date, end_date=end_date)


@router.get("/dashboard/evals")
async def get_dashboard_evals(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Phase 28: List recent automated eval regression runs for admin.tenant_id."""
    return {"eval_runs": await list_eval_runs(admin.tenant_id)}


@router.get("/dashboard/tickets/{ticket_id}")
async def get_dashboard_ticket_detail(
    ticket_id: UUID,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Return full tenant-scoped details for a single ticket."""
    ticket = await db_pool.fetch_one(
        """
        SELECT t.id, t.tenant_id, t.body, t.category, t.urgency, t.status, t.source, t.external_id,
               t.thread_ref, t.thread_id, t.sender, t.subject, t.intake_safety, t.created_at, t.last_error,
               t.previous_ticket_id, t.customer_id, t.identity_level, t.identity_reason,
               t.connector_hold_reason, t.order_snapshot, t.crm_context, t.gate_reasons,
               CASE WHEN t.tool_facts_turn_id IS NOT DISTINCT FROM t.active_turn_id AND
                 (t.active_turn_id IS NULL OR t.tool_facts_turn_revision = v.revision)
                 THEN t.tool_facts ELSE '[]'::jsonb END AS tool_facts,
               v.status AS turn_status, v.pending_question
        FROM tickets t LEFT JOIN conversation_turns v ON v.ticket_id = t.id AND v.id = t.active_turn_id
        WHERE t.id = %s AND t.tenant_id = %s
        """,
        (ticket_id, admin.tenant_id),
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    issues = await db_pool.fetch_all(
        """
        SELECT ti.category, ti.urgency, ti.summary, ti.intent, ti.smalltalk_kind
        FROM active_ticket_issues ti
        JOIN tickets t ON t.id = ti.ticket_id
        WHERE ti.ticket_id = %s AND t.tenant_id = %s
        """,
        (ticket_id, admin.tenant_id),
    )
    proposals = await db_pool.fetch_all(
        """
        SELECT proposal_id, issue_id, category, urgency, draft_text, citations,
               grounding_status, uncovered_aspects, status, decided_by, decided_at,
               reviewer_note
        FROM active_ticket_proposals
        WHERE ticket_id = %s AND tenant_id = %s
        ORDER BY issue_id ASC
        """,
        (ticket_id, admin.tenant_id),
    )
    normalized_proposals = [
        {**p, "uncovered_aspects": normalize_uncovered_aspects(p.get("uncovered_aspects"))}
        for p in proposals
    ]
    outbound = await get_outbound_logs(ticket_id, admin.tenant_id)
    tokens = await get_ticket_token_usage(ticket_id, admin.tenant_id)
    return {
        "ticket": ticket,
        "issues": issues,
        "proposals": normalized_proposals,
        "outbound_log": outbound,
        "token_usage": tokens,
        "transcript": await get_conversation_messages(ticket_id, admin.tenant_id),
        "unconfirmed_deliveries": await get_unconfirmed_deliveries(ticket_id, admin.tenant_id),
    }


@router.get("/dashboard/tickets/{ticket_id}/messages")
async def list_dashboard_ticket_messages(
    ticket_id: UUID, before: UUID | None = None, admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    owner = await db_pool.fetch_one(
        "SELECT id FROM tickets WHERE id = %s AND tenant_id = %s", (ticket_id, admin.tenant_id),
    )
    if not owner:
        raise HTTPException(status_code=404, detail="Ticket not found.")
    return await get_conversation_messages(ticket_id, admin.tenant_id, before)


@router.post("/dashboard/tickets/{ticket_id}/mark-handled")
async def mark_dashboard_ticket_handled(
    ticket_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    row = await db_pool.fetch_one(
        """WITH handled AS (
            UPDATE tickets SET status = 'resolved', resolved_at = clock_timestamp(),
                intake_safety = intake_safety || jsonb_build_object('handled_at', now(), 'handled_by', %s::text)
            WHERE id = %s AND tenant_id = %s AND status IN ('needs_human_reply', 'send_failed')
                AND (intake_safety->>'disposition' = 'manual_review' OR intake_safety ? 'send_reasons')
            RETURNING id, tenant_id, crm_context, intake_safety
        ), queued AS (
            INSERT INTO jobs (tenant_id, job_type, idempotency_key, payload, status, max_attempts)
            SELECT tenant_id, 'crm_note', 'crm-note:' || id::text || ':' || (crm_context->>'connector_id'),
                jsonb_build_object('ticket_id', id, 'outcome', CASE WHEN intake_safety->'reasons' ? 'escalation_keyword' THEN 'escalated' ELSE 'human-approved' END, 'connector_id', crm_context->>'connector_id', 'connector_generation', crm_context->'connector_generation', 'contact_id', crm_context->>'contact_id'), 'pending', 3 FROM handled
            WHERE crm_context->>'connector_id' IS NOT NULL AND crm_context->>'contact_id' IS NOT NULL
            ON CONFLICT (tenant_id, idempotency_key) DO NOTHING RETURNING id
        ) SELECT id FROM handled""",
        (str(admin.email), ticket_id, admin.tenant_id),
    )
    if not row:
        raise HTTPException(status_code=404, detail="No ticket awaiting manual handling.")
    return {"ok": True}


@router.post("/dashboard/tickets/{ticket_id}/turns/{turn_id}/lookup-delivery")
async def lookup_dashboard_delivery(
    ticket_id: UUID, turn_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    evidence = await lookup_delivery(ticket_id, admin.tenant_id, turn_id)
    if evidence is None:
        raise HTTPException(status_code=404, detail="Unconfirmed delivery not found.")
    return evidence


@router.post("/dashboard/tickets/{ticket_id}/turns/{turn_id}/confirm-delivery")
async def confirm_dashboard_delivery(
    ticket_id: UUID, turn_id: UUID, body: ConfirmDeliveryRequest,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    if not await confirm_delivery(ticket_id, admin.tenant_id, turn_id, body.provider_message_id, str(admin.email)):
        raise HTTPException(status_code=409, detail="The provider result is unavailable or has changed. Look it up again.")
    return {"ok": True}


@router.post("/dashboard/tickets/{ticket_id}/turns/{turn_id}/retry-delivery")
async def retry_dashboard_delivery(
    ticket_id: UUID, turn_id: UUID, body: RetryDeliveryRequest,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    return await retry_delivery(ticket_id, admin.tenant_id, turn_id, str(body.lookup_id), str(admin.email))


@router.get("/dashboard/integrations")
async def list_dashboard_integrations(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """List connected channel integrations for admin.tenant_id without exposing tokens."""
    rows = await db_pool.fetch_all(
        """
        SELECT id, provider, status, external_account_id, external_name,
               scopes, last_synced_at, last_error, updated_at
        FROM integrations
        WHERE tenant_id = %s
        ORDER BY provider ASC, updated_at DESC
        """,
        (admin.tenant_id,),
    )
    return {"integrations": rows}


@router.get("/dashboard/team")
async def list_dashboard_team(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """List tenant admins for admin.tenant_id without exposing password hashes."""
    rows = await db_pool.fetch_all(
        """
        SELECT id, email, name, role, created_at
        FROM tenant_admins
        WHERE tenant_id = %s
        ORDER BY created_at ASC
        """,
        (admin.tenant_id,),
    )
    return {"members": rows}


@router.get("/dashboard/shadow-report")
async def get_shadow_report(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Return Shadow Mode counts and human-labeled wrong drafts scoped to admin.tenant_id."""
    counts = await db_pool.fetch_one(
        """
        SELECT
            COUNT(*) FILTER (WHERE would_auto_send IS TRUE)::bigint AS would_auto_send_count,
            COUNT(*) FILTER (WHERE would_auto_send IS NOT TRUE)::bigint AS would_hold_count,
            COUNT(*) FILTER (WHERE shadow_verdict = 'correct')::bigint AS labeled_correct,
            COUNT(*) FILTER (WHERE shadow_verdict = 'wrong')::bigint AS labeled_wrong
        FROM proposals
        WHERE tenant_id = %s
        """,
        (admin.tenant_id,),
    )
    wrong_drafts = await db_pool.fetch_all(
        """
        SELECT p.proposal_id, p.ticket_id, p.category, p.draft_text, p.citations,
               p.shadow_note, p.created_at, t.body AS ticket_body
        FROM proposals p
        JOIN tickets t ON t.id = p.ticket_id AND t.tenant_id = p.tenant_id
        WHERE p.tenant_id = %s AND p.shadow_verdict = 'wrong'
        ORDER BY p.created_at DESC
        LIMIT 50
        """,
        (admin.tenant_id,),
    )
    return {
        **(counts or {"would_auto_send_count": 0, "would_hold_count": 0, "labeled_correct": 0, "labeled_wrong": 0}),
        "wrong_drafts": wrong_drafts,
    }


@router.post("/dashboard/shadow-report/{proposal_id}/label")
async def label_shadow_proposal(
    proposal_id: UUID,
    body: ShadowLabelRequest,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Label a proposal as 'correct' or 'wrong' during Shadow Mode."""
    if body.verdict not in {"correct", "wrong"}:
        raise HTTPException(status_code=400, detail="verdict must be 'correct' or 'wrong'.")
    ok = await label_proposal_shadow(proposal_id, admin.tenant_id, body.verdict, note=body.note)
    if not ok:
        raise HTTPException(status_code=404, detail="Proposal not found for your tenant.")
    return {"ok": True, "proposal_id": str(proposal_id), "verdict": body.verdict}


@router.post("/dashboard/review-queue/bulk-decide")
async def bulk_decide_review_items(
    request: Request,
    body: BulkDecisionRequest,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Approve or reject multiple grounded review-queue items atomically."""
    if body.action not in {"approve", "reject"}:
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'.")
    new_status = "approved" if body.action == "approve" else "rejected"
    decided_by = f"admin:{admin.email}"
    decided: list[str] = []
    skipped: list[str] = []

    for tid in body.ticket_ids:
        if body.action == "approve":
            grounded_row = await db_pool.fetch_one(
                """
                SELECT proposal_id
                FROM proposals
                WHERE ticket_id = %s AND tenant_id = %s AND status = 'drafted' AND grounding_status = 'grounded'
                LIMIT 1
                """,
                (tid, admin.tenant_id),
            )
            if not grounded_row:
                skipped.append(str(tid))
                continue

        claimed = await claim_proposal_decision(tid, admin.tenant_id, new_status, decided_by=decided_by)
        if not claimed:
            skipped.append(str(tid))
            continue

        thread_id = await get_ticket_thread_id(tid, admin.tenant_id)
        if thread_id:
            await resume_graph(request.app.state.graph, thread_id, body.action, decided_by)
        decided.append(str(tid))

    return {"ok": True, "decided": decided, "skipped": skipped}


@router.get("/dashboard/knowledge-gaps")
async def get_knowledge_gaps(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Report uncovered/partial ticket topics and stale docs cited in rejected/edited drafts."""
    gaps = await db_pool.fetch_all(
        """
        SELECT
            p.category,
            COUNT(*)::bigint AS gap_count,
            ARRAY_AGG(LEFT(t.body, 160) ORDER BY p.created_at DESC) AS examples
        FROM proposals p
        JOIN tickets t ON t.id = p.ticket_id AND t.tenant_id = p.tenant_id
        WHERE p.tenant_id = %s
          AND p.grounding_status IN ('insufficient_evidence', 'partial')
        GROUP BY p.category
        ORDER BY gap_count DESC
        """,
        (admin.tenant_id,),
    )
    for g in gaps:
        g["examples"] = (g.get("examples") or [])[:5]

    stale_docs = await db_pool.fetch_all(
        """
        SELECT
            d.id AS document_id,
            d.title,
            COUNT(DISTINCT p.proposal_id)::bigint AS issue_count
        FROM proposals p
        CROSS JOIN LATERAL jsonb_array_elements_text(
            CASE WHEN jsonb_typeof(p.citations) = 'array' THEN p.citations ELSE '[]'::jsonb END
        ) AS cited(chunk_id_text)
        JOIN document_chunks dc
          ON dc.id::text = cited.chunk_id_text AND dc.tenant_id = p.tenant_id
        JOIN documents d
          ON d.id = dc.document_id AND d.tenant_id = p.tenant_id
        WHERE p.tenant_id = %s
          AND (p.status = 'rejected' OR p.was_edited IS TRUE)
        GROUP BY d.id, d.title
        ORDER BY issue_count DESC
        LIMIT 20
        """,
        (admin.tenant_id,),
    )
    return {"gaps": gaps, "stale_docs": stale_docs}


@router.post("/dashboard/documents/bulk")
async def bulk_upload_documents(
    files: list[UploadFile],
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Upload and embed multiple knowledge base documents at once for admin.tenant_id."""
    created: list[dict] = []
    skipped: list[str] = []
    errors: list[dict] = []

    for f in files:
        fname = f.filename or "doc.txt"
        try:
            content_hash, embedded = await _extract_and_embed(f)
            existing = await db_pool.fetch_one(
                "SELECT id FROM documents WHERE tenant_id = %s AND content_hash = %s",
                (admin.tenant_id, content_hash),
            )
            if existing:
                skipped.append(fname)
                continue
            title = fname.rsplit(".", 1)[0]
            source = f"dashboard/{admin.tenant_id}/{fname}"
            doc_id = await create_document_with_chunks(admin.tenant_id, title, source, content_hash, embedded)
            created.append({"filename": fname, "document_id": str(doc_id), "chunks_created": len(embedded)})
        except Exception as exc:
            errors.append({"filename": fname, "error": str(exc)})

    return {"created": created, "skipped": skipped, "errors": errors}


@router.delete("/dashboard/tickets/{ticket_id}")
async def delete_dashboard_ticket(
    ticket_id: UUID,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """GDPR/retention delete for a single ticket strictly scoped to admin.tenant_id."""
    row = await db_pool.fetch_one(
        "SELECT id, thread_id FROM tickets WHERE id = %s AND tenant_id = %s",
        (ticket_id, admin.tenant_id),
    )
    if not row:
        raise HTTPException(status_code=404, detail="Ticket not found for your tenant.")

    # Checkpoints also contain the bounded context used to draft this ticket.
    turns = await db_pool.fetch_all("SELECT checkpoint_thread_id FROM conversation_turns WHERE ticket_id = %s", (ticket_id,))
    threads = {str(value) for value in [row.get("thread_id"), *(turn.get("checkpoint_thread_id") for turn in turns)] if value}
    for thread in threads:
        shared = await db_pool.fetch_one("""SELECT 1 FROM tickets t WHERE t.id <> %s AND t.thread_id = %s
            UNION ALL SELECT 1 FROM conversation_turns v WHERE v.ticket_id <> %s AND v.checkpoint_thread_id = %s LIMIT 1""",
            (ticket_id, thread, ticket_id, thread))
        if shared:
            raise HTTPException(status_code=409, detail="Ticket checkpoint is shared; operator cleanup required.")
    if threads and db_pool.checkpointer is None:
        raise HTTPException(status_code=503, detail="Ticket checkpoint deletion unavailable.")
    for thread in threads:
        await db_pool.checkpointer.adelete_thread(thread)
    await db_pool.execute("DELETE FROM jobs WHERE tenant_id = %s AND payload->>'ticket_id' = %s AND job_type IN ('crm_note', 'connector_recover') AND status <> 'processing'", (admin.tenant_id, str(ticket_id)))
    await db_pool.execute("DELETE FROM dead_letter_jobs WHERE tenant_id = %s AND payload->>'ticket_id' = %s AND job_type IN ('crm_note', 'connector_recover')", (admin.tenant_id, str(ticket_id)))

    await db_pool.execute(
        "DELETE FROM outbound_log WHERE ticket_id = %s AND ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)",
        (ticket_id, admin.tenant_id),
    )
    await db_pool.execute(
        "DELETE FROM token_usage_log WHERE ticket_id = %s AND tenant_id = %s",
        (ticket_id, admin.tenant_id),
    )
    await db_pool.execute(
        "DELETE FROM proposals WHERE ticket_id = %s AND tenant_id = %s",
        (ticket_id, admin.tenant_id),
    )
    await db_pool.execute(
        "DELETE FROM ticket_issues WHERE ticket_id = %s AND ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)",
        (ticket_id, admin.tenant_id),
    )
    await db_pool.execute(
        "DELETE FROM tickets WHERE id = %s AND tenant_id = %s",
        (ticket_id, admin.tenant_id),
    )
    return {"deleted": True, "ticket_id": str(ticket_id)}
