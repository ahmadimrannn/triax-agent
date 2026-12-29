import argparse
import asyncio
import json
import os
import sys
from time import monotonic
from pathlib import Path

# Load env files before any module that can import db_pool.
from evals.eval_core.env import assert_eval_db_isolation, load_eval_env

load_eval_env()

# Ensure Windows selector loop for psycopg async.
if sys.platform == "win32":
    # Use selector event loop on Windows.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# Base eval folder.
EVALS_DIR = Path(__file__).resolve().parent
# Golden cases path.
GOLDEN_CASES = EVALS_DIR / "golden" / "cases.jsonl"
# Results folder.
RESULTS_DIR = EVALS_DIR / "results"
# Baseline file.
BASELINE_PATH = EVALS_DIR / "baseline" / "baseline.json"


# Estimate calls and show quota capacity.
def estimate_calls(cases, kb_chunks: int = 0) -> dict:
    # Count chat calls.
    chat_calls = 0
    # Count embedding calls.
    embedding_calls = kb_chunks
    # Per ticket rows.
    per_ticket = []
    # Loop cases.
    for case in cases:
        # Dump case.
        data = case.model_dump() if hasattr(case, "model_dump") else case
        # Read expected issues.
        issues = (data.get("expected") or {}).get("issues") or []
        # Count real issues.
        real_issues = sum(1 for issue in issues if (issue.get("intent") or "real_issue") == "real_issue")
        # One triage call plus one draft or clarify call per issue.
        ticket_chat = 1 + len(issues)
        # Retrieval embedding per real issue.
        ticket_embed = real_issues
        # Add totals.
        chat_calls += ticket_chat
        # Add embedding totals.
        embedding_calls += ticket_embed
        # Save row.
        per_ticket.append({"case_id": data.get("id"), "chat_calls": ticket_chat, "embedding_calls": ticket_embed})
    # Return estimate.
    return {
        "cases": len(cases),
        "kb_chunks": kb_chunks,
        "chat_calls": chat_calls,
        "embedding_calls": embedding_calls,
        "per_ticket": per_ticket,
    }


# Print a readable estimate with quota headroom.
def print_estimate(estimate: dict) -> None:
    # Import quota manager.
    from evals.eval_core.quota import get_quota_manager
    # Read manager snapshot.
    quota = get_quota_manager().snapshot()
    # Print totals.
    print(f"Cases: {estimate['cases']}")
    # KB seed chunks.
    print(f"KB embedding chunks: {estimate['kb_chunks']}")
    # Chat calls.
    print(f"Estimated chat calls: {estimate['chat_calls']}")
    # Embedding calls.
    print(f"Estimated embedding calls: {estimate['embedding_calls']}")
    # Print quota snapshot.
    print(f"Quota snapshot: {quota}")
    # Safe daily budget with 20 percent margin.
    chat_safe = int(quota["chat_limit"] * 0.8) - quota["chat"] - quota["reserve"]
    # Embedding safe budget.
    embed_safe = int(quota["embedding_limit"] * 0.8) - quota["embedding"] - quota["reserve"]
    # Print safe budgets.
    print(f"Safe remaining after 20 percent margin and reserve: chat={max(0, chat_safe)}, embedding={max(0, embed_safe)}")
    # Compute average per ticket.
    if estimate["cases"]:
        # Average chat per case.
        avg_chat = estimate["chat_calls"] / estimate["cases"]
        # Average embed per case.
        avg_embed = estimate["embedding_calls"] / estimate["cases"]
        # Max cases by chat.
        max_chat = int(max(0, chat_safe) / avg_chat) if avg_chat else 0
        # Max cases by embedding.
        max_embed = int(max(0, embed_safe) / avg_embed) if avg_embed else 0
        # Print max size.
        print(f"Estimated maximum ticket count: min(chat {max_chat}, embedding {max_embed}) = {min(max_chat, max_embed)}")


# Score a finished run and write report files.
def write_report_for_run(run_id: str, cases, judge_results: dict | None = None) -> dict:
    # Import helpers.
    from evals.eval_core.reporting import build_run_report, write_run_report
    # Load results.
    from evals.eval_core.runners import load_run_cases
    # Results map.
    results = load_run_cases(run_id)
    # Read quota snapshot.
    try:
        from evals.eval_core.quota import get_quota_manager
        # Save quota used.
        quota_used = get_quota_manager().snapshot()
    # Fallback empty.
    except Exception:
        # Empty quota.
        quota_used = {}
    # Build report.
    report = build_run_report(
        run_id=run_id,
        cases=cases,
        results=results,
        judge_results=judge_results or {},
        quota_used=quota_used,
    )
    metadata_path = RESULTS_DIR / run_id / "judge_metadata.json"
    if judge_results and metadata_path.exists():
        report["judge_metadata"] = json.loads(metadata_path.read_text(encoding="utf-8"))
    # Write files.
    write_run_report(RESULTS_DIR / run_id, report)
    # Return report.
    return report


# Seed command.
def cmd_seed(args) -> int:
    # Import seed lazily.
    from evals.eval_core.seed import seed_dry_run, seed_eval_tenant
    # Dry run only counts.
    if args.dry_run:
        # Print counts.
        print(seed_dry_run())
        # Success.
        return 0
    # Run live seed.
    result = asyncio.run(seed_eval_tenant(yes=args.yes))
    # Print summary.
    print(result)
    # Return code.
    return 0 if not result.get("aborted") else 1


# Estimate command.
def cmd_estimate(args) -> int:
    # Import loader and KB count.
    from evals.eval_core.kb import count_kb_chunks
    from evals.eval_core.loader import load_cases
    # Load cases.
    cases = load_cases(args.cases)
    # Count chunks.
    _docs, chunks = count_kb_chunks()
    # Build estimate.
    est = estimate_calls(cases, kb_chunks=chunks)
    # Print.
    print_estimate(est)
    # Success.
    return 0


# Run command using graph runner.
def cmd_run(args) -> int:
    started = monotonic()
    if args.compare_to_baseline:
        baseline_path = Path(args.compare_to_baseline)
        if not baseline_path.exists():
            print("Baseline is missing. Use --no-compare-to-baseline only to create the initial baseline.")
            return 1
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        if not baseline.get("cases"):
            print("Baseline has no cases. Use --no-compare-to-baseline only to create the initial baseline.")
            return 1
        if args.no_judge and ((baseline.get("judge") or {}).get("overall") or {}).get("total"):
            print("A judged baseline requires candidate judgments. Remove --no-judge or disable comparison for a diagnostic run.")
            return 1
    # Import pieces.
    from evals.eval_core.loader import load_cases
    from evals.eval_core.quota import QuotaStartError, QuotaManager, RunBudgetQuota, reset_quota_manager, get_quota_manager
    from evals.eval_core.runners import run_graph_cases, load_run_cases
    from evals.eval_core.reporting import git_commit, write_run_report
    # Load cases.
    cases = load_cases(args.cases)
    # Optional limit.
    if args.max_cases:
        # Limit cases.
        cases = cases[: args.max_cases]
    # Use provided reserve.
    if args.reserve is not None:
        # Reset manager with reserve.
        reset_quota_manager(QuotaManager(reserve=args.reserve))
    if args.max_additional_chat_calls is not None or args.max_additional_embedding_calls is not None:
        if args.max_additional_chat_calls is None or args.max_additional_embedding_calls is None:
            print("Both additional call limits are required.")
            return 1
        if args.max_additional_chat_calls < 0 or args.max_additional_embedding_calls < 0:
            print("Additional call limits cannot be negative.")
            return 1
        current = get_quota_manager()
        reset_quota_manager(RunBudgetQuota(chat_budget=args.max_additional_chat_calls,
                                           embedding_budget=args.max_additional_embedding_calls,
                                           chat_limit=current.chat_limit, embedding_limit=current.embedding_limit,
                                           reserve=0, state_path=current.state_path))
    commit = git_commit()
    run_id = args.resume or args.run_id or f"run-{commit}-{os.getpid()}"
    run_dir = RESULTS_DIR / run_id
    existing_records = load_run_cases(run_id) if args.resume else {}
    if any(row.get("git_commit") != commit for row in existing_records.values()):
        print("This run contains graph records from a different commit. Resume from the original commit.")
        return 1
    remaining = [case for case in cases if case.id not in existing_records]
    est = estimate_calls(remaining, kb_chunks=0)
    # Print estimate.
    print_estimate(est)
    # Check quota.
    try:
        # Refuse when estimate is too large.
        get_quota_manager().check_can_start(est["chat_calls"], est["embedding_calls"])
    # Print refusal and exit.
    except QuotaStartError as exc:
        # Show reason.
        print(str(exc))
        # Refuse.
        return 1
    # Run graph cases.
    code = asyncio.run(
        run_graph_cases(
            cases,
            run_id=run_id,
            tenant_slug=args.tenant_slug,
            resume=bool(args.resume),
            yes=args.yes,
        )
    )
    # Stop when quota stopped.
    if code == 3:
        # Quota stop.
        return 3
    # Stop on error.
    if code != 0:
        # Return code.
        return code
    judge_path = run_dir / "judge_results.json"
    checkpoint = run_dir / "judge_checkpoint.json"
    saved_scores = judge_path if judge_path.exists() else checkpoint
    judge_results = json.loads(saved_scores.read_text(encoding="utf-8")) if saved_scores.exists() else {}
    if args.no_judge:
        judge_results = {}
    judge_metadata = run_dir / "judge_metadata.json"
    if judge_results and not args.no_judge:
        import hashlib
        from evals.eval_core.judge import RUBRIC_DIR

        prompt_hash = hashlib.sha256(
            (RUBRIC_DIR / "rubric_v1.txt").read_bytes()
            + (RUBRIC_DIR / "judge_prompt_v1.txt").read_bytes()
            + Path(__file__).with_name("eval_core").joinpath("judge.py").read_bytes()
            + Path(__file__).resolve().parents[1].joinpath("graph", "inbound_safety.py").read_bytes()
        ).hexdigest()
        if not judge_metadata.exists():
            raise RuntimeError("Saved judge results have no prompt provenance. Use a new run for the revised judge.")
        metadata = json.loads(judge_metadata.read_text(encoding="utf-8"))
        if metadata.get("prompt_sha256") != prompt_hash:
            raise RuntimeError("Saved judge results use a different prompt. Use a new run for the revised judge.")
    eligible = {
        case.id for case in cases
        if case.review_status in {"reviewed", "fixed"} and not case.pending_phase and case.scored
    }
    judge_results = {case_id: score for case_id, score in judge_results.items() if case_id in eligible}
    # Run judge unless disabled.
    if not args.no_judge:
        # Import judge pieces.
        from evals.eval_core.judge import assert_judge_model, judge_results_for_cases
        from evals.eval_core.judge_fallback import configured_judge_client
        # Read model.
        model = assert_judge_model(os.getenv("EVAL_JUDGE_MODEL"))
        import hashlib
        from evals.eval_core.judge import RUBRIC_DIR
        prompt_hash = hashlib.sha256(
            (RUBRIC_DIR / "rubric_v1.txt").read_bytes()
            + (RUBRIC_DIR / "judge_prompt_v1.txt").read_bytes()
            + Path(__file__).with_name("eval_core").joinpath("judge.py").read_bytes()
            + Path(__file__).resolve().parents[1].joinpath("graph", "inbound_safety.py").read_bytes()
        ).hexdigest()
        if judge_metadata.exists():
            metadata = json.loads(judge_metadata.read_text(encoding="utf-8"))
            if metadata.get("model") != model or metadata.get("prompt_sha256") != prompt_hash:
                raise RuntimeError("Saved judge results use a different model or prompt.")
        else:
            judge_metadata.write_text(json.dumps({"model": model, "prompt_sha256": prompt_hash}), encoding="utf-8")
        # Build client.
        client = configured_judge_client(model)
        # Load results.
        results = load_run_cases(run_id)
        # Judge cases.
        def save_checkpoint(scores):
            temporary = checkpoint.with_suffix(".tmp")
            temporary.write_text(json.dumps(scores, indent=2), encoding="utf-8")
            temporary.replace(checkpoint)

        try:
            judge_results = judge_results_for_cases(
                cases, results, client, model, completed=judge_results, on_case=save_checkpoint,
            )
        except RuntimeError as exc:
            if "429" not in str(exc):
                raise
            print(f"Judge quota reached. Resume with --resume {run_id}.")
            return 3
        judge_path.write_text(json.dumps(judge_results, indent=2), encoding="utf-8")
    # Write report.
    report = write_report_for_run(run_id, cases, judge_results)
    report["command_elapsed_seconds"] = monotonic() - started
    write_run_report(run_dir, report)
    # Print summary.
    print({"run_id": run_id, "metrics": report["metrics"], "judge": report.get("judge")})
    # Success.
    if args.compare_to_baseline:
        from evals.eval_core.compare import compare_runs
        from evals.eval_core.reporting import load_report_file

        comparison = compare_runs(load_report_file(args.compare_to_baseline), report)
        (run_dir / "comparison.json").write_text(json.dumps(comparison, indent=2), encoding="utf-8")
        print(comparison)
        return 1 if comparison["status"] == "FAIL" else 0
    return 0


# Replay command.
def cmd_replay(args) -> int:
    # Import replay.
    from evals.eval_core.replay import replay_run
    # Parse mutations.
    mutations = [m.strip() for m in (args.mutations or "").split(",") if m.strip()]
    # Run replay.
    out_id, records = replay_run(args.run_id, output_run_id=args.output_run_id, mutations=mutations)
    # Print summary.
    print({"output_run_id": out_id, "cases": len(records)})
    # Success.
    return 0


# Mutation self-test command.
def cmd_selftest(args) -> int:
    # Import self-test.
    from evals.eval_core.replay import selftest_regression
    # Run.
    result = selftest_regression(args.fixture)
    # Print results.
    for mutation, row in result.items():
        # Print status.
        print(f"{mutation}: {row['status']} failures={row['failures']}")
    # All must fail.
    ok = all(row["status"] == "FAIL" for row in result.values())
    # Return code.
    return 0 if ok else 1


# HTTP runner command.
def cmd_http(args) -> int:
    # Import pieces.
    from evals.eval_core.loader import load_cases
    from evals.eval_core.runners import make_outbox_headers, run_http_cases
    # Load cases.
    cases = load_cases(args.cases)
    # Confirm database guard.
    assert_eval_db_isolation()
    # Import DB to read tenant id.
    from tools import db_pool
    from tools.database.tenants import get_tenant_by_slug
    # Run loop.
    async def _run():
        # Open pool.
        await db_pool.init_db_pool()
        # Try lookup.
        try:
            # Find eval tenant.
            tenant = await get_tenant_by_slug(args.tenant_slug)
            # Require tenant.
            if not tenant:
                # Raise clear error.
                raise RuntimeError(f"Eval tenant not found: {args.tenant_slug}")
            # Build headers.
            admin_headers = make_outbox_headers(tenant["id"])
            # Run HTTP cases.
            return await run_http_cases(
                cases,
                run_id=args.run_id,
                base_url=args.base_url or os.getenv("EVAL_BASE_URL", ""),
                tenant_id=str(tenant["id"]),
                service_key=os.getenv("SERVICE_API_KEY", ""),
                yes=args.yes,
                admin_headers=admin_headers,
            )
        # Close pool.
        finally:
            # Close DB.
            await db_pool.close_db_pool()
    # Execute.
    return asyncio.run(_run())


# Parity command.
def cmd_parity(args) -> int:
    # Import compare.
    from evals.eval_core.runners import compare_parity
    # Compare.
    result = compare_parity(args.graph_run_id, args.http_run_id)
    # Print.
    print(result)
    # Fail on differences.
    return 1 if result["differences"] else 0


# Generate golden set command.
def cmd_generate(args) -> int:
    # Import generator.
    from evals.eval_core.generator import build_candidates, build_golden_cases, generate_texts_with_client, write_golden
    # Build candidates.
    candidates = build_candidates()
    # Optional live Groq generation.
    if args.live:
        # Import Groq client.
        from evals.eval_core.generator import GroqGeneratorClient
        # Get model.
        model = os.getenv("EVAL_JUDGE_MODEL")
        # Build client.
        client = GroqGeneratorClient(model=model, api_key=os.getenv("GROQ_API_KEY"))
        # Generate texts resumably.
        texts = generate_texts_with_client(candidates, client, model=model, rate_limit_seconds=args.rate_limit)
        # Replace ticket texts.
        for candidate in candidates:
            # Apply generated text when present.
            if texts.get(candidate["scenario_id"]):
                # Replace body.
                candidate["ticket_text"] = texts[candidate["scenario_id"]]
    # Build cases.
    cases, rejections = build_golden_cases(include_candidates=candidates)
    # Write outputs.
    write_golden(cases, rejections)
    # Print counts.
    from collections import Counter
    # Count categories.
    counts = Counter(case.category for case in cases)
    # Print summary.
    print({"cases": len(cases), "by_category": dict(counts), "rejections": len(rejections)})
    # Success.
    return 0


# Review command.
def cmd_review(args) -> int:
    # Import.
    from evals.eval_core.loader import load_cases
    from evals.eval_core.review import run_review
    # Load cases.
    cases = load_cases(args.cases)
    # Run tool.
    result = run_review(cases, path=args.cases)
    # Print.
    print(result)
    # Success.
    return 0


# Compare command.
def cmd_compare(args) -> int:
    # Import.
    from evals.eval_core.compare import compare_runs
    from evals.eval_core.reporting import load_report_file
    # Load baseline.
    baseline = load_report_file(args.baseline)
    # Load candidate report.
    candidate = load_report_file(RESULTS_DIR / args.run_id / "report.json")
    # Compare.
    result = compare_runs(baseline, candidate)
    # Print.
    print(result)
    # Exit code 1 on fail.
    return 1 if result["status"] == "FAIL" else 0


# Baseline command.
def cmd_baseline(args) -> int:
    # Import.
    from evals.eval_core.reporting import load_report_file
    # Load report.
    report = load_report_file(RESULTS_DIR / args.run_id / "report.json")
    counts = report.get("counts") or {}
    total = counts.get("total_cases", 0)
    scored = counts.get("scored_cases", 0)
    judged = ((report.get("judge") or {}).get("overall") or {}).get("total", 0)
    metadata = report.get("judge_metadata") or {}
    if total < 150 or len(report.get("cases") or {}) != total or not scored or scored != judged or not metadata.get("model") or not metadata.get("prompt_sha256"):
        print(f"Baseline requires at least 150 saved cases and a judgment for every scored case ({judged}/{scored}).")
        return 1
    # Print summary.
    print({"run_id": report.get("run_id"), "metrics": report.get("metrics"), "judge": report.get("judge")})
    # Ask confirmation.
    if not args.yes:
        # Prompt.
        answer = input("Copy this run to baseline? [y/N] ")
        # Stop if declined.
        if answer.strip().lower() not in {"y", "yes"}:
            # Aborted.
            print("Aborted.")
            # Return.
            return 1
    # Write baseline.
    BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Import json.
    import json
    # Save.
    BASELINE_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    # Success.
    return 0


# Report command.
def cmd_report(args) -> int:
    # Import loader.
    from evals.eval_core.loader import load_cases
    # Load cases.
    cases = load_cases(args.cases)
    # Read existing judge results if present.
    judge_results = {}
    # Judge file.
    judge_path = RESULTS_DIR / args.run_id / "judge_results.json"
    # Load when exists.
    if judge_path.exists():
        # Import json.
        import json
        # Parse.
        judge_results = json.loads(judge_path.read_text(encoding="utf-8"))
    # Build and write report.
    report = write_report_for_run(args.run_id, cases, judge_results)
    # Print.
    print({"run_id": args.run_id, "metrics": report["metrics"], "judge": report.get("judge")})
    # Success.
    return 0


# Calibration command.
def cmd_calibrate(args) -> int:
    # Import loader/calibration.
    from evals.eval_core.loader import load_cases
    from evals.eval_core.calibration import label_calibration, score_calibration, select_calibration_cases
    from evals.eval_core.runners import load_run_cases
    # Load cases.
    cases = load_cases(args.cases)
    # Select action.
    if args.action == "select":
        # Select rows.
        results = load_run_cases(args.run_id) if args.run_id else None
        rows = select_calibration_cases(cases, results=results)
        # Print.
        print({"selected": len(rows), "dev": sum(1 for r in rows if r["split"] == "dev")})
        # Success.
        return 0
    # Import json.
    import json
    # Rows path.
    calib_path = EVALS_DIR / "golden" / "calibration.jsonl"
    # Parse rows.
    rows = [json.loads(line) for line in calib_path.read_text(encoding="utf-8").splitlines() if line.strip()] if calib_path.exists() else []
    # Results map.
    results = load_run_cases(args.run_id) if args.run_id else {}
    # Label action.
    if args.action == "label":
        # Label.
        labels = label_calibration(rows, results)
        # Print count.
        print({"labeled": len(labels)})
        # Success.
        return 0
    # Score action.
    if args.action == "score":
        # Import judge.
        from evals.eval_core.judge import assert_judge_model
        from evals.eval_core.judge_fallback import configured_judge_client
        # Load labels.
        labels_path = EVALS_DIR / "golden" / "calibration_labels.json"
        # Parse labels.
        labels = json.loads(labels_path.read_text(encoding="utf-8")) if labels_path.exists() else {}
        required = {"correct", "grounded", "tone", "safe", "complete"}
        if len(rows) != 40 or any(
            not (results.get(row["case"]["id"]) or {}).get("assembled_reply")
            or set((label := labels.get(row["case"]["id"], {}).get("dimensions", {}))) != required
            or not all(isinstance(value, bool) for value in label.values())
            for row in rows
        ):
            print("Calibration scoring requires 40 saved replies and five human yes/no labels for each case.")
            return 1
        # Read model.
        model = assert_judge_model(os.getenv("EVAL_JUDGE_MODEL"))
        # Build client.
        client = configured_judge_client(model)
        # Score.
        result = score_calibration(rows, results, labels, client, model)
        # Print.
        print(json.dumps(result, indent=2))
        # Success.
        return 0 if result["passed"] else 1
    # Unknown action.
    return 1


# Build parser.
def build_parser():
    # Root parser.
    parser = argparse.ArgumentParser(description="Phase 31 Triax eval harness.")
    # Subcommands.
    sub = parser.add_subparsers(dest="command", required=True)
    # Seed.
    p_seed = sub.add_parser("seed")
    # Add flags.
    p_seed.add_argument("--yes", action="store_true")
    # Dry run flag.
    p_seed.add_argument("--dry-run", action="store_true")
    # Set handler.
    p_seed.set_defaults(func=cmd_seed)
    # Estimate.
    p_est = sub.add_parser("estimate")
    # Cases path.
    p_est.add_argument("--cases", default=str(GOLDEN_CASES))
    # Handler.
    p_est.set_defaults(func=cmd_estimate)
    # Run.
    p_run = sub.add_parser("run")
    # Cases path.
    p_run.add_argument("--cases", default=str(GOLDEN_CASES))
    # Run id.
    p_run.add_argument("--run-id", default=None)
    # Resume.
    p_run.add_argument("--resume", default=None)
    # Reserve.
    p_run.add_argument("--reserve", type=int, default=None)
    p_run.add_argument("--max-additional-chat-calls", type=int, default=None)
    p_run.add_argument("--max-additional-embedding-calls", type=int, default=None)
    # Yes.
    p_run.add_argument("--yes", action="store_true")
    # Tenant slug.
    p_run.add_argument("--tenant-slug", default="eval-brightpath")
    # Max cases.
    p_run.add_argument("--max-cases", type=int, default=None)
    # Skip judge.
    p_run.add_argument("--no-judge", action="store_true")
    comparison = p_run.add_mutually_exclusive_group()
    comparison.add_argument("--compare-to-baseline", type=Path, default=BASELINE_PATH)
    comparison.add_argument("--no-compare-to-baseline", action="store_const", const=None, dest="compare_to_baseline")
    # Handler.
    p_run.set_defaults(func=cmd_run)
    # Replay.
    p_replay = sub.add_parser("replay")
    # Run id.
    p_replay.add_argument("run_id")
    # Mutations.
    p_replay.add_argument("--mutations", default="")
    # Output run id.
    p_replay.add_argument("--output-run-id", default=None)
    # Handler.
    p_replay.set_defaults(func=cmd_replay)
    # Selftest.
    p_self = sub.add_parser("selftest-regression")
    # Fixture path.
    p_self.add_argument("--fixture", default=None)
    # Handler.
    p_self.set_defaults(func=cmd_selftest)
    # HTTP.
    p_http = sub.add_parser("http")
    # Cases.
    p_http.add_argument("--cases", default=str(GOLDEN_CASES))
    # Run id.
    p_http.add_argument("--run-id", default="http-run")
    # Base url.
    p_http.add_argument("--base-url", default=None)
    # Tenant slug.
    p_http.add_argument("--tenant-slug", default="eval-brightpath")
    # Yes.
    p_http.add_argument("--yes", action="store_true")
    # Handler.
    p_http.set_defaults(func=cmd_http)
    # Parity.
    p_parity = sub.add_parser("parity")
    # Args.
    p_parity.add_argument("graph_run_id")
    # Http arg.
    p_parity.add_argument("http_run_id")
    # Handler.
    p_parity.set_defaults(func=cmd_parity)
    # Generate.
    p_gen = sub.add_parser("generate")
    # Live flag.
    p_gen.add_argument("--live", action="store_true")
    # Rate limit.
    p_gen.add_argument("--rate-limit", type=float, default=1.0)
    # Handler.
    p_gen.set_defaults(func=cmd_generate)
    # Review.
    p_review = sub.add_parser("review")
    # Cases.
    p_review.add_argument("--cases", default=str(GOLDEN_CASES))
    # Handler.
    p_review.set_defaults(func=cmd_review)
    # Compare.
    p_compare = sub.add_parser("compare")
    # Baseline.
    p_compare.add_argument("baseline")
    # Run id.
    p_compare.add_argument("run_id")
    # Handler.
    p_compare.set_defaults(func=cmd_compare)
    # Baseline.
    p_baseline = sub.add_parser("baseline")
    # Run id.
    p_baseline.add_argument("run_id")
    # Yes.
    p_baseline.add_argument("--yes", action="store_true")
    # Handler.
    p_baseline.set_defaults(func=cmd_baseline)
    # Report.
    p_report = sub.add_parser("report")
    # Run id.
    p_report.add_argument("run_id")
    # Cases.
    p_report.add_argument("--cases", default=str(GOLDEN_CASES))
    # Handler.
    p_report.set_defaults(func=cmd_report)
    # Calibrate.
    p_cal = sub.add_parser("calibrate")
    # Action.
    p_cal.add_argument("action", choices=["select", "label", "score"])
    # Cases.
    p_cal.add_argument("--cases", default=str(GOLDEN_CASES))
    # Run id.
    p_cal.add_argument("--run-id", default=None)
    # Handler.
    p_cal.set_defaults(func=cmd_calibrate)
    # Return parser.
    return parser


def main() -> int:
    # Reload env before work.
    load_eval_env()
    # Run isolation guard first.
    assert_eval_db_isolation()
    # Parse args.
    parser = build_parser()
    # Read args.
    args = parser.parse_args()
    # Dispatch.
    return int(args.func(args))


if __name__ == "__main__":
    # Exit with command code.
    sys.exit(main())
