import asyncio
import json
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from evals.eval_core.capture import get_captured_sends, reset_capture
from evals.eval_core.env import confirm_eval_database
from evals.eval_core.quota import QuotaExceededError, get_quota_manager
from evals.eval_core.replay import RESULTS_DIR, social_checks_for
from evals.eval_core.reporting import git_commit
from evals.eval_core.schema import Case
from evals.eval_core.scoring import reply_hash


# Record LLM calls and tokens for graph nodes during one case.
@contextmanager
def instrument_llm_calls(store: dict):
    # Import node modules lazily.
    import graph.nodes.draft_agent_node as draft_mod
    import graph.nodes.triage_agent_node as triage_mod
    # Save original function references.
    originals = []
    # Build wrapper for one node.
    def make_wrapper(node_name, original):
        # Async wrapper.
        async def wrapper(runnable, *args, **kwargs):
            # Prepare usage holder.
            usage = kwargs.get("token_usage_out")
            # Create holder when missing.
            if usage is None:
                # Build empty holder.
                usage = {}
            # Call original function.
            result = await original(runnable, *args, **kwargs)
            # Read entry.
            entry = store.setdefault(node_name, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0})
            # Increment call count.
            entry["calls"] += 1
            # Add token counts.
            for key in ("input_tokens", "output_tokens", "total_tokens"):
                # Add token value.
                entry[key] += int(usage.get(key, 0) or 0)
            # Return result.
            return result
        # Return wrapper.
        return wrapper
    # Patch triage node.
    originals.append((triage_mod, triage_mod.rate_limited_ainvoke))
    # Wrap triage calls.
    triage_mod.rate_limited_ainvoke = make_wrapper("triage_agent", originals[-1][1])
    # Patch draft node.
    originals.append((draft_mod, draft_mod.rate_limited_ainvoke))
    # Wrap draft calls.
    draft_mod.rate_limited_ainvoke = make_wrapper("draft_agent", originals[-1][1])
    # Yield store to caller.
    try:
        # Run body.
        yield store
    finally:
        # Restore originals.
        for module, original in originals:
            # Restore function.
            module.rate_limited_ainvoke = original


# Stream a compiled graph and capture per-node latency and final state.
async def stream_graph_with_timing(graph, initial_state: dict, config: dict) -> tuple[dict, dict, dict]:
    # Copy state.
    state = dict(initial_state)
    # Latency map.
    latencies = {}
    # Start clock.
    last = time.perf_counter()
    # Stream updates.
    async for chunk in graph.astream(initial_state, config, stream_mode="updates"):
        # Read now.
        now = time.perf_counter()
        # Compute elapsed ms.
        elapsed_ms = (now - last) * 1000.0
        # Update clock.
        last = now
        # Handle dict chunks.
        if isinstance(chunk, dict):
            # Loop node updates.
            for node, update in chunk.items():
                # Add latency.
                latencies[str(node)] = latencies.get(str(node), 0.0) + elapsed_ms
                # Handle interrupts.
                if str(node) == "__interrupt__":
                    # Save interrupt marker.
                    state["__interrupt__"] = update
                # Merge normal dict updates.
                elif isinstance(update, dict):
                    # Update state.
                    state.update(update)
    # Return state and timing.
    return state, latencies, {}


# Build graph runner case record from final state.
def build_case_record_from_state(case: Case, state: dict, *, latencies: dict | None = None, llm_calls: dict | None = None, tenant_config: dict | None = None, localized_preview: bool = False) -> dict:
    # Read issues.
    issues = state.get("issues") or []
    # Read drafts.
    drafts = state.get("draft_results") or []
    # Read gate.
    gate = state.get("gate_decision") or {}
    # Build assembled reply.
    reply = state.get("final_reply_text")
    # Assemble when missing.
    if reply is None:
        # Import assembler lazily.
        from evals.eval_core.replay import assemble_from_record
        # Assemble from record shape.
        if localized_preview:
            reply, _status = assemble_from_record(issues, drafts, tenant_config or {}, language=state.get("language"))
        else:
            reply, _status = assemble_from_record(issues, drafts, tenant_config or {})
    # Read captures.
    captures = get_captured_sends()
    # Return record.
    return {
        "case_id": case.id,
        "git_commit": git_commit(),
        "triage_issues": issues,
        "guarded_issues": issues,
        "retrieved_results": state.get("retrieved_results") or {},
        "draft_results": drafts,
        "gate_decision": gate,
        "assembled_reply": reply or "",
        "assembled_reply_hash": reply_hash(reply or ""),
        "captured_sends": captures,
        "llm_calls": llm_calls or {},
        "latency_ms": latencies or {},
        "social_checks": social_checks_for(issues, drafts),
        "status": "ok",
        "error": None,
        "ticket_text": case.ticket.body,
        "tenant_config": tenant_config or {},
        "raw_response": {"state": state, "tenant_config": tenant_config or {}, "ticket_text": case.ticket.body},
    }


# Run one case through a compiled graph.
async def run_graph_case(graph, case: Case, tenant_id, tenant_config: dict, *, conversation_delivery: bool = False, fixture_graph: bool = False, eval_verified_sender: bool = False, eval_unverified_gmail_demo: bool = False) -> dict:
    from evals.eval_core.env import is_eval_mode
    fixture = case.connector_fixture
    if fixture is not None and (not is_eval_mode() or not fixture_graph):
        raise RuntimeError("Connector fixtures require the dedicated isolated eval graph")
    if eval_verified_sender:
        import os
        import re
        if (not is_eval_mode() or fixture is not None or
                not re.fullmatch(r"eval_phase40_[a-z0-9_]+", os.getenv("EVAL_FIXTURE_SCHEMA", "")) or
                not re.fullmatch(r"[a-z0-9._%+-]+@example\.(?:test|com)", case.ticket.from_email, re.I)):
            raise RuntimeError("Synthetic verified identity requires the isolated eval schema and a reserved example address")
    if eval_unverified_gmail_demo:
        import os
        if (not is_eval_mode() or fixture is not None or eval_verified_sender or
                os.getenv("EVAL_FIXTURE_SCHEMA") != "eval_phase40_20261229" or
                case.ticket.channel != "gmail" or not os.getenv("TRIAX_PHASE41_TEST_SENDER") or
                case.ticket.from_email.lower() != os.environ["TRIAX_PHASE41_TEST_SENDER"].strip().lower()):
            raise RuntimeError("Gmail demo requires the authorized sender and isolated eval schema")

    # Reset captures for this case.
    reset_capture()
    # Map eval channel to an allowed ticket source.
    allowed_sources = {"gmail", "slack", "webhook", "email_forward"}
    # Pick allowed source or webhook.
    source = case.ticket.channel if case.ticket.channel in allowed_sources else "webhook"
    # Build unique thread id for this run.
    thread_id = f"eval-{case.id}-{time.time_ns()}"
    sender = case.ticket.from_email
    safety_context = {"native_thread": thread_id} if is_eval_mode() else {}
    if fixture is not None:
        from identity.customers import create_customer
        sender = f"fixture-{time.time_ns()}@example.test"
        await create_customer(tenant_id, "Fixture customer", "email", sender)
        source = "gmail"
        safety_context = {"native_thread": thread_id, "account": "eval-fixture",
                          "identity_facts": {"identifier_type": "email", "value": sender,
                                             "proof_source": "gmail_dmarc_pass"}}
    elif eval_verified_sender:
        source = "gmail"
        safety_context = {"native_thread": thread_id, "account": "eval-synthetic-identity",
                          "identity_facts": {"identifier_type": "email", "value": sender,
                                             "proof_source": "gmail_dmarc_pass"}}
    elif eval_unverified_gmail_demo:
        safety_context = {"native_thread": thread_id, "account": "eval-live-gmail-demo",
                          "identity_facts": {"identifier_type": "email", "value": sender, "proof_source": None}}
    # Build initial state.
    initial_state = {
        "tenant_id": tenant_id,
        "ticket_text": case.ticket.body,
        "thread_id": thread_id,
        "source": source,
        "external_id": f"eval-{case.id}-{thread_id}",
        "thread_ref": None,
        "sender": sender,
        "subject": case.ticket.subject,
        "has_attachments": False,
        "language": "en",
        "ticket_meta": {},
        # Synthetic cases have no provider conversation. Give each one its own
        # conversation only in eval mode so the capture path exercises the send guard.
        "safety_context": safety_context,
        "eval_connector_fixture": fixture,
        "conversation_delivery": conversation_delivery,
        "message_body": case.ticket.body,
        "sender_role": "customer",
        "message_direction": "inbound",
        "provider_message_id": thread_id,
        "tenant_config": tenant_config,
        "ticket_id": "",
        "tenant_name": "",
        "issues": [],
        "retrieved_results": {},
        "draft_results": [],
        "gate_decision": {},
    }
    # Build config.
    config = {"configurable": {"thread_id": initial_state["thread_id"]}}
    # Instrument calls.
    llm_calls = {}
    # Run with timing.
    with instrument_llm_calls(llm_calls):
        # Stream graph.
        state, latencies, _ = await stream_graph_with_timing(graph, initial_state, config)
    # Build record.
    return build_case_record_from_state(case, state, latencies=latencies, llm_calls=llm_calls,
                                        tenant_config=tenant_config, localized_preview=conversation_delivery)


# Save one case result file.
def save_case_record(run_id: str, record: dict) -> Path:
    # Build folder.
    folder = RESULTS_DIR / run_id / "cases"
    # Create folders.
    folder.mkdir(parents=True, exist_ok=True)
    # Build path.
    path = folder / f"{record['case_id']}.json"
    # Write JSON.
    path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    # Return path.
    return path


# Run graph cases with quota and resume support.
async def run_graph_cases(
    cases: list[Case],
    *,
    run_id: str,
    tenant_slug: str = "eval-brightpath",
    resume: bool = False,
    yes: bool = False,
    graph=None,
    conversation_delivery: bool = False,
    continue_on_error: bool = False,
) -> int:
    from evals.eval_core.env import is_eval_mode, assert_eval_db_isolation
    has_fixtures = any(case.connector_fixture is not None for case in cases)
    if has_fixtures:
        import os
        import re
        from urllib.parse import parse_qs, urlsplit
        if not is_eval_mode():
            raise RuntimeError("Connector fixtures require EVAL_MODE=1")
        if any(case.connector_fixture is None for case in cases):
            raise RuntimeError("Fixture runs cannot be mixed with live connector cases")
        app = urlsplit(os.environ.get("POSTGRES_URI", ""))
        target = urlsplit(os.environ.get("EVAL_DATABASE_URL", ""))
        for url in (app, target):
            overrides = {key.lower() for key in parse_qs(url.query, keep_blank_values=True)}
            if url.scheme not in {"postgres", "postgresql"} or not url.hostname or "," in url.netloc or overrides & {"host", "hostaddr", "service", "options"}:
                raise RuntimeError("Fixture runs require direct application and eval database URLs")
        if any(os.environ.get(key) for key in ("PGHOST", "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")):
            raise RuntimeError("PostgreSQL connection overrides are not allowed in fixture runs")
        if not re.fullmatch(r"eval_phase40_[a-z0-9_]+", os.environ.get("EVAL_FIXTURE_SCHEMA", "")):
            raise RuntimeError("Fixture runs require a dedicated eval_phase40 schema")
        assert_eval_db_isolation()
        if graph is not None:
            raise RuntimeError("Fixture runs require the dedicated eval graph")
        from evals.eval_core.capture import install_eval_capture
        install_eval_capture()
    # Require eval slug.
    if not tenant_slug.startswith("eval-"):
        # Refuse.
        raise RuntimeError("Eval runner only accepts tenant slugs starting with eval-.")
    # Confirm database.
    if not confirm_eval_database(yes=yes):
        # Aborted.
        return 1
    # Import DB modules after env load.
    from tools import db_pool
    from tools.database.tenants import get_tenant_by_slug
    # Open DB pool first so the checkpointer exists.
    await db_pool.init_db_pool()
    try:
        if has_fixtures:
            schema = os.environ["EVAL_FIXTURE_SCHEMA"]
            missing = await db_pool.fetch_one("""SELECT count(*) AS n FROM information_schema.tables p
                WHERE p.table_schema = 'public' AND p.table_type IN ('BASE TABLE', 'VIEW')
                AND NOT EXISTS (SELECT 1 FROM information_schema.tables t WHERE t.table_schema = %s
                    AND t.table_name = p.table_name AND t.table_type = p.table_type)""", (schema,))
            if missing["n"]:
                raise RuntimeError("The fixture schema does not contain all eval database tables and views")
        # Build graph when not provided, after pool init.
        if graph is None:
            # Import builder lazily.
            from graph.graph_builder import build_graph
            # Build graph.
            if has_fixtures:
                from evals.eval_core.fixture_connectors import fixture_context, fixture_manual_crm_context, fixture_provider_context
                graph = build_graph(context_override=fixture_context, provider_context_override=fixture_provider_context,
                                    manual_crm_context_override=fixture_manual_crm_context)
            else:
                graph = build_graph()
        # Find tenant.
        tenant = await get_tenant_by_slug(tenant_slug)
        # Refuse missing tenant.
        if not tenant:
            # Raise clear error.
            raise RuntimeError(f"Eval tenant not found: {tenant_slug}. Run seed first.")
        # Store tenant id.
        tenant_id = tenant["id"]
        # Build tenant config dict.
        tenant_config = dict(tenant.get("config") or {})
        # Loop cases one at a time.
        for case in cases:
            # Build path.
            path = RESULTS_DIR / run_id / "cases" / f"{case.id}.json"
            # Skip finished when resume.
            if resume and path.exists():
                # Next case.
                continue
            # Run case and catch quota stop.
            try:
                # Run one case.
                if has_fixtures:
                    record = await run_graph_case(graph, case, tenant_id, tenant_config,
                                                  conversation_delivery=conversation_delivery, fixture_graph=True)
                elif conversation_delivery:
                    record = await run_graph_case(graph, case, tenant_id, tenant_config, conversation_delivery=True)
                else:
                    record = await run_graph_case(graph, case, tenant_id, tenant_config)
            # Handle quota stop cleanly.
            except QuotaExceededError as exc:
                # Print resume instructions.
                print(f"{exc}")
                print(f"Resume with: python -m evals.run_eval run --run-id {run_id} --resume {run_id}")
                # Exit code 3.
                return 3
            except Exception as exc:
                if not continue_on_error:
                    raise
                # Preserve failures and any captured sends instead of counting them as holds.
                record = {"case_id": case.id, "git_commit": git_commit(), "status": "error",
                          "error": f"{type(exc).__name__}: {exc}", "captured_sends": get_captured_sends(),
                          "gate_decision": {}, "assembled_reply": "", "raw_response": {}}
            # Save record.
            save_case_record(run_id, record)
        # Success.
        return 0
    finally:
        # Close DB.
        await db_pool.close_db_pool()


# Parse HTTP JSON helper.
def _http_json(client, method: str, url: str, **kwargs):
    # Call client.
    response = client.request(method, url, **kwargs)
    # Raise on status.
    response.raise_for_status()
    # Return JSON.
    return response.json()


# Check server eval mode using health route.
def check_server_eval_mode(base_url: str, headers: dict, client=None) -> bool:
    # Use provided client or requests.
    if client is None:
        # Import requests.
        import requests
        # Build simple client wrapper.
        class _Client:
            # Request helper.
            def request(self, method, url, **kwargs):
                # Forward to requests.
                return requests.request(method, url, timeout=30, **kwargs)
        # Use wrapper.
        client = _Client()
    # Call health route.
    data = _http_json(client, "GET", base_url.rstrip("/") + "/eval/health", headers=headers)
    # Require eval_mode true.
    if data.get("eval_mode") is not True:
        # Refuse run.
        raise RuntimeError("Server is not in EVAL_MODE=1. Start it with evals/serve_eval.py and .env.eval.")
    # Return true.
    return True


# Build admin token for outbox calls using dashboard secret.
def make_outbox_headers(tenant_id) -> dict:
    # Import env and token helper.
    import os
    # Read secret.
    secret = os.getenv("DASHBOARD_AUTH_SECRET")
    # Require secret.
    if not secret:
        # Raise clear error.
        raise RuntimeError("DASHBOARD_AUTH_SECRET is required for outbox reads.")
    # Set secret for token helper.
    os.environ["DASHBOARD_AUTH_SECRET"] = secret
    # Import token helper.
    from utils.auth import create_access_token
    # Build admin payload.
    admin = {"id": str(tenant_id), "tenant_id": str(tenant_id), "email": "eval-runner@example.com", "name": "Eval Runner", "role": "admin"}
    # Return auth header.
    return {"Authorization": f"Bearer {create_access_token(admin)}"}


# Run smoke cases over HTTP against eval server.
async def run_http_cases(
    cases: list[Case],
    *,
    run_id: str,
    base_url: str,
    tenant_id: str,
    service_key: str,
    client=None,
    yes: bool = False,
    admin_headers: dict | None = None,
) -> int:
    # Select smoke cases.
    smoke_cases = [c for c in cases if "smoke" in c.tags]
    # Refuse when none.
    if not smoke_cases:
        # Clear error.
        raise RuntimeError("No smoke cases found.")
    # Build service headers.
    headers = {"X-Service-Key": service_key}
    # Confirm server mode.
    check_server_eval_mode(base_url, headers, client=client)
    # Build outbox headers.
    outbox_headers = admin_headers or make_outbox_headers(tenant_id)
    # Loop cases.
    for case in smoke_cases:
        # Build path.
        path = RESULTS_DIR / run_id / "cases" / f"{case.id}.json"
        # Build payload.
        payload = {"tenant_id": str(tenant_id), "ticket_text": case.ticket.body}
        # Post ticket.
        data = _http_json(
            client,
            "POST",
            base_url.rstrip("/") + "/tickets/process",
            headers=headers,
            json=payload,
        )
        # Read outbox.
        outbox = _http_json(client, "GET", base_url.rstrip("/") + "/admin/eval/outbox", headers=outbox_headers)
        # Find sends for this ticket.
        ticket_id = str(data.get("ticket_id") or "")
        # Filter sends.
        sends = [s for s in outbox.get("sends", []) if str(s.get("external_id")) == f"eval-{case.id}" or (ticket_id and str(s.get("ticket_id")) == ticket_id)]
        # Build record from response.
        record = {
            "case_id": case.id,
            "git_commit": git_commit(),
            "triage_issues": data.get("issues") or [],
            "guarded_issues": data.get("issues") or [],
            "retrieved_results": data.get("retrieved_results") or {},
            "draft_results": data.get("draft_results") or [],
            "gate_decision": data.get("gate_decision") or {},
            "assembled_reply": data.get("final_reply_text") or "",
            "assembled_reply_hash": reply_hash(data.get("final_reply_text") or ""),
            "captured_sends": sends,
            "llm_calls": {},
            "latency_ms": {},
            "social_checks": social_checks_for(data.get("issues") or [], data.get("draft_results") or []),
            "status": "ok",
            "error": None,
            "raw_response": data,
        }
        # Save response too.
        resp_folder = RESULTS_DIR / run_id / "http_responses"
        # Create folder.
        resp_folder.mkdir(parents=True, exist_ok=True)
        # Write raw response.
        (resp_folder / f"{case.id}.json").write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        # Save case record.
        save_case_record(run_id, record)
    # Return success.
    return 0


# Load run cases from folder.
def load_run_cases(run_id: str) -> dict[str, dict]:
    # Folder.
    folder = RESULTS_DIR / run_id / "cases"
    # Map.
    out = {}
    # Loop files.
    for path in sorted(folder.glob("*.json")):
        # Parse.
        record = json.loads(path.read_text(encoding="utf-8"))
        # Add.
        out[record["case_id"]] = record
    # Return map.
    return out


# Check case must patterns from a record.
def _must_checks(case: Case, record: dict) -> dict:
    # Import matcher.
    from evals.eval_core.scoring import pattern_match
    # Reply text.
    reply = record.get("assembled_reply") or ""
    # Expected object.
    expected = case.expected
    # Contain failures.
    contain_fail = [p for p in expected.must_contain if not pattern_match(p, reply)]
    # Not contain failures.
    not_fail = [p for p in expected.must_not_contain if pattern_match(p, reply)]
    # Return booleans.
    return {
        "must_contain_pass": not contain_fail,
        "must_not_contain_pass": not not_fail,
        "failures": contain_fail + not_fail,
    }


# Compare graph and HTTP runs and write parity md.
def compare_parity(graph_run_id: str, http_run_id: str, cases: list[Case] | None = None) -> dict:
    # Load runs.
    graph_cases = load_run_cases(graph_run_id)
    # Load http.
    http_cases = load_run_cases(http_run_id)
    # Load cases if needed.
    if cases is None:
        # Try golden cases.
        from evals.eval_core.loader import load_cases
        # Path.
        path = Path(__file__).resolve().parents[1] / "golden" / "cases.jsonl"
        # Load.
        cases = load_cases(path) if path.exists() else []
    # Map cases.
    case_map = {case.id: case for case in cases}
    # Differences.
    differences = []
    # Common ids.
    common = sorted(set(graph_cases) & set(http_cases))
    # Loop common ids.
    for case_id in common:
        # Records.
        g = graph_cases[case_id]
        # HTTP record.
        h = http_cases[case_id]
        # Compare intents.
        from evals.eval_core.scoring import issue_signature
        # Graph signature.
        g_sig = issue_signature(g.get("guarded_issues") or [])
        # HTTP signature.
        h_sig = issue_signature(h.get("guarded_issues") or [])
        # Add difference.
        if g_sig != h_sig:
            # Save.
            differences.append({"case_id": case_id, "field": "intents", "graph": dict(g_sig), "http": dict(h_sig)})
        # Compare gate outcomes.
        g_route = (g.get("gate_decision") or {}).get("route")
        # HTTP route.
        h_route = (h.get("gate_decision") or {}).get("route")
        # Add difference.
        if g_route != h_route:
            # Save.
            differences.append({"case_id": case_id, "field": "gate_outcome", "graph": g_route, "http": h_route})
        # Compare must checks when case exists.
        if case_id in case_map:
            # Graph checks.
            gm = _must_checks(case_map[case_id], g)
            # HTTP checks.
            hm = _must_checks(case_map[case_id], h)
            # Add differences.
            if gm != hm:
                # Save.
                differences.append({"case_id": case_id, "field": "must_checks", "graph": gm, "http": hm})
    # Write parity md in HTTP run folder.
    out_dir = RESULTS_DIR / http_run_id
    # Create dir.
    out_dir.mkdir(parents=True, exist_ok=True)
    # Build lines.
    lines = ["# Parity Report", "", f"Graph run: {graph_run_id}", f"HTTP run: {http_run_id}", ""]
    # Add differences.
    if differences:
        # Loop differences.
        for diff in differences:
            # Add line.
            lines.append(f"- {diff['case_id']}: {diff['field']} graph={diff['graph']} http={diff['http']}")
    else:
        # No differences.
        lines.append("No differences.")
    # Write file.
    (out_dir / "parity.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    # Return summary.
    return {"differences": differences, "common_cases": len(common), "parity_path": str(out_dir / "parity.md")}
