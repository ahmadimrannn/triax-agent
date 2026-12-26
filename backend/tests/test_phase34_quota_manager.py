import pytest

from evals.eval_core.quota import QuotaExceededError, QuotaManager
from evals.phase34.quota import PhaseQuotaManager


def test_phase_caps_persist_across_daily_reset(tmp_path):
    day = ["2026-12-26"]
    daily = QuotaManager(chat_limit=20, embedding_limit=20, reserve=0, state_path=tmp_path / "daily.json",
                         today_fn=lambda: day[0])
    path = tmp_path / "phase.json"
    manager = PhaseQuotaManager(daily, path, chat_limit=2, embedding_limit=1)
    manager.count_chat()
    manager.count_embedding()
    manager.close()
    day[0] = "2026-12-27"
    manager = PhaseQuotaManager(daily, path, chat_limit=2, embedding_limit=1)
    try:
        manager.count_chat()
        with pytest.raises(QuotaExceededError):
            manager.count_chat()
        with pytest.raises(QuotaExceededError):
            manager.count_embedding()
    finally:
        manager.close()


def test_phase_lock_refuses_concurrent_runner(tmp_path):
    daily = QuotaManager(chat_limit=20, embedding_limit=20, reserve=0, state_path=tmp_path / "daily.json")
    path = tmp_path / "phase.json"
    manager = PhaseQuotaManager(daily, path)
    try:
        with pytest.raises(FileExistsError):
            PhaseQuotaManager(daily, path)
    finally:
        manager.close()
