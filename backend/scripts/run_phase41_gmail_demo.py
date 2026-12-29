"""Run the owner's marked Gmail request through the isolated review graph."""
import asyncio
from email.utils import getaddresses, parseaddr
import json
import os
from pathlib import Path
import sqlite3
import sys

from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SENDER = os.getenv("TRIAX_PHASE41_TEST_SENDER", "").strip().lower()
INBOX = os.getenv("TRIAX_PHASE41_TEST_INBOX", "").strip().lower()
SUBJECT = "Triax Phase 41 Live Demo"


def read_demo_message():
    config = {"installed": {"client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"], "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token", "redirect_uris": ["http://localhost"]}}
    flow = InstalledAppFlow.from_client_config(config, scopes=["https://www.googleapis.com/auth/gmail.readonly"])
    print("Opening Google consent. Choose the authorized test inbox.", flush=True)
    credentials = flow.run_local_server(port=8080, timeout_seconds=300, open_browser=True,
                                        authorization_prompt_message=None, prompt="consent")
    service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
    if str(service.users().getProfile(userId="me").execute().get("emailAddress") or "").lower() != INBOX:
        raise RuntimeError("Authorized account does not match the test inbox")
    result = service.users().messages().list(userId="me", q=f'from:{SENDER} to:{INBOX} subject:"{SUBJECT}"', maxResults=10).execute()
    if result.get("nextPageToken"):
        raise RuntimeError("Demo search is ambiguous")
    matched = []
    for item in result.get("messages") or []:
        meta = service.users().messages().get(userId="me", id=item["id"], format="metadata",
                                              metadataHeaders=["From", "To", "Subject"]).execute()
        headers = {str(h.get("name") or "").lower(): str(h.get("value") or "")
                   for h in (meta.get("payload") or {}).get("headers") or []}
        to = {address.lower() for _, address in getaddresses([headers.get("to", "")])}
        if parseaddr(headers.get("from", ""))[1].lower() == SENDER and INBOX in to and headers.get("subject", "").strip() == SUBJECT:
            matched.append(item["id"])
    if len(matched) != 1:
        raise RuntimeError("Expected exactly one marked demo request")
    return service.users().messages().get(userId="me", id=matched[0], format="full").execute()


async def run_graph(raw):
    from evals.eval_core.capture import install_eval_capture
    from evals.eval_core.durable_budget import DurableRunBudgetQuota
    from evals.eval_core.quota import reset_quota_manager
    from evals.eval_core.runners import run_graph_case, save_case_record
    from evals.eval_core.schema import Case
    from graph.graph_builder import build_graph
    from integrations.gmail.adapter import GmailAdapter
    from tools import db_pool

    graph_run = "phase41-live-store-graph-20261229"
    result_dir = ROOT / "evals/results"
    if len(list((result_dir / graph_run / "cases").glob("*.json"))) != 30:
        raise RuntimeError("The store graph run must be complete")
    if (result_dir / "phase41-live-email-demo/cases/demo.json").exists():
        raise RuntimeError("The demo graph result already exists")
    with sqlite3.connect(result_dir / (graph_run + ".sqlite")) as ledger:
        row = ledger.execute("SELECT chat, embedding FROM budget WHERE id=1").fetchone()
    if not row or row[0] > 60 or row[1] > 30:
        raise RuntimeError("The store graph budget ledger is inconsistent")
    budget = DurableRunBudgetQuota(ledger=result_dir / "phase41-live-email-demo-budget.sqlite",
        initial_chat=row[0], initial_embedding=row[1], chat_budget=62, embedding_budget=31, reserve=0)
    reset_quota_manager(budget)
    install_eval_capture()
    await db_pool.init_db_pool()
    try:
        tenant = await db_pool.fetch_one("SELECT id, config FROM tenants WHERE slug = %s", ("eval-phase41-live-store",))
        if not tenant:
            raise RuntimeError("Evaluation tenant missing")
        ticket = GmailAdapter(tenant["id"]).parse_inbound(raw)
        if (ticket.sender.lower() != SENDER or ticket.subject != SUBJECT or
                ticket.safety_context.get("identity_facts", {}).get("proof_source") is not None or
                ticket.body.strip() != "Where is my order?"):
            raise RuntimeError("The demo message did not match the approved unverified test")
        case = Case(id="demo", category="order_status", ticket={"channel": "gmail", "from_email": SENDER,
                    "subject": SUBJECT, "body": ticket.body},
                    expected={"issues": [{"intent": "real_issue", "category": "order_status"}], "outcome": "hold"})
        record = await run_graph_case(build_graph(), case, tenant["id"], tenant["config"], eval_unverified_gmail_demo=True)
        state = (record.get("raw_response") or {}).get("state") or {}
        if state.get("identity_level") != "unverified" or (record.get("gate_decision") or {}).get("route") != "human_review" or record.get("captured_sends"):
            raise RuntimeError("The demo did not remain in unverified human review")
        save_case_record("phase41-live-email-demo", record)
        print(json.dumps({"status": "review_required", "draft": record.get("assembled_reply"),
                          "identity": "unverified", "chat_attempts_total": budget.run_chat,
                          "embedding_attempts_total": budget.run_embedding}), flush=True)
    finally:
        await db_pool.close_db_pool()


def main():
    if not SENDER or not INBOX or SENDER == INBOX:
        raise RuntimeError("Distinct test accounts are required")
    load_dotenv(ROOT / ".env", override=False)
    raw = read_demo_message()
    load_dotenv(ROOT / ".env.eval", override=True)
    os.environ["EVAL_MODE"] = "1"
    os.environ["EVAL_FIXTURE_SCHEMA"] = "eval_phase40_20261229"
    os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    from evals.eval_core.env import assert_eval_db_isolation
    assert_eval_db_isolation()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(run_graph(raw))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Gmail demo stopped:", type(exc).__name__, flush=True)
        raise SystemExit(1) from None
