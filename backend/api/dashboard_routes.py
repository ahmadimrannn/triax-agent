import hashlib
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

from config.tenant_config import TenantConfig, get_tenant_config
from evals.regression import list_eval_runs, run_tenant_regression_eval
from graph.graph_executor import execute_graph, resume_graph
from tools import db_pool
from tools.database.admins import get_admin_by_email
from tools.database.documents import (
    create_document_with_chunks,
    delete_tenant_document,
    list_tenant_documents,
    replace_document_chunks,
)
from tools.database.proposals import claim_proposal_decision, get_ticket_thread_id
from tools.database.tenants import get_tenant, update_tenant_config
from tools.database.token_usage import get_tenant_billing_report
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
        LEFT JOIN ticket_issues ti ON ti.ticket_id = p.ticket_id
        WHERE p.tenant_id = %s
          AND p.status = 'drafted'
        ORDER BY p.created_at DESC
        """,
        (admin.tenant_id,),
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
        items.append({**row, "retrieved_chunks": chunks})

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
    claimed = await claim_proposal_decision(ticket_id, admin.tenant_id, new_status, decided_by=decided_by)
    if not claimed:
        raise HTTPException(status_code=404, detail="Pending proposal not found for your tenant.")

    thread_id = await get_ticket_thread_id(ticket_id, admin.tenant_id)
    resumed = None
    if thread_id:
        resumed = await resume_graph(request.app.state.graph, thread_id, body.action, decided_by)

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
