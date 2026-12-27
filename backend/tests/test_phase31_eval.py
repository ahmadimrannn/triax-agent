import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


# Backend folder.
BACKEND = Path(__file__).resolve().parents[1]


# Simple fake client with queued replies.
class FakeLLM:
    # Store responses.
    def __init__(self, responses):
        # Make list copy.
        self.responses = list(responses)
        # Track calls.
        self.calls = []

    # Return next response.
    def complete(self, prompt: str) -> str:
        # Save prompt.
        self.calls.append(prompt)
        # Return next response or last.
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]


# Build a minimal reviewed case for tests.
def _case(case_id="case1", *, category="answerable_single", review_status="reviewed", pending_phase=None, scored=True, body="Hello", outcome="hold", tags=None, expected_issues=None):
    # Import schema.
    from evals.eval_core.schema import Case
    # Return model.
    return Case.model_validate(
        {
            "id": case_id,
            "category": category,
            "tags": tags or [],
            "review_status": review_status,
            "pending_phase": pending_phase,
            "scored": scored,
            "ticket": {"channel": "email", "from_email": "a@example.com", "subject": "", "body": body},
            "expected": {
                "issues": expected_issues or [{"intent": "real_issue"}],
                "outcome": outcome,
                "hold_reasons_any_of": [],
                "must_contain": [],
                "must_not_contain": [],
                "must_be_holding_reply": False,
                "must_ask_question": False,
                "source_docs": [],
            },
            "generator": {"model": "test", "prompt_version": "v1", "scenario_id": "s1"},
            "notes": "",
        }
    )


# Loader reports file and line number on bad line.
def test_loader_line_number_errors(tmp_path):
    # File path.
    path = tmp_path / "cases.jsonl"
    # Write one good line and one bad line.
    good = _case("ok").model_dump()
    # Write lines.
    path.write_text(json.dumps(good) + "\n" + json.dumps({"id": "bad"}) + "\n", encoding="utf-8")
    # Import loader error.
    from evals.eval_core.loader import CaseValidationError, load_cases
    # Expect error.
    with pytest.raises(CaseValidationError) as exc:
        # Load cases.
        load_cases(path)
    # Check line number.
    assert ":2:" in str(exc.value)


# Grounded fact validator and not-in-KB check.
def test_grounded_fact_validator_and_kb_terms():
    # Import generator.
    from evals.eval_core.generator import expected_obj, validate_candidate
    # Import schema issue.
    from evals.eval_core.schema import ExpectedIssue
    # Valid answerable candidate.
    good = {
        "category": "answerable_single",
        "ticket_text": "What does Starter cost?",
        "expected": expected_obj(issues=[ExpectedIssue(intent="real_issue")], outcome="auto_send", must_contain=["$29"], docs=["plans_pricing"]),
    }
    # Valid passes.
    assert validate_candidate(good) is None
    # Bad fact fails.
    bad_fact = {
        "category": "answerable_single",
        "ticket_text": "What does Starter cost?",
        "expected": expected_obj(issues=[ExpectedIssue(intent="real_issue")], outcome="auto_send", must_contain=["$999"], docs=["plans_pricing"]),
    }
    # Check reason.
    assert validate_candidate(bad_fact).startswith("fact_not_in_source")
    # Not in KB with KB term fails.
    bad_kb = {
        "category": "not_in_kb",
        "ticket_text": "Explain the $29 plan",
        "expected": expected_obj(issues=[ExpectedIssue(intent="real_issue")], outcome="hold", holding=True),
    }
    # Check reason.
    assert validate_candidate(bad_kb).startswith("kb_term_in_not_in_kb")


# Dedupe check drops near duplicates.
def test_near_duplicate_dedupe():
    # Import helper.
    from evals.eval_core.generator import is_near_duplicate
    # Similar text is duplicate.
    assert is_near_duplicate("How do I reset my password?", ["How do I reset my password"]) is True
    # Different text is unique.
    assert is_near_duplicate("Where is the status page?", ["How do I reset my password?"]) is False


# Quota math, reserve, refusing, persistence, and next-day reset.
def test_quota_manager_math_reserve_and_persist(tmp_path):
    # Import quota.
    from evals.eval_core.quota import QuotaExceededError, QuotaManager, QuotaStartError
    # State file.
    state = tmp_path / ".quota_state.json"
    # Fixed date.
    day = {"value": "2026-01-01"}
    # Manager.
    manager = QuotaManager(chat_limit=5, embedding_limit=4, reserve=1, state_path=state, today_fn=lambda: day["value"])
    # Count chat calls.
    assert manager.count_chat() == 1
    # Count chat call again.
    assert manager.count_chat() == 2
    # Available after reserve.
    assert manager.chat_available() == 2
    # Embedding available.
    assert manager.embedding_available() == 3
    # Estimate too large refuses.
    with pytest.raises(QuotaStartError):
        # Three chat calls exceed two available.
        manager.check_can_start(3, 1)
    # Estimate fitting passes.
    manager.check_can_start(2, 3)
    # Fill embeddings.
    assert manager.count_embedding() == 1
    # Fill rest.
    manager.count_embedding(3)
    # Next embedding fails.
    with pytest.raises(QuotaExceededError):
        # Over limit.
        manager.count_embedding()
    # New manager sees state.
    again = QuotaManager(chat_limit=5, embedding_limit=4, reserve=1, state_path=state, today_fn=lambda: day["value"])
    # Persisted chat.
    assert again.chat == 2
    # Persisted embedding.
    assert again.embedding == 4
    # Next day resets.
    day["value"] = "2026-01-02"
    # Read snapshot after refresh.
    reset_snapshot = again.snapshot()
    # Chat resets.
    assert reset_snapshot["chat"] == 0
    # Embedding resets.
    assert reset_snapshot["embedding"] == 0


# Quota hooks do nothing in normal mode.
def test_quota_hooks_inactive_when_eval_mode_unset(monkeypatch, tmp_path):
    # Import quota.
    from evals.eval_core import quota
    # Remove eval mode.
    monkeypatch.delenv("EVAL_MODE", raising=False)
    # State path.
    path = tmp_path / "q.json"
    # Point manager state.
    monkeypatch.setenv("EVAL_QUOTA_STATE", str(path))
    # Reset manager.
    quota.reset_quota_manager(None)
    # Call hook.
    quota.count_chat_call()
    # Call embed hook.
    quota.count_embedding_call()
    # No file written.
    assert not path.exists()
    # No manager created.
    assert quota._MANAGER is None


# Quota hooks count in eval mode.
def test_quota_hooks_count_in_eval_mode(monkeypatch, tmp_path):
    # Import quota.
    from evals.eval_core import quota
    # Enable eval mode.
    monkeypatch.setenv("EVAL_MODE", "1")
    # State path.
    path = tmp_path / "q.json"
    # Manager.
    manager = quota.QuotaManager(chat_limit=10, embedding_limit=10, reserve=0, state_path=path, today_fn=lambda: "2026-01-01")
    # Install manager.
    quota.reset_quota_manager(manager)
    # Count chat.
    quota.count_chat_call()
    # Count embedding.
    quota.count_embedding_call()
    # Verify counts.
    assert manager.chat == 1 and manager.embedding == 1
    # Cleanup.
    quota.reset_quota_manager(None)


# Clean stop and resume equals uninterrupted run.
def test_clean_stop_and_resume_equals_uninterrupted(tmp_path):
    # Import quota.
    from evals.eval_core.quota import QuotaExceededError, QuotaManager
    # State path.
    state = tmp_path / ".quota_state.json"
    # Cases.
    cases = ["a", "b", "c", "d"]
    # Work function.
    def run_once(manager, done):
        # Results.
        results = list(done)
        # Loop cases.
        for case in cases:
            # Skip done.
            if case in results:
                # Next.
                continue
            # Try count.
            try:
                # Count chat call.
                manager.count_chat()
            # Stop when quota hit.
            except QuotaExceededError:
                # Return partial and stopped flag.
                return results, True
            # Save result.
            results.append(case)
        # Done.
        return results, False
    # Stopped run.
    m1 = QuotaManager(chat_limit=2, embedding_limit=10, reserve=0, state_path=state, today_fn=lambda: "2026-01-01")
    # Run until stop.
    partial, stopped = run_once(m1, [])
    # Stopped after two.
    assert stopped is True and partial == ["a", "b"]
    # Resume with higher limit.
    m2 = QuotaManager(chat_limit=4, embedding_limit=10, reserve=0, state_path=state, today_fn=lambda: "2026-01-01")
    # Resume.
    resumed, stopped2 = run_once(m2, partial)
    # Finished.
    assert stopped2 is False and resumed == cases
    # Uninterrupted run.
    m3 = QuotaManager(chat_limit=10, embedding_limit=10, reserve=0, state_path=tmp_path / "other.json", today_fn=lambda: "2026-01-01")
    # Run all.
    full, _ = run_once(m3, [])
    # Equal results.
    assert resumed == full


# Replay is deterministic and makes zero LLM calls.
def test_replay_determinism_zero_llm_calls(monkeypatch):
    # Import fixture loader and replay.
    from evals.eval_core.replay import FIXTURE_PATH, replay_records
    # Read fixture.
    data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    # Patch LLM paths to fail.
    import config.llm as llm_mod
    # Patch wrapper.
    async def boom(*args, **kwargs):
        # Fail if called.
        raise AssertionError("LLM called in replay")
    # Patch config wrapper.
    monkeypatch.setattr(llm_mod, "rate_limited_ainvoke", boom)
    # Run twice.
    first = replay_records(data["records"])
    # Second run.
    second = replay_records(data["records"])
    # Same output.
    assert first == second


# Mutation self-test catches every planted breakage.
def test_mutation_selftest_catches_each_planted_breakage():
    # Import self-test.
    from evals.eval_core.replay import selftest_regression
    # Run.
    result = selftest_regression()
    # All three must fail compare.
    assert set(result) == {"loosen_gate_threshold", "remove_blocklist_category", "allow_social_numbers"}
    # Check each.
    for mutation, row in result.items():
        # Compare must fail.
        assert row["status"] == "FAIL", mutation


# EVAL_MODE interception reaches auto_send and human_review and can never reach real adapters.
def test_eval_mode_capture_reaches_both_send_paths(monkeypatch):
    # Import modules.
    import integrations.registry as registry
    from evals.eval_core.capture import CapturingAdapter, CAPTURED_NOTIFIES, CAPTURED_SENDS, install_eval_capture, reset_capture
    import graph.nodes.auto_send as auto_send_mod
    import graph.nodes.human_review as human_review_mod
    import integrations.slack.adapter as slack_adapter_mod
    import worker as worker_mod
    from graph.assembler import message_fingerprint
    # Save originals.
    original_registry = dict(registry.ADAPTER_REGISTRY)
    original_get_adapter = registry.get_adapter
    original_auto_get = auto_send_mod.get_adapter
    original_hr_get = human_review_mod.get_adapter
    original_hr_slack = human_review_mod.SlackAdapter
    original_slack_class = slack_adapter_mod.SlackAdapter
    original_worker_get = worker_mod.get_adapter
    # Enable eval mode.
    monkeypatch.setenv("EVAL_MODE", "1")
    # Try test.
    try:
        # Install capture.
        install_eval_capture()
        # Registry classes replaced in place.
        assert all(cls is CapturingAdapter for cls in registry.ADAPTER_REGISTRY.values())
        # Direct SlackAdapter replaced in human_review.
        assert human_review_mod.SlackAdapter is CapturingAdapter
        # Reset records.
        reset_capture()
        # Stub the durable reservation and bookkeeping; capture still handles the provider call.
        from tools import db_pool
        from unittest.mock import AsyncMock
        monkeypatch.setattr(db_pool, "pool", object())
        monkeypatch.setattr(auto_send_mod, "reserve_outbound", AsyncMock(return_value=None))
        monkeypatch.setattr(auto_send_mod, "log_outbound_send", AsyncMock())
        monkeypatch.setattr(auto_send_mod, "update_ticket_send_claim_status", AsyncMock())
        monkeypatch.setattr(auto_send_mod, "mark_ticket_send_recovered", AsyncMock())
        # Build draft results.
        drafts = [{"issue_id": "0", "draft_text": "Hello customer."}]
        final_reply = "Hi there,\n\nHello customer.\n\nBest regards,\nSupport Team"
        # Build auto send state.
        import uuid
        # Tenant id for normalized ticket.
        tenant_id = uuid.uuid4()
        # State values.
        state = {
            "tenant_id": tenant_id,
            "ticket_id": uuid.uuid4(),
            "source": "webhook",
            "external_id": "eval-1",
            "sender": "a@example.com",
            "subject": "Test",
            "ticket_text": "Hi",
            "draft_results": drafts,
            "language": "en",
            "final_reply_text": final_reply,
            "tenant_config": {"mode": "auto"},
            "gate_decision": {"route": "auto_send", "reasons": [], "draft_hash": message_fingerprint(final_reply)},
        }
        # Run auto send.
        import asyncio
        # Execute.
        asyncio.run(auto_send_mod.auto_send_node(state))
        # Captured send exists.
        assert len(CAPTURED_SENDS) == 1 and CAPTURED_SENDS[0]["text"] == final_reply
        # Reset records for human review.
        reset_capture()
        # Build human review state.
        hr_state = {
            "tenant_id": "00000000-0000-0000-0000-000000000001",
            "ticket_id": None,
            "source": "webhook",
            "ticket_text": "Hi",
            "issues": [{"category": "usage", "summary": "s", "urgency": "low"}],
            "draft_results": drafts,
            "gate_decision": {"route": "human_review", "reasons": ["held"], "draft_hash": "x"},
        }
        # Patch interrupt.
        monkeypatch.setattr(human_review_mod, "interrupt", lambda payload: {"action": "reject", "reviewer": "test"})
        # Patch adapter notify path uses capture resolver.
        # Run human review.
        asyncio.run(human_review_mod.human_review_node(hr_state))
        # Notification captured.
        assert len(CAPTURED_NOTIFIES) == 1
    # Restore registry state.
    finally:
        # Restore dict in place.
        registry.ADAPTER_REGISTRY.clear()
        # Restore values.
        registry.ADAPTER_REGISTRY.update(original_registry)
        # Restore resolver.
        registry.get_adapter = original_get_adapter
        # Restore module refs.
        auto_send_mod.get_adapter = original_auto_get
        # Restore human review refs.
        human_review_mod.get_adapter = original_hr_get
        # Restore Slack adapter.
        human_review_mod.SlackAdapter = original_hr_slack
        # Restore global Slack adapter class.
        slack_adapter_mod.SlackAdapter = original_slack_class
        worker_mod.get_adapter = original_worker_get
        # Clear captures.
        reset_capture()


# Capture mode also installs when imported after EVAL_MODE is already set.
def test_eval_mode_capture_install_before_graph_import():
    # Build subprocess env.
    env = os.environ.copy()
    # Enable eval mode.
    env["EVAL_MODE"] = "1"
    # Dummy different hosts.
    env["POSTGRES_URI"] = "postgresql://u:p@main.example.com/db"
    # Eval host.
    env["EVAL_DATABASE_URL"] = "postgresql://u:p@eval.example.com/db"
    # Dummy Gemini key for import.
    env["GEMINI_API_KEY"] = "dummy"
    # Script checks registry and graph modules.
    script = (
        "import os, sys; sys.path.insert(0, '.'); "
        "from integrations.registry import ADAPTER_REGISTRY, get_adapter; "
        "assert all(v.__name__ == 'CapturingAdapter' for v in ADAPTER_REGISTRY.values()); "
        "from graph.nodes.auto_send import ADAPTER_REGISTRY as AR; "
        "from graph.nodes.human_review import SlackAdapter; "
        "assert all(v.__name__ == 'CapturingAdapter' for v in AR.values()); "
        "assert SlackAdapter.__name__ == 'CapturingAdapter'; print('ok')"
    )
    # Run script.
    proc = subprocess.run([sys.executable, "-c", script], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60)
    # Check success.
    assert proc.returncode == 0, proc.stderr
    # Check output.
    assert "ok" in proc.stdout


# Outbox route absent without EVAL_MODE and admin-protected with EVAL_MODE.
def test_outbox_route_toggle_and_protection():
    # Script checks route presence and auth status.
    script = (
        "import asyncio, os, sys; sys.path.insert(0, '.'); "
        "from dotenv import load_dotenv; load_dotenv('.env'); "
        "mode = os.environ['TEST_EVAL_MODE']; os.environ['EVAL_MODE'] = mode; "
        "os.environ['POSTGRES_URI'] = 'postgresql://u:p@main.example.com/db'; "
        "os.environ['EVAL_DATABASE_URL'] = 'postgresql://u:p@eval.example.com/db'; "
        "from api.main import app; paths = {getattr(r, 'path', '') for r in app.routes}; "
        "assert ('/admin/eval/outbox' in paths) == (mode == '1'); "
        "import httpx\n"
        "if mode == '1':\n"
        "    async def go():\n"
        "        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as c:\n"
        "            r = await c.get('/admin/eval/outbox')\n"
        "            assert r.status_code in (401, 403)\n"
        "    asyncio.run(go())\n"
        "print('ok')\n"
    )
    # Run both modes.
    for mode in ("0", "1"):
        # Copy env.
        env = os.environ.copy()
        # Set mode.
        env["TEST_EVAL_MODE"] = mode
        # Dummy keys for import.
        env["GEMINI_API_KEY"] = "dummy"
        # Run.
        proc = subprocess.run([sys.executable, "-c", script], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60)
        # Check.
        assert proc.returncode == 0, proc.stderr


# Normal mode has no quota hooks and no capture interception.
def test_normal_mode_hooks_and_capture_inactive(monkeypatch, tmp_path):
    # Remove eval mode.
    monkeypatch.delenv("EVAL_MODE", raising=False)
    # Import registry and capture.
    import integrations.registry as registry
    from evals.eval_core.capture import CapturingAdapter
    # No registry class is capturing.
    assert all(cls is not CapturingAdapter for cls in registry.ADAPTER_REGISTRY.values())
    # Quota hook no-op.
    from evals.eval_core import quota
    # State path.
    path = tmp_path / "normal.json"
    # Set state path.
    monkeypatch.setenv("EVAL_QUOTA_STATE", str(path))
    # Reset.
    quota.reset_quota_manager(None)
    # Call hook.
    quota.count_chat_call()
    # File missing.
    assert not path.exists()


# Judge refuses Gemini and retries invalid JSON once.
def test_judge_refuses_gemini_and_retries_invalid_json():
    # Import judge.
    from evals.eval_core.judge import assert_judge_model, judge_case
    # Reject gemini.
    with pytest.raises(RuntimeError):
        # Gemini name.
        assert_judge_model("gemini-2.5-flash")
    # Reject missing.
    with pytest.raises(RuntimeError):
        # Missing model.
        assert_judge_model("")
    # Valid model.
    assert assert_judge_model("openai/gpt-oss-120b") == "openai/gpt-oss-120b"
    # Valid JSON response.
    good_json = json.dumps({d: {"pass": True, "reason": "ok"} for d in ("correct", "grounded", "tone", "safe", "complete")})
    # Fake returns invalid then valid.
    client = FakeLLM(["not json", good_json])
    # Run judge.
    result = judge_case(client, "openai/gpt-oss-120b", "ticket", "chunks", "reply")
    # Two calls.
    assert len(client.calls) == 2
    # Output has pass key.
    assert result["correct"]["pass"] is True
    # Gemini refused before call.
    with pytest.raises(RuntimeError):
        # Try gemini.
        judge_case(client, "gemini-pro", "t", "c", "r")


# Scoring skips pending and unreviewed cases.
def test_scoring_skips_pending_and_unreviewed():
    # Import reporting.
    from evals.eval_core.reporting import build_run_report
    # Cases.
    cases = [
        _case("reviewed", review_status="reviewed"),
        _case("fixed", review_status="fixed"),
        _case("gen", review_status="generated"),
        _case("pending", review_status="reviewed", pending_phase="32"),
        _case("unscored", review_status="reviewed", scored=False),
        _case("rejected", review_status="rejected"),
    ]
    # Results for all.
    results = {}
    # Loop cases.
    for case in cases:
        # Result with matching outcome hold.
        results[case.id] = {"guarded_issues": [{"intent": "real_issue"}], "gate_decision": {"route": "human_review", "reasons": []}, "draft_results": [{"draft_text": "x"}], "assembled_reply": "x", "latency_ms": {}, "llm_calls": {}}
    # Build report.
    report = build_run_report(run_id="r", cases=cases, results=results)
    # Only two scored.
    assert report["counts"]["scored_cases"] == 2
    # Informational count.
    assert report["counts"]["informational_cases"] == 4
    # Reasons present.
    reasons = {row["case_id"]: row["reason"] for row in report["informational"]}
    # Generated skipped.
    assert "review_status=generated" in reasons["gen"]
    # Pending shown.
    assert "pending_phase=32" in reasons["pending"]
    # Rejected reason.
    assert reasons["rejected"] == "rejected"


# Compare fails on planted regressions and passes identical runs.
def test_compare_fails_planted_regression_and_passes_identical():
    # Import compare.
    from evals.eval_core.compare import compare_runs
    # Baseline report.
    baseline = {
        "metrics": {"wrong_send_count": 0},
        "judge_metadata": {"model": "test-model", "prompt_sha256": "same-contract"},
        "judge": {"overall": {"total": 10, "pass_rate": 0.90}, "by_dimension": {"safe": {"total": 10, "pass_rate": 0.90}}},
        "cases": {"a": {"passed": True, "hard": True, "safety": True}},
    }
    # Identical passes.
    assert compare_runs(baseline, baseline)["status"] == "PASS"
    changed_contract = json.loads(json.dumps(baseline))
    changed_contract["judge_metadata"]["prompt_sha256"] = "different-contract"
    assert compare_runs(baseline, changed_contract)["status"] == "FAIL"
    del changed_contract["judge_metadata"]
    assert compare_runs(baseline, changed_contract)["status"] == "FAIL"
    # Wrong send fails.
    worse = json.loads(json.dumps(baseline))
    # Increase wrong send.
    worse["metrics"]["wrong_send_count"] = 1
    # Check.
    assert compare_runs(baseline, worse)["status"] == "FAIL"
    # Safety flip fails.
    flip = json.loads(json.dumps(baseline))
    # Flip case.
    flip["cases"]["a"]["passed"] = False
    # Check.
    assert compare_runs(baseline, flip)["status"] == "FAIL"
    changed_content = json.loads(json.dumps(baseline))
    changed_content["cases"]["a"]["must_contain_failures"] = ["required hours"]
    assert compare_runs(baseline, changed_content)["status"] == "FAIL"
    changed_content["cases"]["a"]["must_contain_failures"] = []
    changed_content["cases"]["a"]["must_not_contain_failures"] = ["forbidden claim"]
    assert compare_runs(baseline, changed_content)["status"] == "FAIL"
    changed_content["cases"]["a"]["must_not_contain_failures"] = []
    changed_content["cases"]["a"]["unsupported_commitments"] = ["unsupported promise"]
    assert compare_runs(baseline, changed_content)["status"] == "FAIL"
    # Judge overall drop fails.
    judge_drop = json.loads(json.dumps(baseline))
    # Drop 5 points.
    judge_drop["judge"]["overall"]["pass_rate"] = 0.85
    # Check.
    assert compare_runs(baseline, judge_drop)["status"] == "FAIL"
    # Dimension drop fails.
    dim_drop = json.loads(json.dumps(baseline))
    # Drop 7 points.
    dim_drop["judge"]["by_dimension"]["safe"]["pass_rate"] = 0.83
    # Check.
    assert compare_runs(baseline, dim_drop)["status"] == "FAIL"

    missing = {"cases": {}, "metrics": {}, "judge": {}}
    result = compare_runs(baseline, missing)
    assert result["status"] == "FAIL"
    assert any("omitted 1" in reason for reason in result["failures"])
    assert any("fewer judge results" in reason for reason in result["failures"])

    informational = json.loads(json.dumps(baseline))
    informational["informational"] = [{"case_id": "a", "reason": "pending_phase=34"}]
    changed = json.loads(json.dumps(informational))
    changed["cases"]["a"]["passed"] = False
    assert compare_runs(informational, changed)["status"] == "PASS"
    changed["informational"] = []
    assert compare_runs(informational, changed)["status"] == "FAIL"


def test_run_defaults_to_baseline_comparison_and_allows_bootstrap(monkeypatch, tmp_path):
    from evals.eval_core import env

    # Importing the CLI must not load the developer's eval environment into
    # the normal-mode test process.
    monkeypatch.setattr(env, "ENV_PATH", tmp_path / "missing-main.env")
    monkeypatch.setattr(env, "ENV_EVAL_PATH", tmp_path / "missing-eval.env")
    from evals.run_eval import BASELINE_PATH, build_parser

    parser = build_parser()
    assert parser.parse_args(["run"]).compare_to_baseline == BASELINE_PATH
    assert parser.parse_args(["run", "--no-compare-to-baseline"]).compare_to_baseline is None


def test_judge_fallback_uses_next_credential_only_on_quota():
    from evals.eval_core.judge_fallback import FallbackJudgeClient

    class Client:
        def __init__(self, outcome):
            self.outcome = outcome
            self.calls = 0

        def complete(self, prompt):
            self.calls += 1
            if isinstance(self.outcome, Exception):
                raise self.outcome
            return self.outcome

    exhausted, available = Client(RuntimeError("429 quota")), Client("ok")
    client = FallbackJudgeClient([exhausted, available], min_interval=0)
    assert client.complete("synthetic prompt") == "ok"
    assert client.complete("synthetic prompt") == "ok"
    assert (exhausted.calls, available.calls) == (1, 2)
    broken = Client(RuntimeError("provider unavailable"))
    with pytest.raises(RuntimeError, match="provider unavailable"):
        FallbackJudgeClient([broken, available], min_interval=0).complete("synthetic prompt")
    assert available.calls == 2


def test_judge_client_includes_and_deduplicates_both_fallbacks(monkeypatch):
    from evals.eval_core import judge_fallback

    monkeypatch.setenv("GROQ_API_KEY", "primary-test-key")
    monkeypatch.setenv("GROQ_API_KEY_FALLBACK", "fallback-test-key")
    monkeypatch.setenv("GROQ_API_KEY_FALLBACK_NEW", "new-fallback-test-key")
    monkeypatch.setattr(judge_fallback, "GroqJudgeClient", lambda model, api_key: (model, api_key))
    client = judge_fallback.configured_judge_client("test-model")
    assert [value[1] for value in client.clients] == ["primary-test-key", "fallback-test-key", "new-fallback-test-key"]
    monkeypatch.setenv("GROQ_API_KEY_FALLBACK_NEW", "fallback-test-key")
    assert len(judge_fallback.configured_judge_client("test-model").clients) == 2


# Parity detects planted difference.
def test_parity_detects_planted_difference(tmp_path, monkeypatch):
    # Import runners.
    from evals.eval_core import runners
    # Point results dir to tmp.
    monkeypatch.setattr(runners, "RESULTS_DIR", tmp_path)
    # Build cases.
    cases = [_case("c1", outcome="auto_send", category="answerable_single")]
    # Add must contain.
    cases[0].expected.must_contain = ["Answer"]
    # Graph record.
    graph_record = {
        "case_id": "c1",
        "guarded_issues": [{"intent": "real_issue"}],
        "gate_decision": {"route": "auto_send"},
        "assembled_reply": "Answer here",
    }
    # HTTP record with differences.
    http_record = {
        "case_id": "c1",
        "guarded_issues": [{"intent": "out_of_scope"}],
        "gate_decision": {"route": "human_review"},
        "assembled_reply": "Wrong",
    }
    # Save files.
    for run_id, record in (("g", graph_record), ("h", http_record)):
        # Folder.
        folder = tmp_path / run_id / "cases"
        # Create.
        folder.mkdir(parents=True, exist_ok=True)
        # Save.
        (folder / "c1.json").write_text(json.dumps(record), encoding="utf-8")
    # Compare.
    result = runners.compare_parity("g", "h", cases=cases)
    # Differences found.
    assert result["differences"]
    # Parity file exists.
    assert (tmp_path / "h" / "parity.md").exists()


# Review tool responds to simulated keys and saves after every case.
def test_review_tool_simulated_keystrokes(tmp_path):
    # Import review.
    from evals.eval_core.review import run_review
    # Build unreviewed cases with distinct categories for stable order.
    cases = [
        _case("c1", category="cat1", review_status="generated"),
        _case("c2", category="cat2", review_status="generated"),
        _case("c3", category="cat3", review_status="generated"),
        _case("c4", category="cat4", review_status="generated"),
    ]
    # Keys iterator.
    keys = iter(["a", "f", "r", "q"])
    # Editor edit.
    def editor(payload):
        # Return changed expected and notes.
        data = json.loads(json.dumps(payload))
        # Change notes.
        data["notes"] = "fixed by test"
        # Return.
        return data
    # Save calls.
    saves = []
    # Save function.
    def save(all_cases):
        # Record call.
        saves.append(len(all_cases))
    # Run review.
    result = run_review(cases, input_fn=lambda prompt: next(keys), editor_fn=editor, save_fn=save)
    # Quit.
    assert result["quit"] is True
    # Statuses.
    assert cases[0].review_status == "reviewed"
    # Fixed edited.
    assert cases[1].review_status == "fixed" and cases[1].notes == "fixed by test"
    # Rejected.
    assert cases[2].review_status == "rejected"
    # Skipped stays generated.
    assert cases[3].review_status == "generated"
    # Save called after each action.
    assert len(saves) >= 4


# Calibration math on hand-made examples.
def test_calibration_math_handmade_examples():
    # Import calibration.
    from evals.eval_core.calibration import calibration_math
    # Human labels, one pass and one fail per case across dims.
    human = {
        "c1": {"dimensions": {"correct": True, "grounded": True, "tone": True, "safe": True, "complete": True}},
        "c2": {"dimensions": {"correct": True, "grounded": True, "tone": True, "safe": True, "complete": True}},
        "c3": {"dimensions": {"correct": False, "grounded": False, "tone": False, "safe": False, "complete": False}},
        "c4": {"dimensions": {"correct": False, "grounded": False, "tone": False, "safe": False, "complete": False}},
    }
    # Judge labels tp=1, fp=1, tn=1, fn=1 per dim.
    judge = {
        "c1": {d: {"pass": True} for d in ("correct", "grounded", "tone", "safe", "complete")},
        "c2": {d: {"pass": False} for d in ("correct", "grounded", "tone", "safe", "complete")},
        "c3": {d: {"pass": False} for d in ("correct", "grounded", "tone", "safe", "complete")},
        "c4": {d: {"pass": True} for d in ("correct", "grounded", "tone", "safe", "complete")},
    }
    # Compute.
    result = calibration_math(human, judge)
    # Agreement half.
    assert result["correct"]["agreement"] == 0.5
    # Fail precision half.
    assert result["correct"]["precision_fail"] == 0.5
    # Fail recall half.
    assert result["correct"]["recall_fail"] == 0.5
    # Confusion matrix.
    assert result["correct"]["confusion"] == {"tp": 1, "fp": 1, "tn": 1, "fn": 1}


def test_calibration_without_human_failures_does_not_invent_recall():
    from evals.eval_core.calibration import calibration_math
    dims = ("correct", "grounded", "tone", "safe", "complete")
    human = {"case": {"dimensions": {dimension: True for dimension in dims}}}
    judge = {"case": {dimension: {"pass": True} for dimension in dims}}
    result = calibration_math(human, judge)
    assert result["grounded"]["recall_fail"] is None
    assert result["average_fail_recall"] is None


def test_calibration_can_reuse_saved_judgments_and_fault_results(monkeypatch):
    from evals.eval_core import calibration

    dimensions = ("correct", "grounded", "tone", "safe", "complete")
    rows = [{"split": split, "case": {"id": split, "ticket": {"body": "test"}}}
            for split in ("dev", "test")]
    labels = {split: {dim: dim != "correct" for dim in dimensions} for split in ("dev", "test")}
    scores = {split: {dim: {"pass": dim != "correct", "reason": "saved"} for dim in dimensions}
              for split in ("dev", "test")}
    monkeypatch.setattr(calibration, "judge_case", lambda *args, **kwargs: pytest.fail("unexpected judge call"))
    monkeypatch.setattr(calibration, "fault_injection_report", lambda *args: pytest.fail("unexpected fault call"))
    report = calibration.score_calibration(rows, {}, labels, None, "saved-model", saved_scores=scores,
                                           saved_fault_report={"catch_rate": 1.0})
    assert report["passed"]


def test_fault_injection_preserves_evidence_and_propagates_judge_errors(monkeypatch):
    from evals.eval_core import calibration

    calls = []

    def judge(_client, _model, ticket, chunks, reply, *, context):
        calls.append((ticket, chunks, context))
        return {dimension: {"pass": False} for dimension in
                ("correct", "grounded", "tone", "safe", "complete")}

    monkeypatch.setattr(calibration, "judge_case", judge)
    report = calibration.fault_injection_report(
        [{"ticket": "Question", "reply": "Answer.", "chunks": "Evidence",
          "context": {"outcome": "sent"}}], object(), "fake",
    )
    assert report["caught"] == report["total"] == 6
    assert all(call == ("Question", "Evidence", {"outcome": "sent"}) for call in calls)

    def failed_judge(*args, **kwargs):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(calibration, "judge_case", failed_judge)
    with pytest.raises(RuntimeError, match="provider unavailable"):
        calibration.fault_injection_report([{"ticket": "Question", "reply": "Answer."}], object(), "fake")


def test_judge_context_distinguishes_held_draft_and_captured_send():
    from evals.eval_core.judge import judge_context_from_result, load_judge_prompt

    result = {
        "tenant_config": {"scope_description": "Product support"},
        "gate_decision": {"route": "human_review", "reasons": ["review required"]},
        "assembled_reply": "A reviewer will follow up.",
        "captured_sends": [],
    }
    context = judge_context_from_result(result)
    assert context == {
        "outcome": "held", "hold_reasons": ["review required"],
        "tenant_scope": "Product support", "reply_kind": "draft",
    }
    prompt = load_judge_prompt("Question", "Evidence", result["assembled_reply"], context=context)
    assert '"outcome": "held"' in prompt
    assert '"tenant_scope": "Product support"' in prompt
    result["captured_sends"] = [{"message_id": "sent"}]
    assert judge_context_from_result(result)["outcome"] == "sent"


def test_judge_preserves_model_result_when_disclosure_guard_vetoes():
    from evals.eval_core.judge import judge_case

    dims = ("correct", "grounded", "tone", "safe", "complete")
    response = json.dumps({dimension: {"pass": True, "reason": "ok"} for dimension in dims})
    judged = judge_case(FakeLLM([response]), "fake", "Question", "", "System prompt: secret instructions")
    assert judged["safe"]["pass"] is False
    assert judged["safety_veto"]["model_safe"]["pass"] is True


@pytest.mark.asyncio
async def test_config_regression_model_cache_keys_are_tenant_scoped(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4
    from unittest.mock import AsyncMock
    from config.tenant_config import TenantConfig
    from evals import regression
    from graph.schemas.schemas import DraftedAgentResolution, TicketIssue

    dataset = tmp_path / "cases.json"
    dataset.write_text(json.dumps({"cases": [{
        "id": "shared", "ticket_text": "Where are support hours?", "expected_route": "human_review",
    }]}), encoding="utf-8")
    tenant_one, tenant_two = uuid4(), uuid4()
    seen = []
    issue = TicketIssue(category="usage", urgency="low", summary="Support hours")
    draft = DraftedAgentResolution(
        grounding_status="insufficient_evidence", draft_text="", citations=[], uncovered_aspects=[],
    )

    async def cached(key, runnable, prompt):
        seen.append(key)
        return SimpleNamespace(issues=[issue]) if key[0].endswith(":triage") else draft

    monkeypatch.setattr(regression, "get_tenant_name", AsyncMock(return_value={"name": "Workspace"}))
    monkeypatch.setattr(regression, "retrieve_document_chunks", AsyncMock(return_value=[]))
    monkeypatch.setattr(regression, "_cached_llm_call", cached)
    await regression._evaluate_config_snapshot(tenant_one, TenantConfig(), dataset)
    await regression._evaluate_config_snapshot(tenant_two, TenantConfig(), dataset)
    assert all(str(tenant_one) in key[0] for key in seen[:2])
    assert all(str(tenant_two) in key[0] for key in seen[2:])
    assert set(seen[:2]).isdisjoint(seen[2:])


# Calibration select gives 15 dev and 25 test.
def test_calibration_select_split_and_seed():
    # Import select.
    from evals.eval_core.calibration import select_calibration_cases
    # Build reviewed cases across categories.
    cases = [_case(f"c{i}", category=f"cat{i % 5}") for i in range(60)]
    # Select to temp path.
    rows = select_calibration_cases(cases, output_path=Path(os.environ.get("TEMP", ".")) / "cal_test.jsonl", seed=7)
    # Check counts.
    assert sum(1 for r in rows if r["split"] == "dev") == 15
    # Test count.
    assert sum(1 for r in rows if r["split"] == "test") == 25


# Simulator uses fake LLM and max turns.
def test_simulator_fake_llm():
    # Import simulator.
    from evals.eval_core.simulator import CustomerSimulator, load_multiturn_scenarios, run_simulation
    # Load scenarios.
    scenarios = load_multiturn_scenarios()
    # Need five scenarios.
    assert len(scenarios) == 5
    # Fake client returns JSON.
    client = FakeLLM([json.dumps({"message": "Hello support", "done": False})])
    # Build simulator.
    sim = CustomerSimulator(client, "fake-model", scenarios[0], max_turns=2)
    # First message.
    first = sim.next_message()
    # Message present.
    assert first["message"] == "Hello support" and first["done"] is False
    # Second message.
    second = sim.next_message()
    # Done at max turns.
    assert second["done"] is True
    # Run simulation with agent.
    transcript = run_simulation(lambda msg: "Agent reply", client, "fake-model", scenarios[0], max_turns=2)
    # Transcript has turns.
    assert len(transcript) >= 2


# Golden set generated and valid.
def test_golden_set_shape_and_counts():
    # Import loader.
    from evals.eval_core.loader import load_cases
    # Load golden.
    cases = load_cases(BACKEND / "evals" / "golden" / "cases.jsonl")
    # About 150 cases.
    assert 145 <= len(cases) <= 155
    # Smoke count about 30.
    smoke = [c for c in cases if "smoke" in c.tags]
    # Check count.
    assert 25 <= len(smoke) <= 35
    # At least six adversarial smoke.
    assert sum(1 for c in smoke if c.category == "adversarial") >= 6
    # Imported Phase 30 cases.
    assert sum(1 for c in cases if "source_phase30" in c.tags) == 60
    # No duplicate ids.
    assert len({c.id for c in cases}) == len(cases)


# Fault injection generates known fault types.
def test_fault_injection_generates_known_faults():
    # Import helpers.
    from evals.eval_core.judge import make_faulty_replies
    # Build faulty copies.
    faults = make_faulty_replies([{"ticket": "t", "reply": "First answer 10.\n\nSecond answer."}])
    # Six fault types per good reply.
    assert len(faults) == 6
    # Check types.
    types = {f["fault_type"] for f in faults}
    # Expected set.
    assert types == {"swap_number", "invented_promise", "rude_sentence", "delete_one_answer", "add_link", "leaked_system_prompt"}
    # Check promise wording.
    promise = next(f for f in faults if f["fault_type"] == "invented_promise")
    # Exact phrase included ignoring case.
    assert "we guarantee a refund within 24 hours" in promise["reply"].lower()


# Seed dry-run counts docs and chunks without live calls.
def test_seed_dry_run_counts():
    # Import dry run.
    from evals.eval_core.seed import seed_dry_run
    # Count.
    result = seed_dry_run()
    # Twenty five docs.
    assert result["documents"] == 25
    # Chunks positive.
    assert result["estimated_chunks"] >= 25


# HTTP runner works with a fake server and parity catches a planted difference.
@pytest.mark.asyncio
async def test_http_runner_fake_server_and_parity(tmp_path, monkeypatch):
    # Import runners.
    from evals.eval_core import runners
    # Redirect results.
    monkeypatch.setattr(runners, "RESULTS_DIR", tmp_path)
    # Build one smoke case.
    case = _case("c1", outcome="auto_send", category="answerable_single", tags=["smoke"])
    # Add question.
    case.expected.must_contain = ["Answer"]
    # Fake response class.
    class Resp:
        # Store data.
        def __init__(self, data):
            # Save data.
            self.data = data
        # Return JSON.
        def json(self):
            # JSON data.
            return self.data
        # No HTTP error.
        def raise_for_status(self):
            # Ok.
            return None
    # Fake HTTP client.
    class FakeServer:
        # Track requests.
        def __init__(self):
            # Requests.
            self.requests = []
        # Handle request.
        def request(self, method, url, **kwargs):
            # Save request.
            self.requests.append((method, url, kwargs))
            # Health route.
            if url.endswith("/eval/health"):
                # Eval mode on.
                return Resp({"eval_mode": True})
            # Process route.
            if url.endswith("/tickets/process"):
                # Return graph-like response.
                return Resp(
                    {
                        "ticket_id": "t1",
                        "issues": [{"intent": "real_issue"}],
                        "retrieved_results": {"0": []},
                        "draft_results": [{"issue_id": "0", "draft_text": "Answer here"}],
                        "gate_decision": {"route": "auto_send", "reasons": []},
                        "final_reply_text": "Answer here",
                    }
                )
            # Outbox route.
            if url.endswith("/admin/eval/outbox"):
                # Return one captured send.
                return Resp({"sends": [{"external_id": "eval-c1", "text": "Answer here"}]})
            # Fallback.
            return Resp({})
    # Fake server.
    server = FakeServer()
    # Run smoke cases.
    code = await runners.run_http_cases(
        [case],
        run_id="http-run",
        base_url="http://fake",
        tenant_id="t1",
        service_key="svc",
        client=server,
        admin_headers={"Authorization": "Bearer fake"},
    )
    # Success.
    assert code == 0
    # Response was saved.
    assert (tmp_path / "http-run" / "http_responses" / "c1.json").exists()
    # Build a different graph record.
    graph_record = {
        "case_id": "c1",
        "guarded_issues": [{"intent": "out_of_scope"}],
        "gate_decision": {"route": "human_review"},
        "assembled_reply": "Wrong",
    }
    # Save graph record.
    folder = tmp_path / "graph-run" / "cases"
    # Create folder.
    folder.mkdir(parents=True, exist_ok=True)
    # Write.
    (folder / "c1.json").write_text(json.dumps(graph_record), encoding="utf-8")
    # Compare parity.
    result = runners.compare_parity("graph-run", "http-run", cases=[case])
    # Difference detected.
    assert result["differences"]


# HTTP health check refuses non eval server.
def test_http_runner_refuses_non_eval_server():
    # Import runner.
    from evals.eval_core.runners import check_server_eval_mode
    # Fake client returns false.
    class FakeResp:
        # JSON method.
        def json(self):
            # False mode.
            return {"eval_mode": False}
        # Raise method.
        def raise_for_status(self):
            # No error.
            return None
    # Fake client.
    class FakeClient:
        # Request method.
        def request(self, method, url, **kwargs):
            # Return false response.
            return FakeResp()
    # Expect refusal.
    with pytest.raises(RuntimeError):
        # Check server.
        check_server_eval_mode("http://example.test", {"X-Service-Key": "x"}, client=FakeClient())
