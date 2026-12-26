import pytest

from scripts import safe_test_database as safety


def setup_urls(monkeypatch, *, main="postgresql://user:pw@main.example/db",
               evaluation="postgresql://user:pw@eval.example/db"):
    monkeypatch.delenv("POSTGRES_URI", raising=False)
    monkeypatch.delenv("EVAL_DATABASE_URL", raising=False)
    monkeypatch.setattr(safety, "dotenv_values", lambda path: (
        {"POSTGRES_URI": main} if path.name == ".env" else {"EVAL_DATABASE_URL": evaluation}
    ))


def test_selects_eval_and_unsets_eval_mode(monkeypatch):
    setup_urls(monkeypatch)
    monkeypatch.setenv("EVAL_MODE", "1")
    assert safety.configure_test_environment() == "eval.example"
    assert safety.os.environ["POSTGRES_URI"].endswith("@eval.example/db")
    assert "EVAL_MODE" not in safety.os.environ
    assert safety.assert_current_test_database() == "eval.example"


@pytest.mark.parametrize("candidate", [
    "postgresql://user:pw@main.example/db",
    "postgresql://user:pw@eval.example/db?host=main.example",
    "postgresql://user:pw@eval.example/db?hostaddr=127.0.0.1",
    "postgresql://user:pw@eval.example,main.example/db",
])
def test_rejects_main_or_host_overrides(monkeypatch, candidate):
    setup_urls(monkeypatch, evaluation=candidate)
    with pytest.raises(RuntimeError):
        safety.select_safe_test_database()


def test_rejects_direct_main_database_for_migration_test(monkeypatch):
    setup_urls(monkeypatch)
    monkeypatch.setenv("POSTGRES_URI", "postgresql://user:pw@main.example/db")
    with pytest.raises(RuntimeError):
        safety.assert_current_test_database()
