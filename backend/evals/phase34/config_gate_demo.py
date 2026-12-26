"""Run the existing config gate with checkpointed live cases and no judge."""

import argparse
import asyncio
import json
import hashlib
import os
import sys
from pathlib import Path


async def checkpointed_snapshot(tenant_id, config, *, label, cases, output, evaluator):
    output.mkdir(parents=True, exist_ok=True)
    snapshots = []
    for case in cases:
        path = output / f"{label}-{case['id']}.json"
        if path.exists():
            snapshots.append(json.loads(path.read_text(encoding="utf-8")))
            continue
        input_path = output / f"input-{case['id']}.json"
        input_path.write_text(json.dumps({"cases": [case]}), encoding="utf-8")
        result = await evaluator(tenant_id, config, dataset_path=input_path)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(result, indent=2), encoding="utf-8")
        tmp.replace(path)
        snapshots.append(result)
    details = [detail for item in snapshots for detail in item["details"]]
    sent = sum(detail["actual_route"] == "auto_send" for detail in details)
    correct_sent = sum(detail["actual_route"] == detail["expected_route"] == "auto_send" for detail in details)
    return {"correct": sum(item["correct"] for item in snapshots),
            "partial": sum(item["partial"] for item in snapshots),
            "wrong": sum(item["wrong"] for item in snapshots),
            "auto_send_rate": round(sent / len(details), 4) if details else 0.0,
            "auto_send_correct_rate": round(correct_sent / sent, 4) if sent else 1.0,
            "wrong_auto_send_count": sum(item["wrong_auto_send_count"] for item in snapshots),
            "details": details}


async def run(output: Path):
    from config.tenant_config import TenantConfig, get_tenant_config
    from evals import regression
    from tools import db_pool
    from tools.database.tenants import get_tenant_by_slug

    await db_pool.init_db_pool()
    try:
        tenant = await get_tenant_by_slug("eval-phase34-20261226")
        if not tenant:
            raise RuntimeError("Phase 34 eval tenant is missing")
        baseline = await get_tenant_config(tenant["id"])
        candidate_data = baseline.model_dump()
        candidate_data["tone"] = "warm"
        candidate_data["formality"] = "formal"
        candidate_data["max_reply_words"] = 90
        candidate_data["language_styles"]["en"].update({
            "greeting": "Dear {name},", "greeting_no_name": "Dear customer,",
            "required_lines": ["We are here to help."],
        })
        candidate = TenantConfig(**candidate_data)
        cases = json.loads(regression.DATASET_PATH.read_text(encoding="utf-8"))["cases"]
        baseline_data = baseline.model_dump()
        from evals.eval_core.reporting import git_commit
        def digest(value):
            return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        manifest = {"commit": git_commit(), "baseline": digest(baseline_data), "candidate": digest(candidate_data),
                    "cases": digest(cases)}
        output.mkdir(parents=True, exist_ok=True)
        manifest_path = output / "manifest.json"
        if manifest_path.exists() and json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
            raise RuntimeError("Saved gate checkpoints do not match this commit, config, and dataset")
        if not manifest_path.exists():
            manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        async def evaluate(tenant_id, cfg):
            label = "baseline" if cfg.model_dump() == baseline_data else "candidate"
            return await checkpointed_snapshot(tenant_id, cfg, label=label, cases=cases, output=output,
                                               evaluator=regression._evaluate_config_snapshot)

        result = await regression.run_tenant_regression_eval(tenant["id"], candidate, trigger_type="config_update",
                                                              snapshot_evaluator=evaluate)
        (output / "gate-result.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
        return result
    finally:
        await db_pool.close_db_pool()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if not args.execute:
        print("Six live regression cases per config; exact attempts depend on issue count and retries. No Groq calls.")
        return 0
    from evals.eval_core.env import assert_eval_db_isolation, load_eval_env
    load_eval_env()
    if os.getenv("EVAL_MODE") != "1":
        raise RuntimeError("Config regression demo requires EVAL_MODE=1")
    print(f"Eval database host: {assert_eval_db_isolation()}")
    os.environ["GEMINI_RPM"] = "14"
    os.environ["GEMINI_EMBEDDING_RPM"] = "14"
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    from evals.eval_core.quota import QuotaExceededError, QuotaManager, reset_quota_manager
    from evals.eval_core.replay import RESULTS_DIR
    from evals.phase34.quota import PhaseQuotaManager
    manager = PhaseQuotaManager(QuotaManager(reserve=0), RESULTS_DIR / ".phase34-quota.json")
    reset_quota_manager(manager)
    try:
        result = asyncio.run(run(RESULTS_DIR / "phase34-config-gate"))
        print(f"Config gate passed: {result['passed']}")
        return 0 if result["passed"] else 1
    except QuotaExceededError as exc:
        print(f"Quota stop: {exc}")
        return 3
    finally:
        print(f"Quota after run: {manager.snapshot()}")
        reset_quota_manager(None)
        manager.close()


if __name__ == "__main__":
    raise SystemExit(main())
