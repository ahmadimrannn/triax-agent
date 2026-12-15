import hashlib
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

from config.tenant_config import TenantConfig, get_tenant_config
from evals.regression import list_eval_runs, run_tenant_regression_eval
from graph.gate import normalize_uncovered_aspects
from graph.graph_executor import execute_graph, resume_graph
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
    get_ticket_thread_id,
    label_proposal_shadow,
)
from tools.database.tenants import get_tenant, update_tenant_config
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
    password: str


class DashboardDecisionRequest(BaseModel):
    action: str
    edited_text: str | None = None
    note: str | None = None


class ShadowLabelRequest(BaseModel):
    verdict: str
    note: str | None = None


class BulkDecisionRequest(BaseModel):
    ticket_ids: list[UUID]
    action: str = "approve"


class DashboardTicketRequest(BaseModel):
    ticket_text: str


@router.post("/auth/login")
async def login_admin(payload: LoginRequest):
    """Phase 23: Tenant admin login returning a signed tenant-scoped Bearer token."""
    admin = await get_admin_by_email(payload.email)
    if not admin or not verify_password(payload.password, admin["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    tenant = await get_tenant(admin["tenant_id"])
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


@router.get("/dashboard/review-queue")
async def get_review_queue(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Phase 24: List pending human-review proposals scoped exclusively to admin.tenant_id."""
    rows = await db_pool.fetch_all(
        """
        SELECT
            p.proposal_id,
            p.ticket_id,
            p.issue_id,
            p.category,
            p.urgency,
            p.draft_text,
            p.citations,
            p.grounding_status,
            p.uncovered_aspects,
            p.status,
            p.created_at,
            t.body AS ticket_body,
            t.source AS ticket_source,
            ti.summary AS issue_summary
        FROM proposals p
        JOIN tickets t ON t.id = p.ticket_id AND t.tenant_id = p.tenant_id
        LEFT JOIN (
            SELECT
                ti.ticket_id,
                (ROW_NUMBER() OVER (PARTITION BY ti.ticket_id ORDER BY ti.created_at ASC, ti.id ASC) - 1)::text AS issue_id,
                ti.summary
            FROM ticket_issues ti
            JOIN tickets t2 ON t2.id = ti.ticket_id
            WHERE t2.tenant_id = %s
        ) ti ON ti.ticket_id = p.ticket_id AND ti.issue_id = p.issue_id
        WHERE p.tenant_id = %s
          AND p.status = 'drafted'
        ORDER BY p.created_at DESC
        """,
        (admin.tenant_id, admin.tenant_id),
    )

    items = []
    for row in rows:
        cited_ids = row.get("citations") or []
        chunks = []
        if cited_ids:
            chunks = await db_pool.fetch_all(
                """
                SELECT id, chunk_text
                FROM document_chunks
                WHERE tenant_id = %s AND id = ANY(%s::uuid[])
                """,
                (admin.tenant_id, cited_ids),
            )
        items.append({
            **row,
            "uncovered_aspects": normalize_uncovered_aspects(row.get("uncovered_aspects")),
            "retrieved_chunks": chunks,
        })

    return {"items": items}


@router.post("/dashboard/review-queue/{ticket_id}/decide")
async def decide_review_item(
    request: Request,
    ticket_id: UUID,
    body: DashboardDecisionRequest,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Phase 24: Approve or reject a pending proposal as the authenticated tenant admin."""
    if body.action not in {"approve", "reject"}:
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'.")

    new_status = "approved" if body.action == "approve" else "rejected"
    decided_by = f"admin:{admin.email}"
    claimed = await claim_proposal_decision(
        ticket_id,
        admin.tenant_id,
        new_status,
        decided_by=decided_by,
        note=body.note,
        edited_text=body.edited_text if body.action == "approve" else None,
    )
    if not claimed:
        raise HTTPException(status_code=404, detail="Pending proposal not found for your tenant.")

    thread_id = await get_ticket_thread_id(ticket_id, admin.tenant_id)
    resumed = None
    if thread_id:
        resumed = await resume_graph(
            request.app.state.graph,
            thread_id,
            body.action,
            decided_by,
            edited_text=body.edited_text if body.action == "approve" else None,
        )

    return {"ok": True, "ticket_id": str(ticket_id), "status": new_status, "resumed": bool(resumed)}


@router.get("/dashboard/tickets")
async def list_dashboard_tickets(
    limit: int = 25,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Phase 24: List recent tickets for the authenticated admin's tenant."""
    rows = await db_pool.fetch_all(
        """
        SELECT id, body, category, urgency, status, source, created_at
        FROM tickets
        WHERE tenant_id = %s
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


@router.put("/dashboard/config")
async def update_dashboard_config(
    payload: TenantConfig,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """
    Phase 26 & 28: Run automated regression eval against candidate config before
    applying it live; blocks with 422 if quality regresses.
    """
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
        SELECT id, tenant_id, body, category, urgency, status, source, external_id, thread_ref, thread_id, created_at
        FROM tickets
        WHERE id = %s AND tenant_id = %s
        """,
        (ticket_id, admin.tenant_id),
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    issues = await db_pool.fetch_all(
        """
        SELECT ti.category, ti.urgency, ti.summary
        FROM ticket_issues ti
        JOIN tickets t ON t.id = ti.ticket_id
        WHERE ti.ticket_id = %s AND t.tenant_id = %s
        """,
        (ticket_id, admin.tenant_id),
    )
    proposals = await db_pool.fetch_all(
        """
        SELECT proposal_id, issue_id, category, urgency, draft_text, citations,
               grounding_status, uncovered_aspects, status, decided_by, decided_at
        FROM proposals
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
    }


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
        "SELECT id FROM tickets WHERE id = %s AND tenant_id = %s",
        (ticket_id, admin.tenant_id),
    )
    if not row:
        raise HTTPException(status_code=404, detail="Ticket not found for your tenant.")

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
