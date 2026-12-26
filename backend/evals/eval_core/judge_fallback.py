"""Use configured judge credentials without repeating successful evaluations."""

import os
import time

from evals.eval_core.judge import GroqJudgeClient


class FallbackJudgeClient:
    def __init__(self, clients, *, min_interval=6.2):
        if not clients:
            raise ValueError("At least one judge credential is required")
        self.clients = clients
        self.min_interval = min_interval
        self.next_request = 0.0
        self.active = 0

    def complete(self, prompt):
        last_error = None
        for offset in range(len(self.clients)):
            index = (self.active + offset) % len(self.clients)
            delay = self.next_request - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self.next_request = time.monotonic() + self.min_interval
            try:
                response = self.clients[index].complete(prompt)
                self.active = index
                return response
            except Exception as exc:
                if getattr(exc, "status_code", None) != 429 and "429" not in str(exc):
                    raise
                last_error = exc
        raise last_error


def configured_judge_client(model):
    names = ("GROQ_API_KEY", "GROQ_API_KEY_FALLBACK", "GROQ_API_KEY_FALLBACK_NEW")
    keys = list(dict.fromkeys(os.environ[name] for name in names if os.environ.get(name)))
    return FallbackJudgeClient([GroqJudgeClient(model, api_key=key) for key in keys])
