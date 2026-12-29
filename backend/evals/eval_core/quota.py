import json
import os
from datetime import datetime, timezone
from pathlib import Path


# Default quota state file in the eval results folder.
DEFAULT_STATE_PATH = Path(__file__).resolve().parents[1] / "results" / ".quota_state.json"


class QuotaExceededError(RuntimeError):
    # Exit code for clean quota stop.
    exit_code = 3


class QuotaStartError(RuntimeError):
    # Raised when estimate does not fit in remaining quota.
    pass


# Read an integer env value with default.
def _env_int(name: str, default: int) -> int:
    # Read raw value.
    raw = os.getenv(name)
    # Use default when missing.
    if raw is None or not str(raw).strip():
        # Return default.
        return default
    # Convert value.
    return int(raw)


# Current UTC date key.
def _utc_today() -> str:
    # Return ISO date string.
    return datetime.now(timezone.utc).date().isoformat()


class QuotaManager:
    # Two daily Gemini counters persisted in one JSON file.
    def __init__(
        self,
        *,
        chat_limit: int | None = None,
        embedding_limit: int | None = None,
        reserve: int | None = None,
        state_path: str | Path | None = None,
        today_fn=_utc_today,
    ):
        # Read chat daily limit.
        self.chat_limit = chat_limit if chat_limit is not None else _env_int("EVAL_GEMINI_RPD", 500)
        # Read embedding daily limit.
        self.embedding_limit = (
            embedding_limit if embedding_limit is not None else _env_int("EVAL_EMBED_RPD", 500)
        )
        # Reserve calls for safety.
        self.reserve = reserve if reserve is not None else _env_int("EVAL_QUOTA_RESERVE", 40)
        # Store state path.
        self.state_path = Path(state_path or os.getenv("EVAL_QUOTA_STATE") or DEFAULT_STATE_PATH)
        # Store date provider.
        self.today_fn = today_fn
        # Load current state.
        self.date, self.chat, self.embedding = self._load()

    # Read persisted counts, resetting on a new UTC day.
    def _load(self) -> tuple[str, int, int]:
        # Current date key.
        today = self.today_fn()
        # Start at zero.
        chat = 0
        # Start at zero.
        embedding = 0
        # Read existing file when present.
        if self.state_path.exists():
            # Catch bad state files.
            try:
                # Parse json.
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                # Continue only on the same date.
                if data.get("date") == today:
                    # Read chat count.
                    chat = int(data.get("chat", 0))
                    # Read embedding count.
                    embedding = int(data.get("embedding", 0))
            # Ignore corrupt state.
            except Exception:
                # Reset to zero.
                chat = 0
                # Reset to zero.
                embedding = 0
        # Return state tuple.
        return today, chat, embedding

    # Write state to disk.
    def _save(self) -> None:
        # Create parent folder.
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        # Build state row.
        data = {"date": self.date, "chat": self.chat, "embedding": self.embedding}
        # Write temp file first.
        tmp = self.state_path.with_suffix(".tmp")
        # Save json text.
        tmp.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        # Replace target atomically.
        tmp.replace(self.state_path)

    # Refresh state when date changed.
    def _refresh_date(self) -> None:
        # Read today.
        today = self.today_fn()
        # Reset counters on date change.
        if today != self.date:
            # Store new date.
            self.date = today
            # Reset chat.
            self.chat = 0
            # Reset embeddings.
            self.embedding = 0

    # Count one chat call and enforce limit.
    def count_chat(self, calls: int = 1) -> int:
        # Refresh date first.
        self._refresh_date()
        # Check limit before incrementing.
        if self.chat + calls > self.chat_limit:
            # Persist current state.
            self._save()
            # Raise clear stop error.
            raise QuotaExceededError(
                f"Daily chat quota reached ({self.chat}/{self.chat_limit}). Resume tomorrow or raise EVAL_GEMINI_RPD."
            )
        # Increment chat count.
        self.chat += calls
        # Persist state.
        self._save()
        # Return new count.
        return self.chat

    # Count one embedding call and enforce limit.
    def count_embedding(self, calls: int = 1) -> int:
        # Refresh date first.
        self._refresh_date()
        # Check limit before incrementing.
        if self.embedding + calls > self.embedding_limit:
            # Persist current state.
            self._save()
            # Raise clear stop error.
            raise QuotaExceededError(
                f"Daily embedding quota reached ({self.embedding}/{self.embedding_limit}). Resume tomorrow or raise EVAL_EMBED_RPD."
            )
        # Increment embedding count.
        self.embedding += calls
        # Persist state.
        self._save()
        # Return new count.
        return self.embedding

    # Remaining chat calls after reserve.
    def chat_available(self) -> int:
        # Refresh date.
        self._refresh_date()
        # Return non-negative remaining count.
        return max(0, self.chat_limit - self.chat - self.reserve)

    # Remaining embedding calls after reserve.
    def embedding_available(self) -> int:
        # Refresh date.
        self._refresh_date()
        # Return non-negative remaining count.
        return max(0, self.embedding_limit - self.embedding - self.reserve)

    # Refuse a run whose estimate exceeds remaining quota.
    def check_can_start(self, chat_estimate: int, embedding_estimate: int) -> None:
        # Read chat space.
        chat_left = self.chat_available()
        # Read embedding space.
        embed_left = self.embedding_available()
        # Check both buckets.
        if chat_estimate > chat_left or embedding_estimate > embed_left:
            # Raise clear estimate error.
            raise QuotaStartError(
                "Run estimate does not fit remaining quota: "
                f"chat estimate {chat_estimate} vs available {chat_left}; "
                f"embedding estimate {embedding_estimate} vs available {embed_left}."
            )

    # Return state snapshot.
    def snapshot(self) -> dict:
        # Refresh date.
        self._refresh_date()
        # Return readable state.
        return {
            "date": self.date,
            "chat": self.chat,
            "chat_limit": self.chat_limit,
            "chat_available": self.chat_available(),
            "embedding": self.embedding,
            "embedding_limit": self.embedding_limit,
            "embedding_available": self.embedding_available(),
            "reserve": self.reserve,
        }


class RunBudgetQuota(QuotaManager):
    """Enforce additional per-process limits even across a UTC date change."""
    def __init__(self, *, chat_budget: int, embedding_budget: int, **kwargs):
        super().__init__(**kwargs)
        self.chat_budget = chat_budget
        self.embedding_budget = embedding_budget
        self.run_chat = 0
        self.run_embedding = 0

    def count_chat(self, calls: int = 1) -> int:
        if self.run_chat + calls > self.chat_budget:
            raise QuotaExceededError("Run chat call budget reached")
        result = super().count_chat(calls)
        self.run_chat += calls
        return result

    def count_embedding(self, calls: int = 1) -> int:
        if self.run_embedding + calls > self.embedding_budget:
            raise QuotaExceededError("Run embedding call budget reached")
        result = super().count_embedding(calls)
        self.run_embedding += calls
        return result

    def chat_available(self) -> int:
        return min(super().chat_available(), self.chat_budget - self.run_chat)

    def embedding_available(self) -> int:
        return min(super().embedding_available(), self.embedding_budget - self.run_embedding)


# Cached manager used by production hooks.
_MANAGER: QuotaManager | None = None


# Get or create the shared manager.
def get_quota_manager() -> QuotaManager:
    # Use global cache.
    global _MANAGER
    # Create on first use.
    if _MANAGER is None:
        # Build manager from env.
        _MANAGER = QuotaManager()
    # Return manager.
    return _MANAGER


# Reset cache for tests.
def reset_quota_manager(manager: QuotaManager | None = None) -> None:
    # Replace global manager.
    global _MANAGER
    # Set provided manager or none.
    _MANAGER = manager


# Count a chat call only in eval mode.
def count_chat_call() -> None:
    # Skip normal mode.
    if os.getenv("EVAL_MODE") != "1":
        # No action.
        return
    # Count through manager.
    get_quota_manager().count_chat()


# Count an embedding call only in eval mode.
def count_embedding_call() -> None:
    # Skip normal mode.
    if os.getenv("EVAL_MODE") != "1":
        # No action.
        return
    # Count through manager.
    get_quota_manager().count_embedding()


# Check whether an error looks like a daily quota stop.
def is_daily_quota_error(exc: Exception) -> bool:
    # Lowercase error text.
    text = str(exc).lower()
    # Look for daily or quota words.
    return "429" in text and ("daily" in text or "quota" in text or "resource_exhausted" in text)
