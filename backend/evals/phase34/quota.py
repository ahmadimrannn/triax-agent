"""Enforce per-phase limits in addition to the existing daily quota manager."""

import json
import os
from pathlib import Path
from threading import Lock

from evals.eval_core.quota import QuotaExceededError, QuotaStartError


class PhaseQuotaManager:
    def __init__(self, daily, path: Path, *, chat_limit=300, embedding_limit=250):
        self.daily = daily
        self.path = Path(path)
        self.lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        self._thread_lock = Lock()
        self.chat_limit = chat_limit
        self.embedding_limit = embedding_limit
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
            self.chat = int(saved.get("chat", 0))
            self.embedding = int(saved.get("embedding", 0))
            if self.chat < 0 or self.embedding < 0:
                raise ValueError("Negative phase quota counts")
        except Exception:
            self.close()
            raise

    def close(self):
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None
            self.lock_path.unlink()

    def _save(self):
        temp = self.path.with_suffix(self.path.suffix + ".tmp")
        temp.write_text(json.dumps({"chat": self.chat, "embedding": self.embedding}), encoding="utf-8")
        temp.replace(self.path)

    def count_chat(self, calls=1):
        with self._thread_lock:
            if calls < 1 or self.chat + calls > self.chat_limit:
                raise QuotaExceededError("Phase chat call limit reached")
            self.chat += calls
            self._save()
            return self.daily.count_chat(calls)

    def count_embedding(self, calls=1):
        with self._thread_lock:
            if calls < 1 or self.embedding + calls > self.embedding_limit:
                raise QuotaExceededError("Phase embedding call limit reached")
            self.embedding += calls
            self._save()
            return self.daily.count_embedding(calls)

    def check_can_start(self, chat_estimate, embedding_estimate):
        if self.chat + chat_estimate > self.chat_limit or self.embedding + embedding_estimate > self.embedding_limit:
            raise QuotaStartError("Estimated calls exceed remaining Phase 34 allowance")
        self.daily.check_can_start(chat_estimate, embedding_estimate)

    def snapshot(self):
        return {"phase_chat": self.chat, "phase_chat_limit": self.chat_limit,
                "phase_embedding": self.embedding, "phase_embedding_limit": self.embedding_limit,
                "daily": self.daily.snapshot()}
