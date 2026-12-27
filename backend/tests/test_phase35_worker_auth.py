from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from google.auth.exceptions import RefreshError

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
