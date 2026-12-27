from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError
from httplib2 import Response

import worker
from integrations.slack.client import REAUTH_ERRORS, SlackNeedsReauth


@pytest.mark.asyncio
@pytest.mark.parametrize("error", sorted(REAUTH_ERRORS))
async def test_slack_auth_failure_dead_letters_without_success(monkeypatch, error):
    job = {"id": uuid4(), "tenant_id": uuid4(), "job_type": "slack_review_refresh", "payload": {}}
    monkeypatch.setattr(worker, "_process_slack_review_refresh_job", AsyncMock(side_effect=SlackNeedsReauth(error)))
    dead = AsyncMock()
    done = AsyncMock()
    monkeypatch.setattr(worker, "dead_letter_job", dead)
    monkeypatch.setattr(worker, "mark_job_done", done)
    await worker.process_one_job(None, job)
    dead.assert_awaited_once()
    assert error in dead.await_args.args[2]
    done.assert_not_awaited()


@pytest.mark.asyncio
async def test_gmail_invalid_grant_marks_reauth_and_dead_letters(monkeypatch):
    job = {"id": uuid4(), "tenant_id": uuid4(), "job_type": "gmail_poll", "payload": {}}
    monkeypatch.setattr(worker, "poll_once", AsyncMock(side_effect=RefreshError("invalid_grant")))
    reauth, dead, done = AsyncMock(), AsyncMock(), AsyncMock()
    monkeypatch.setattr(worker, "mark_integration_needs_reauth", reauth)
    monkeypatch.setattr(worker, "dead_letter_job", dead)
    monkeypatch.setattr(worker, "mark_job_done", done)
    await worker.process_one_job(None, job)
    reauth.assert_awaited_once()
    dead.assert_awaited_once()
    done.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [None, RuntimeError("temporary")])
async def test_worker_success_done_transient_retries(monkeypatch, error):
    job = {"id": uuid4(), "tenant_id": uuid4(), "job_type": "gmail_poll", "payload": {}}
    monkeypatch.setattr(worker, "poll_once", AsyncMock(side_effect=error))
    done, retry = AsyncMock(), AsyncMock()
    monkeypatch.setattr(worker, "mark_job_done", done)
    monkeypatch.setattr(worker, "fail_or_dead_letter_job", retry)
    await worker.process_one_job(None, job)
    if error:
        retry.assert_awaited_once()
        done.assert_not_awaited()
    else:
        done.assert_awaited_once()
        retry.assert_not_awaited()

@pytest.mark.asyncio
async def test_gmail_http_401_marks_reauth_and_dead_letters(monkeypatch):
    from googleapiclient.errors import HttpError
    from httplib2 import Response

    job = {"id": uuid4(), "tenant_id": uuid4(), "job_type": "gmail_poll", "payload": {}}
    error = HttpError(Response({"status": "401"}), b'{"error":"unauthorized"}')
    monkeypatch.setattr(worker, "poll_once", AsyncMock(side_effect=error))
    reauth, dead, done = AsyncMock(), AsyncMock(), AsyncMock()
    monkeypatch.setattr(worker, "mark_integration_needs_reauth", reauth)
    monkeypatch.setattr(worker, "dead_letter_job", dead)
    monkeypatch.setattr(worker, "mark_job_done", done)
    await worker.process_one_job(None, job)
    reauth.assert_awaited_once()
    dead.assert_awaited_once()
    done.assert_not_awaited()

@pytest.mark.asyncio
@pytest.mark.parametrize("provider,error", [
    ("gmail", RefreshError("invalid_grant")),
    ("gmail", HttpError(Response({"status": "401"}), b'{"error":"unauthorized"}')),
    ("slack", SlackNeedsReauth("invalid_auth")),
])
async def test_outbound_auth_records_uncertain_before_worker_dead_letter(monkeypatch, provider, error):
    from graph.nodes import auto_send
    from graph.assembler import message_fingerprint

    tenant, ticket, turn = uuid4(), uuid4(), uuid4()
    reply = "Open the Settings page."
    state = {"tenant_id": tenant, "ticket_id": ticket, "turn_id": turn, "turn_revision": 1,
             "source": provider, "external_id": "fixture", "sender": "buyer@example.com",
             "ticket_text": "Help", "final_reply_text": reply, "language": "en",
             "gate_decision": {"route": "auto_send", "draft_hash": message_fingerprint(reply)}}
    monkeypatch.setattr(auto_send.db_pool, "pool", object())
    def assemble(*args, **kwargs):
        kwargs["fingerprints"].append("fixture")
        return reply, None
    monkeypatch.setattr(auto_send, "assemble_ticket_reply", assemble)
    monkeypatch.setattr(auto_send, "reserve_turn_send", AsyncMock(return_value=None))
    finish = AsyncMock(return_value=True)
    monkeypatch.setattr(auto_send, "finish_turn_send", finish)
    sender = AsyncMock()
    sender.send_reply.side_effect = error
    monkeypatch.setattr(auto_send, "get_adapter", lambda *_: sender)
    async def execute(**kwargs):
        await auto_send.auto_send_node(state)
    monkeypatch.setattr(worker, "execute_graph", execute)
    dead, done, reauth = AsyncMock(), AsyncMock(), AsyncMock()
    monkeypatch.setattr(worker, "dead_letter_job", dead)
    monkeypatch.setattr(worker, "mark_job_done", done)
    monkeypatch.setattr(worker, "mark_integration_needs_reauth", reauth)
    job = {"id": uuid4(), "tenant_id": tenant, "job_type": "process_ticket", "payload": {"ticket_text": "Help"}}
    await worker.process_one_job(None, job)
    finish.assert_awaited_once_with(state, reply, None)
    dead.assert_awaited_once()
    done.assert_not_awaited()
    assert reauth.await_count == (provider == "gmail")
    sender.send_reply.assert_awaited_once()

@pytest.mark.asyncio
async def test_graph_preserves_uncertain_delivery_after_auth_failure(monkeypatch):
    from graph import graph_executor
    from integrations.auth_failure import OutboundAuthenticationFailure

    error = OutboundAuthenticationFailure("gmail", "http_401")
    ticket_id, turn_id = uuid4(), uuid4()
    class FakeGraph:
        async def astream(self, *args, **kwargs):
            yield {"ticket_id": ticket_id, "turn_id": turn_id, "turn_revision": 1}
            raise error
    fail_turn, fail_ticket = AsyncMock(), AsyncMock()
    monkeypatch.setattr(graph_executor, "fail_turn", fail_turn)
    monkeypatch.setattr(graph_executor, "mark_ticket_failed", fail_ticket)
    with pytest.raises(OutboundAuthenticationFailure):
        await graph_executor.execute_graph(FakeGraph(), "Help", uuid4())
    fail_turn.assert_not_awaited()
    fail_ticket.assert_not_awaited()


@pytest.mark.asyncio
async def test_gmail_poller_does_not_enqueue_uncertain_auth_delivery(monkeypatch):
    from integrations.gmail import poller
    from integrations.auth_failure import OutboundAuthenticationFailure

    error = OutboundAuthenticationFailure("gmail", "invalid_grant")
    monkeypatch.setattr(poller, "get_gmail_service", AsyncMock(return_value=(object(), {"id": str(uuid4()), "metadata": {}})))
    monkeypatch.setattr(poller, "fetch_unread_messages", AsyncMock(return_value=[{"id": "fixture", "payload": {"headers": []}}]))
    monkeypatch.setattr(poller, "execute_normalized_ticket", AsyncMock(side_effect=error))
    enqueue, pause = AsyncMock(), AsyncMock()
    monkeypatch.setattr(poller, "enqueue_job", enqueue)
    monkeypatch.setattr(poller, "_pause_for_reauth", pause)
    with pytest.raises(OutboundAuthenticationFailure):
        await poller.poll_once(uuid4(), object())
    enqueue.assert_not_awaited()
    pause.assert_awaited_once()

@pytest.mark.asyncio
async def test_legacy_outbound_auth_records_hold_before_dead_letter(monkeypatch):
    from graph.nodes import auto_send
    from graph.assembler import message_fingerprint

    reply = "Open the Settings page."
    state = {"tenant_id": uuid4(), "ticket_id": uuid4(), "source": "gmail", "external_id": "fixture",
             "sender": "buyer@example.com", "ticket_text": "Help", "final_reply_text": reply,
             "language": "en", "gate_decision": {"route": "auto_send", "draft_hash": message_fingerprint(reply)}}
    monkeypatch.setattr(auto_send.db_pool, "pool", object())
    def assemble(*args, **kwargs):
        kwargs["fingerprints"].append("fixture")
        return reply, None
    monkeypatch.setattr(auto_send, "assemble_ticket_reply", assemble)
    monkeypatch.setattr(auto_send, "reserve_outbound", AsyncMock(return_value=None))
    hold, failed = AsyncMock(), AsyncMock()
    monkeypatch.setattr(auto_send, "record_safety_hold", hold)
    monkeypatch.setattr(auto_send, "mark_ticket_send_failed", failed)
    sender = AsyncMock()
    sender.send_reply.side_effect = RefreshError("invalid_grant")
    monkeypatch.setattr(auto_send, "get_adapter", lambda *_: sender)
    async def execute(**kwargs):
        await auto_send.auto_send_node(state)
    monkeypatch.setattr(worker, "execute_graph", execute)
    dead, done, reauth = AsyncMock(), AsyncMock(), AsyncMock()
    monkeypatch.setattr(worker, "dead_letter_job", dead)
    monkeypatch.setattr(worker, "mark_job_done", done)
    monkeypatch.setattr(worker, "mark_integration_needs_reauth", reauth)
    await worker.process_one_job(None, {"id": uuid4(), "tenant_id": state["tenant_id"], "job_type": "process_ticket", "payload": {"ticket_text": "Help"}})
    hold.assert_awaited_once_with(state["ticket_id"], state["tenant_id"], ["delivery_uncertain"], manual=True)
    failed.assert_awaited_once()
    reauth.assert_awaited_once()
    dead.assert_awaited_once()
    done.assert_not_awaited()
