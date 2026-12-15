import asyncio
import hashlib
import json
import os
import sys
import uuid

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
from uuid import UUID
from dotenv import load_dotenv
from pydantic import BaseModel
import boto3
import logging
from contextlib import asynccontextmanager

from urllib.parse import parse_qs
from fastapi import BackgroundTasks, Depends, FastAPI, Request, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from http import HTTPStatus

from tools import db_pool
from tools.db_pool import init_db_pool, close_db_pool
from tools.database.inbound_events import (
    list_retryable_inbound_events,
    mark_inbound_event_done,
    mark_inbound_event_failed,
    record_inbound_event,
)
from tools.database.integrations import ticket_exists
from tools.database.outbound_log import get_outbound_logs
from tools.database.proposals import claim_proposal_decision, get_ticket_thread_id
from tools.database.tenants import create_tenant, get_tenant, list_tenants, update_tenant_config
from tools.database.token_usage import get_tenant_token_rollup, get_ticket_token_usage

from api.dashboard_routes import router as dashboard_router
from graph.gate import normalize_uncovered_aspects
from graph.graph_executor import execute_graph, execute_normalized_ticket, resume_graph
from graph.graph_builder import build_graph
from integrations.email_forward.adapter import EmailForwardAdapter
from integrations.slack.adapter import SlackAdapter
from utils.approval_tokens import verify_approval_token
from utils.auth import (
    AuthenticatedAdmin,
    ProcessTicketAuth,
    get_current_admin,
    get_process_ticket_auth,
    require_superadmin,
)

from utils.chunk_text import chunk_text
from utils.get_embeddings import get_embeddings
from utils.extract_text import extract_text


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db_pool()
    app.state.graph = build_graph()
    try:
        await _sweep_pending_inbound_events(app.state.graph)
    except Exception:
        logger.exception("Startup inbound_events sweep failed")
    yield
    await close_db_pool()

load_dotenv()
logger = logging.getLogger(__name__)

app = FastAPI(title="Triax Agent - Agentic AI System for Customer Support", lifespan=lifespan)

cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(dashboard_router)


class ProcessTicketRequest(BaseModel):
    tenant_id: str | None = None
    ticket_text: str


ENDPOINT_URL = os.getenv("R2_ENDPOINT_URL")
ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID")
SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY")
r2 = boto3.client(
    "s3",
    endpoint_url=ENDPOINT_URL,
    aws_access_key_id=ACCESS_KEY_ID,
    aws_secret_access_key=SECRET_ACCESS_KEY,
    region_name="auto",
)

@app.post("/documents/upload")
async def upload_document(
    file: UploadFile,
    title: str,
    tenant_id: UUID | None = None,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    if tenant_id is not None and tenant_id != admin.tenant_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied.")
    effective_tenant_id = admin.tenant_id
    try:
        file_bytes = await file.read()

        if not file_bytes:
            raise HTTPException(
                status_code=400,
                detail="Uploaded file is empty.",
            )

        content_hash = hashlib.sha256(file_bytes).hexdigest()

        # Check whether this tenant already has this exact document.
        existing = await db_pool.fetch_one(
            """
            SELECT id
            FROM documents
            WHERE tenant_id = %s
              AND content_hash = %s
            """,
            (effective_tenant_id, content_hash),
        )

        if existing:
            raise HTTPException(
                status_code=409,
                detail="File already exists.",
            )

        # Store the original document.
        r2_key = f"/tenants/{effective_tenant_id}/docs/{file.filename}"

        r2.put_object(
            Bucket="triax-tenant-docs",
            Key=r2_key,
            Body=file_bytes,
        )

        # Create the document record.
        document_id = await db_pool.insert_and_return_id(
            """
            INSERT INTO documents (tenant_id, title, source, content_hash
            )
            VALUES (%s, %s, %s, %s)
            RETURNING id
            """,
            (
                effective_tenant_id,
                title,
                r2_key,
                content_hash,
            ),
        )

        # Extract text and create chunks.
        text = extract_text(file_bytes, file.filename)
        chunks = chunk_text(text)

        # Generate embeddings and store chunks.
        for chunk_index, chunk in enumerate(chunks):
            chunk_text_value = chunk['text']

            embedding = await get_embeddings(chunk_text_value)

            await db_pool.execute(
                """
                INSERT INTO document_chunks (tenant_id, document_id, chunk_text, embedding, chunk_index)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    effective_tenant_id,
                    document_id,
                    chunk_text_value,
                    embedding,
                    chunk_index,
                ),
            )

        return {
            "document_id": document_id,
            "chunks_created": len(chunks),
        }

    except HTTPException:
        raise

    except Exception:
        logger.exception(
            "Document upload failed | tenant_id=%s filename=%s",
            effective_tenant_id,
            file.filename,
        )
        raise HTTPException(
            status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
            detail="Failed to upload the document.",
        )

@app.post("/tickets/process")
async def process_ticket(
    request: Request,
    payload: ProcessTicketRequest,
    auth_ctx: ProcessTicketAuth = Depends(get_process_ticket_auth),
):
    if auth_ctx.is_service:
        if not payload.tenant_id:
            raise HTTPException(status_code=400, detail="tenant_id is required when using service key.")
        effective_tenant_id = payload.tenant_id
    else:
        assert auth_ctx.admin is not None
        if payload.tenant_id is not None and str(payload.tenant_id) != str(auth_ctx.admin.tenant_id):
            raise HTTPException(status_code=403, detail="Cross-tenant access denied.")
        effective_tenant_id = auth_ctx.admin.tenant_id

    thread_id = str(uuid.uuid4())

    try:
        return await execute_graph(
            graph=request.app.state.graph,
            ticket_text=payload.ticket_text,
            tenant_id=effective_tenant_id,
            thread_id=thread_id,
        )

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception(
            "Ticket processing failed | thread_id=%s tenant_id=%s ticket_id=%s failed_node=%s",
            thread_id,
            effective_tenant_id,
            getattr(exc, "_triax_ticket_id", "") or "unknown",
            getattr(exc, "_triax_failed_node", "") or "unknown",
        )

        raise HTTPException(
            status_code=500,
            detail="Failed to process the ticket.",
        )


async def _process_inbound_slack_event(
    graph,
    tenant_id: UUID,
    event_row_id: UUID,
    payload: dict,
) -> None:
    adapter = SlackAdapter(tenant_id=tenant_id)
    ticket = adapter.parse_inbound(payload)
    try:
        if not await ticket_exists(ticket.tenant_id, "slack", ticket.external_id):
            await execute_normalized_ticket(graph, ticket)
        await mark_inbound_event_done(event_row_id, tenant_id)
    except Exception as exc:
        logger.exception("Background Slack ticket processing failed | external_id=%s", ticket.external_id)
        await mark_inbound_event_failed(event_row_id, tenant_id, f"{type(exc).__name__}: {exc}")


async def _sweep_pending_inbound_events(graph) -> int:
    rows = await list_retryable_inbound_events(limit=50)
    processed = 0
    for row in rows:
        if row.get("source") == "slack":
            await _process_inbound_slack_event(
                graph=graph,
                tenant_id=row["tenant_id"],
                event_row_id=row["id"],
                payload=row["payload"],
            )
            processed += 1
    return processed


@app.post("/webhooks/slack/events")
async def slack_events_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
):
    body = await request.body()
    tenant_id_str = os.getenv("TENANT_ID")
    if not tenant_id_str:
        raise HTTPException(status_code=500, detail="TENANT_ID is not configured.")
    tenant_id = UUID(tenant_id_str)

    adapter = SlackAdapter(tenant_id=tenant_id)
    if not adapter.verify_request(dict(request.headers), body):
        raise HTTPException(status_code=401, detail="Invalid Slack signature.")

    payload = json.loads(body.decode("utf-8"))

    if payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge", "")}

    support_channel_id = os.getenv("SLACK_SUPPORT_CHANNEL_ID")
    bot_user_id = os.getenv("SLACK_BOT_USER_ID")
    skip, reason = adapter.should_skip_event(
        payload,
        support_channel_id=support_channel_id,
        bot_user_id=bot_user_id,
    )
    if skip:
        return {"ok": True, "skipped": reason}

    event_id = str(payload.get("event_id") or (payload.get("event") or {}).get("ts") or "")
    event_row_id = await record_inbound_event(tenant_id, "slack", event_id, payload)
    if event_row_id is None:
        return {"ok": True, "duplicate": True}

    background_tasks.add_task(
        _process_inbound_slack_event,
        request.app.state.graph,
        tenant_id,
        event_row_id,
        payload,
    )
    return {"ok": True}


async def _process_inbound_email_forward(graph, tenant_id: UUID, event_row_id: UUID, payload: dict) -> None:
    adapter = EmailForwardAdapter(tenant_id=tenant_id)
    ticket = adapter.parse_inbound(payload)
    try:
        if not await ticket_exists(tenant_id, "email_forward", ticket.external_id):
            await execute_normalized_ticket(graph, ticket)
        await mark_inbound_event_done(event_row_id, tenant_id)
    except Exception as exc:
        logger.exception("Email forward processing failed | external_id=%s", ticket.external_id)
        await mark_inbound_event_failed(event_row_id, tenant_id, f"{type(exc).__name__}: {exc}")


@app.post("/webhooks/email/inbound/{tenant_slug}")
async def email_forward_inbound_webhook(
    tenant_slug: str,
    request: Request,
    background_tasks: BackgroundTasks,
):
    """Inbound email forwarding webhook scoped by tenant slug (avoids Gmail restricted OAuth)."""
    tenant_row = await db_pool.fetch_one(
        "SELECT id FROM tenants WHERE slug = %s AND status = 'active'",
        (tenant_slug,),
    )
    if not tenant_row:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    tenant_id = tenant_row["id"]

    body = await request.body()
    adapter = EmailForwardAdapter(tenant_id=tenant_id)
    if not adapter.verify_request(dict(request.headers), body):
        raise HTTPException(status_code=401, detail="Invalid email webhook signature.")

    payload = json.loads(body.decode("utf-8"))
    ticket = adapter.parse_inbound(payload)
    if not ticket.external_id:
        raise HTTPException(status_code=400, detail="Missing MessageID.")

    event_row_id = await record_inbound_event(tenant_id, "email_forward", ticket.external_id, payload)
    if event_row_id is None:
        return {"ok": True, "duplicate": True}

    background_tasks.add_task(
        _process_inbound_email_forward,
        request.app.state.graph,
        tenant_id,
        event_row_id,
        payload,
    )
    return {"ok": True}


class ManualDecisionRequest(BaseModel):
    tenant_id: UUID | None = None
    action: str
    reviewer: str = "demo_ui"


class CreateTenantRequest(BaseModel):
    name: str
    slug: str
    config: dict = {}


@app.get("/approvals/decide")
async def decide_via_hmac_link(request: Request, token: str):
    """Phase 15/19: single-use signed HMAC email approval/rejection endpoint scoped by tenant_id."""
    try:
        claims = verify_approval_token(token)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ticket_id = UUID(claims["ticket_id"])
    tenant_id_str = claims.get("tenant_id")
    if not tenant_id_str:
        raise HTTPException(status_code=400, detail="Approval token missing tenant_id.")
    tenant_id = UUID(tenant_id_str)

    action = claims["action"]
    new_status = "approved" if action == "approve" else "rejected"

    claimed = await claim_proposal_decision(ticket_id, tenant_id, new_status, decided_by="email_link")
    if not claimed:
        raise HTTPException(status_code=409, detail="Proposal has already been decided.")

    thread_id = await get_ticket_thread_id(ticket_id, tenant_id)
    if not thread_id:
        raise HTTPException(status_code=404, detail="Checkpoint thread_id not found for ticket.")

    resumed_state = await resume_graph(
        request.app.state.graph,
        thread_id=thread_id,
        action=action,
        reviewer="email_link",
    )
    return {"ok": True, "ticket_id": str(ticket_id), "action": action, "status": new_status, "result": resumed_state.get("auto_send_reason") or resumed_state.get("human_review_reason")}


@app.post("/webhooks/slack/interactions")
async def slack_interactions_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
):
    """Phase 16: Slack Block Kit Approve/Reject button handler."""
    body = await request.body()
    tenant_id_str = os.getenv("TENANT_ID")
    if not tenant_id_str:
        raise HTTPException(status_code=500, detail="TENANT_ID is not configured.")
    tenant_id = UUID(tenant_id_str)

    adapter = SlackAdapter(tenant_id=tenant_id)
    if not adapter.verify_request(dict(request.headers), body):
        raise HTTPException(status_code=401, detail="Invalid Slack signature.")

    form = parse_qs(body.decode("utf-8"))
    raw_payload = (form.get("payload") or ["{}"])[0]
    payload = json.loads(raw_payload)

    actions = payload.get("actions") or []
    if not actions:
        return {"ok": True}


async def _process_inbound_email_forward(graph, tenant_id: UUID, event_row_id: UUID, payload: dict) -> None:
    adapter = EmailForwardAdapter(tenant_id=tenant_id)
    ticket = adapter.parse_inbound(payload)
    try:
        if not await ticket_exists(tenant_id, "email_forward", ticket.external_id):
            await execute_normalized_ticket(graph, ticket)
        await mark_inbound_event_done(event_row_id, tenant_id)
    except Exception as exc:
        logger.exception("Email forward processing failed | external_id=%s", ticket.external_id)
        await mark_inbound_event_failed(event_row_id, tenant_id, f"{type(exc).__name__}: {exc}")


@app.post("/webhooks/email/inbound/{tenant_slug}")
async def email_forward_inbound_webhook(
    tenant_slug: str,
    request: Request,
    background_tasks: BackgroundTasks,
):
    """Inbound email forwarding webhook scoped by tenant slug (avoids Gmail restricted OAuth)."""
    tenant_row = await db_pool.fetch_one(
        "SELECT id FROM tenants WHERE slug = %s AND status = 'active'",
        (tenant_slug,),
    )
    if not tenant_row:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    tenant_id = tenant_row["id"]

    body = await request.body()
    adapter = EmailForwardAdapter(tenant_id=tenant_id)
    if not adapter.verify_request(dict(request.headers), body):
        raise HTTPException(status_code=401, detail="Invalid email webhook signature.")

    payload = json.loads(body.decode("utf-8"))
    ticket = adapter.parse_inbound(payload)
    if not ticket.external_id:
        raise HTTPException(status_code=400, detail="Missing MessageID.")

    event_row_id = await record_inbound_event(tenant_id, "email_forward", ticket.external_id, payload)
    if event_row_id is None:
        return {"ok": True, "duplicate": True}

    background_tasks.add_task(
        _process_inbound_email_forward,
        request.app.state.graph,
        tenant_id,
        event_row_id,
        payload,
    )
    return {"ok": True}

    act = actions[0]
    action_id = act.get("action_id")
    if action_id not in {"approve_proposal", "reject_proposal"}:
        return {"ok": True}


async def _process_inbound_email_forward(graph, tenant_id: UUID, event_row_id: UUID, payload: dict) -> None:
    adapter = EmailForwardAdapter(tenant_id=tenant_id)
    ticket = adapter.parse_inbound(payload)
    try:
        if not await ticket_exists(tenant_id, "email_forward", ticket.external_id):
            await execute_normalized_ticket(graph, ticket)
        await mark_inbound_event_done(event_row_id, tenant_id)
    except Exception as exc:
        logger.exception("Email forward processing failed | external_id=%s", ticket.external_id)
        await mark_inbound_event_failed(event_row_id, tenant_id, f"{type(exc).__name__}: {exc}")


@app.post("/webhooks/email/inbound/{tenant_slug}")
async def email_forward_inbound_webhook(
    tenant_slug: str,
    request: Request,
    background_tasks: BackgroundTasks,
):
    """Inbound email forwarding webhook scoped by tenant slug (avoids Gmail restricted OAuth)."""
    tenant_row = await db_pool.fetch_one(
        "SELECT id FROM tenants WHERE slug = %s AND status = 'active'",
        (tenant_slug,),
    )
    if not tenant_row:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    tenant_id = tenant_row["id"]

    body = await request.body()
    adapter = EmailForwardAdapter(tenant_id=tenant_id)
    if not adapter.verify_request(dict(request.headers), body):
        raise HTTPException(status_code=401, detail="Invalid email webhook signature.")

    payload = json.loads(body.decode("utf-8"))
    ticket = adapter.parse_inbound(payload)
    if not ticket.external_id:
        raise HTTPException(status_code=400, detail="Missing MessageID.")

    event_row_id = await record_inbound_event(tenant_id, "email_forward", ticket.external_id, payload)
    if event_row_id is None:
        return {"ok": True, "duplicate": True}

    background_tasks.add_task(
        _process_inbound_email_forward,
        request.app.state.graph,
        tenant_id,
        event_row_id,
        payload,
    )
    return {"ok": True}

    btn_data = json.loads(act.get("value") or "{}")
    ticket_id = UUID(btn_data["ticket_id"])
    action = "approve" if action_id == "approve_proposal" else "reject"
    new_status = "approved" if action == "approve" else "rejected"
    slack_user_id = (payload.get("user") or {}).get("id", "unknown")
    decided_by = f"slack:{slack_user_id}"

    claimed = await claim_proposal_decision(ticket_id, tenant_id, new_status, decided_by=decided_by)
    if not claimed:
        return {"ok": True, "already_decided": True}

    thread_id = btn_data.get("thread_id") or await get_ticket_thread_id(ticket_id, tenant_id)
    channel_id = (payload.get("channel") or {}).get("id")
    message_ts = (payload.get("message") or {}).get("ts")

    if channel_id and message_ts:
        verdict = "Approved" if action == "approve" else "Rejected"
        await adapter.update_review_message(
            channel_id=channel_id,
            message_ts=message_ts,
            text=f"{verdict} by <@{slack_user_id}> for ticket `{ticket_id}`.",
        )

    if thread_id:
        background_tasks.add_task(resume_graph, request.app.state.graph, thread_id, action, decided_by)

    return {"ok": True, "ticket_id": str(ticket_id), "action": action, "decided_by": decided_by}


@app.post("/tenants")
async def create_tenant_endpoint(
    payload: CreateTenantRequest,
    _: bool = Depends(require_superadmin),
):
    """Phase 19/20: Create a new tenant."""
    tenant_id = await create_tenant(name=payload.name, slug=payload.slug, config=payload.config)
    return {"id": str(tenant_id), "name": payload.name, "slug": payload.slug}


@app.get("/tenants")
async def list_tenants_endpoint(_: bool = Depends(require_superadmin)):
    """Phase 19: List tenants."""
    return {"tenants": await list_tenants()}


@app.get("/tenants/{tenant_id}/usage")
async def get_tenant_usage_endpoint(
    tenant_id: UUID,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Phase 22: Roll up token usage across all tickets for a tenant."""
    if tenant_id != admin.tenant_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied.")
    tenant = await get_tenant(tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    return await get_tenant_token_rollup(tenant_id)


@app.patch("/tenants/{tenant_id}/config")
async def update_tenant_config_endpoint(
    tenant_id: UUID,
    config: dict,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Phase 22: Update per-tenant config."""
    if tenant_id != admin.tenant_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied.")
    updated = await update_tenant_config(tenant_id, config)
    if not updated:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    return updated


@app.delete("/tenants/{tenant_id}")
async def delete_tenant_endpoint(
    tenant_id: UUID,
    _: bool = Depends(require_superadmin),
):
    """GDPR/retention delete cascading across all tenant-scoped tables."""
    tenant = await get_tenant(tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")

    await db_pool.execute(
        "DELETE FROM outbound_log WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)",
        (tenant_id,),
    )
    await db_pool.execute("DELETE FROM token_usage_log WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM proposals WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute(
        "DELETE FROM ticket_issues WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)",
        (tenant_id,),
    )
    await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM approved_qa WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM eval_runs WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM inbound_events WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM jobs WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM dead_letter_jobs WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM document_chunks WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM documents WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM integrations WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tenant_id,))
    await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))
    return {"deleted": True, "tenant_id": str(tenant_id)}


@app.get("/tickets")
async def list_recent_tickets(
    tenant_id: UUID | None = None,
    limit: int = 20,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Phase 18/19: list recent tickets strictly scoped by tenant_id."""
    if tenant_id is not None and tenant_id != admin.tenant_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied.")
    effective_tenant_id = admin.tenant_id
    rows = await db_pool.fetch_all(
        """
        SELECT id, tenant_id, body, category, urgency, status, source, external_id, thread_ref, created_at
        FROM tickets
        WHERE tenant_id = %s
        ORDER BY created_at DESC
        LIMIT %s
        """,
        (effective_tenant_id, limit),
    )
    return {"tickets": rows}


@app.get("/tickets/{ticket_id}")
async def get_ticket_details(
    ticket_id: UUID,
    tenant_id: UUID | None = None,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Phase 18/19: inspect a tenant-scoped ticket across triage, proposals, outbound_log, and token usage."""
    if tenant_id is not None and tenant_id != admin.tenant_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied.")
    effective_tenant_id = admin.tenant_id
    ticket = await db_pool.fetch_one(
        """
        SELECT id, tenant_id, body, category, urgency, status, source, external_id, thread_ref, thread_id, created_at
        FROM tickets
        WHERE id = %s AND tenant_id = %s
        """,
        (ticket_id, effective_tenant_id),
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
        (ticket_id, effective_tenant_id),
    )
    proposals = await db_pool.fetch_all(
        """
        SELECT proposal_id, issue_id, category, urgency, draft_text, citations,
               grounding_status, uncovered_aspects, status, decided_by, decided_at
        FROM proposals
        WHERE ticket_id = %s AND tenant_id = %s
        ORDER BY issue_id ASC
        """,
        (ticket_id, effective_tenant_id),
    )
    for p in proposals:
        p["uncovered_aspects"] = normalize_uncovered_aspects(p.get("uncovered_aspects"))
    outbound = await get_outbound_logs(ticket_id, effective_tenant_id)
    tokens = await get_ticket_token_usage(ticket_id, effective_tenant_id)
    return {
        "ticket": ticket,
        "issues": issues,
        "proposals": proposals,
        "outbound_log": outbound,
        "token_usage": tokens,
    }


@app.post("/tickets/{ticket_id}/decide")
async def decide_from_ui(
    request: Request,
    ticket_id: UUID,
    body: ManualDecisionRequest,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Phase 18/19: approve or reject a paused tenant-scoped ticket."""
    if body.tenant_id is not None and body.tenant_id != admin.tenant_id:
        raise HTTPException(status_code=403, detail="Cross-tenant access denied.")
    effective_tenant_id = admin.tenant_id
    if body.action not in {"approve", "reject"}:
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'.")
    new_status = "approved" if body.action == "approve" else "rejected"
    claimed = await claim_proposal_decision(ticket_id, effective_tenant_id, new_status, decided_by=body.reviewer)
    if not claimed:
        raise HTTPException(status_code=409, detail="Proposal has already been decided or does not belong to tenant.")

    thread_id = await get_ticket_thread_id(ticket_id, effective_tenant_id)
    resumed = None
    if thread_id:
        resumed = await resume_graph(request.app.state.graph, thread_id, body.action, body.reviewer)
    return {"ok": True, "status": new_status, "resumed": bool(resumed)}


if __name__ == "__main__":
    import selectors
    import uvicorn

    config = uvicorn.Config("api.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
    server = uvicorn.Server(config)
    if sys.platform == "win32":
        asyncio.run(server.serve(), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))
    else:
        asyncio.run(server.serve())
    