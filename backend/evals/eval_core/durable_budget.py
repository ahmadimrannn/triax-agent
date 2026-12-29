"""Persist a single evaluation run's attempt budget across restarts."""
import sqlite3

from evals.eval_core.quota import QuotaExceededError, RunBudgetQuota


class DurableRunBudgetQuota(RunBudgetQuota):
    def __init__(self, *, ledger, initial_chat=0, initial_embedding=0, **kwargs):
        super().__init__(**kwargs)
        self.ledger = str(ledger)
        with sqlite3.connect(self.ledger) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS budget (id INTEGER PRIMARY KEY CHECK(id=1), chat INTEGER NOT NULL, embedding INTEGER NOT NULL, chat_limit INTEGER NOT NULL, embedding_limit INTEGER NOT NULL)")
            conn.execute("INSERT OR IGNORE INTO budget VALUES (1, ?, ?, ?, ?)",
                         (initial_chat, initial_embedding, self.chat_budget, self.embedding_budget))
            row = conn.execute("SELECT chat, embedding, chat_limit, embedding_limit FROM budget WHERE id=1").fetchone()
            if row[2:] != (self.chat_budget, self.embedding_budget) or min(row[:2]) < 0 or row[0] > row[2] or row[1] > row[3]:
                raise RuntimeError("Evaluation budget ledger is inconsistent")
            self.run_chat, self.run_embedding = row[:2]

    def _reserve(self, kind, calls):
        if calls <= 0 or kind not in {"chat", "embedding"}:
            raise ValueError("Invalid model attempt reservation")
        with sqlite3.connect(self.ledger, timeout=30, isolation_level=None) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT chat, embedding, chat_limit, embedding_limit FROM budget WHERE id=1").fetchone()
            if not row or row[2:] != (self.chat_budget, self.embedding_budget):
                raise RuntimeError("Evaluation budget ledger is inconsistent")
            chat, embedding, chat_limit, embedding_limit = row
            current, limit = (chat, chat_limit) if kind == "chat" else (embedding, embedding_limit)
            if current + calls > limit:
                raise QuotaExceededError(f"Run {kind} call budget reached")
            conn.execute(f"UPDATE budget SET {kind} = {kind} + ? WHERE id=1", (calls,))
            conn.execute("COMMIT")
            self.run_chat, self.run_embedding = chat, embedding

    def count_chat(self, calls=1):
        self._reserve("chat", calls)
        return super().count_chat(calls)

    def count_embedding(self, calls=1):
        self._reserve("embedding", calls)
        return super().count_embedding(calls)
