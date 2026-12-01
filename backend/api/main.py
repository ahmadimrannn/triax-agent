import hashlib
import json
import os
import uuid
from uuid import UUID
from dotenv import load_dotenv
from pydantic import BaseModel
import boto3
import logging
from contextlib import asynccontextmanager

from urllib.parse import parse_qs
from fastapi import BackgroundTasks, FastAPI, Request, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from http import HTTPStatus

from tools import db_pool
from tools.db_pool import init_db_pool, close_db_pool
from tools.database.integrations import ticket_exists
from tools.database.outbound_log import get_outbound_logs
from tools.database.proposals import claim_proposal_decision, get_ticket_thread_id
from tools.database.token_usage import get_ticket_token_usage

from graph.graph_executor import execute_graph, execute_normalized_ticket, resume_graph
from graph.graph_builder import build_graph
from integrations.slack.adapter import SlackAdapter
from utils.approval_tokens import verify_approval_token

from utils.chunk_text import chunk_text
from utils.get_embeddings import get_embeddings
from utils.extract_text import extract_text


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db_pool()
    app.state.graph = build_graph()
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


class ProcessTicketRequest(BaseModel):
    tenant_id: str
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
    tenant_id: UUID,
):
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
            (tenant_id, content_hash),
        )

        if existing:
            raise HTTPException(
                status_code=409,
                detail="File already exists.",
            )

        # Store the original document.
        r2_key = f"/tenants/{tenant_id}/docs/{file.filename}"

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
                tenant_id,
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
                    tenant_id,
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
            tenant_id,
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
):
    thread_id = str(uuid.uuid4())

    try:
        return await execute_graph(
            graph=request.app.state.graph,
            ticket_text=payload.ticket_text,
            tenant_id=payload.tenant_id,
            thread_id=thread_id,
        )

    except HTTPException:
        raise

    except Exception:
        logger.exception(
            "Ticket processing failed | thread_id=%s tenant_id=%s",
            thread_id,
            payload.tenant_id,
        )

        raise HTTPException(
            status_code=500,
            detail="Failed to process the ticket.",
        )


_SEEN_SLACK_EVENTS: set[str] = set()


async def _process_slack_ticket(graph, ticket) -> None:
    try:
        if await ticket_exists(ticket.tenant_id, "slack", ticket.external_id):
            logger.info("Duplicate Slack event %s ignored in background", ticket.external_id)
            return
        await execute_normalized_ticket(graph, ticket)
    except Exception:
        logger.exception("Background Slack ticket processing failed | external_id=%s", ticket.external_id)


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
    if event_id in _SEEN_SLACK_EVENTS or await ticket_exists(tenant_id, "slack", event_id):
        return {"ok": True, "duplicate": True}

    if len(_SEEN_SLACK_EVENTS) > 5000:
        _SEEN_SLACK_EVENTS.clear()
    _SEEN_SLACK_EVENTS.add(event_id)

    ticket = adapter.parse_inbound(payload)
    background_tasks.add_task(_process_slack_ticket, request.app.state.graph, ticket)
    return {"ok": True}


class ManualDecisionRequest(BaseModel):
    action: str
    reviewer: str = "demo_ui"


@app.get("/approvals/decide")
async def decide_via_hmac_link(request: Request, token: str):
    """Phase 15: single-use signed HMAC email approval/rejection endpoint."""
    try:
        claims = verify_approval_token(token)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ticket_id = UUID(claims["ticket_id"])
    action = claims["action"]
    new_status = "approved" if action == "approve" else "rejected"

    claimed = await claim_proposal_decision(ticket_id, new_status, decided_by="email_link")
    if not claimed:
        raise HTTPException(status_code=409, detail="Proposal has already been decided.")

    thread_id = await get_ticket_thread_id(ticket_id)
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

    act = actions[0]
    action_id = act.get("action_id")
    if action_id not in {"approve_proposal", "reject_proposal"}:
        return {"ok": True}

    btn_data = json.loads(act.get("value") or "{}")
    ticket_id = UUID(btn_data["ticket_id"])
    action = "approve" if action_id == "approve_proposal" else "reject"
    new_status = "approved" if action == "approve" else "rejected"
    slack_user_id = (payload.get("user") or {}).get("id", "unknown")
    decided_by = f"slack:{slack_user_id}"

    claimed = await claim_proposal_decision(ticket_id, new_status, decided_by=decided_by)
    if not claimed:
        return {"ok": True, "already_decided": True}

    thread_id = btn_data.get("thread_id") or await get_ticket_thread_id(ticket_id)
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


@app.get("/tickets")
async def list_recent_tickets(limit: int = 20):
    """Phase 18 demo UI: list recent tickets."""
    rows = await db_pool.fetch_all(
        """
        SELECT id, tenant_id, body, category, urgency, status, source, external_id, thread_ref, created_at
        FROM tickets
        ORDER BY created_at DESC
        LIMIT %s
        """,
        (limit,),
    )
    return {"tickets": rows}


@app.get("/tickets/{ticket_id}")
async def get_ticket_details(ticket_id: UUID):
    """Phase 18 demo UI: inspect a ticket across triage, proposals, outbound_log, and token usage."""
    ticket = await db_pool.fetch_one(
        """
        SELECT id, tenant_id, body, category, urgency, status, source, external_id, thread_ref, thread_id, created_at
        FROM tickets
        WHERE id = %s
        """,
        (ticket_id,),
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    issues = await db_pool.fetch_all(
        "SELECT category, urgency, summary FROM ticket_issues WHERE ticket_id = %s",
        (ticket_id,),
    )
    proposals = await db_pool.fetch_all(
        """
        SELECT proposal_id, issue_id, category, urgency, draft_text, citations,
               grounding_status, uncovered_aspects, status, decided_by, decided_at
        FROM proposals
        WHERE ticket_id = %s
        ORDER BY issue_id ASC
        """,
        (ticket_id,),
    )
    outbound = await get_outbound_logs(ticket_id)
    tokens = await get_ticket_token_usage(ticket_id)
    return {
        "ticket": ticket,
        "issues": issues,
        "proposals": proposals,
        "outbound_log": outbound,
        "token_usage": tokens,
    }


@app.post("/tickets/{ticket_id}/decide")
async def decide_from_ui(request: Request, ticket_id: UUID, body: ManualDecisionRequest):
    """Phase 18 demo UI: approve or reject a paused ticket."""
    if body.action not in {"approve", "reject"}:
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'.")
    new_status = "approved" if body.action == "approve" else "rejected"
    claimed = await claim_proposal_decision(ticket_id, new_status, decided_by=body.reviewer)
    if not claimed:
        raise HTTPException(status_code=409, detail="Proposal has already been decided.")

    thread_id = await get_ticket_thread_id(ticket_id)
    resumed = None
    if thread_id:
        resumed = await resume_graph(request.app.state.graph, thread_id, body.action, body.reviewer)
    return {"ok": True, "status": new_status, "resumed": bool(resumed)}
    