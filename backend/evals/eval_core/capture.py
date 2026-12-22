import os
import sys
import threading
from typing import Any

from integrations.base import ChannelAdapter


# All captured customer sends.
CAPTURED_SENDS: list[dict[str, Any]] = []
# All captured internal notifications.
CAPTURED_NOTIFIES: list[dict[str, Any]] = []
# Lock for list mutations.
_LOCK = threading.Lock()
# Optional file sink path.
_SINK_PATH: str | None = None


# Clear captured records.
def reset_capture() -> None:
    # Clear under lock.
    with _LOCK:
        # Clear sends.
        CAPTURED_SENDS.clear()
        # Clear notifies.
        CAPTURED_NOTIFIES.clear()


# Set a JSONL sink path for captured sends.
def set_capture_sink(path: str | None) -> None:
    # Store path globally.
    global _SINK_PATH
    # Save path.
    _SINK_PATH = path


# Append one capture record safely.
def _record(bucket: list[dict[str, Any]], record: dict[str, Any]) -> None:
    # Lock list updates.
    with _LOCK:
        # Add record.
        bucket.append(record)
        # Write sink line when configured.
        if _SINK_PATH and bucket is CAPTURED_SENDS:
            # Open append.
            with open(_SINK_PATH, "a", encoding="utf-8") as handle:
                # Write JSON line.
                handle.write(__import__("json").dumps(record, ensure_ascii=False) + "\n")


# Adapter that stores every send in memory.
class CapturingAdapter(ChannelAdapter):
    # Store tenant and integration ids.
    def __init__(self, tenant_id=None, integration_id=None, **kwargs):
        # Save tenant id.
        self.tenant_id = tenant_id
        # Save integration id.
        self.integration_id = integration_id
        # Save extra kwargs.
        self.kwargs = kwargs

    # Minimal inbound parser for eval mode.
    def parse_inbound(self, raw: Any):
        # Return raw normalized ticket directly.
        return raw

    # Capture one customer reply.
    async def send_reply(self, ticket, text: str) -> str | None:
        # Build send record.
        record = {
            "kind": "send_reply",
            "tenant_id": str(self.tenant_id or getattr(ticket, "tenant_id", "")),
            "source": getattr(ticket, "source", ""),
            "external_id": getattr(ticket, "external_id", ""),
            "sender": getattr(ticket, "sender", ""),
            "subject": getattr(ticket, "subject", ""),
            "text": text,
        }
        # Store record.
        _record(CAPTURED_SENDS, record)
        # Return fake message id.
        return f"captured-{len(CAPTURED_SENDS)}"

    # Capture one internal notification.
    async def notify(self, message: str) -> None:
        # Build notify record.
        record = {"kind": "notify", "tenant_id": str(self.tenant_id or ""), "message": message}
        # Store record.
        _record(CAPTURED_NOTIFIES, record)

    # Capture Slack review post requests.
    async def post_review_request(self, state: dict, channel_id: str) -> dict:
        # Build notify record.
        record = {
            "kind": "slack_review",
            "tenant_id": str(self.tenant_id or ""),
            "channel_id": channel_id,
            "ticket_id": str(state.get("ticket_id") or ""),
        }
        # Store record.
        _record(CAPTURED_NOTIFIES, record)
        # Return fake Slack timestamp.
        return {"channel_id": channel_id, "message_ts": "captured-review"}

    # Reject real webhook verification in eval mode.
    def verify_request(self, headers: dict[str, str], body: bytes) -> bool:
        # Never validate real signatures in eval mode.
        return True


# Read captured sends as a list copy.
def get_captured_sends() -> list[dict[str, Any]]:
    # Lock read.
    with _LOCK:
        # Return copy.
        return list(CAPTURED_SENDS)


# Read captured notifications as a list copy.
def get_captured_notifies() -> list[dict[str, Any]]:
    # Lock read.
    with _LOCK:
        # Return copy.
        return list(CAPTURED_NOTIFIES)


# True when eval mode is enabled.
def capture_active() -> bool:
    # Read env directly.
    return os.getenv("EVAL_MODE") == "1"


# Install capture adapter and patch loaded modules.
def install_eval_capture() -> None:
    # Import registry from sys.modules to avoid circular imports.
    registry = sys.modules.get("integrations.registry")
    # Import if not loaded yet.
    if registry is None:
        # Import registry.
        import integrations.registry as registry  # type: ignore
    # Mutate registry dict in place.
    for key in list(registry.ADAPTER_REGISTRY.keys()):
        # Replace each class with capture adapter.
        registry.ADAPTER_REGISTRY[key] = CapturingAdapter

    # Build resolver that always returns capture adapter.
    def _capture_get_adapter(source: str, tenant_id, **kwargs):
        # Return capture adapter.
        return CapturingAdapter(tenant_id=tenant_id, **kwargs)

    # Patch registry resolver.
    registry.get_adapter = _capture_get_adapter
    # Patch the Slack adapter module when loaded.
    slack_module = sys.modules.get("integrations.slack.adapter")
    # Replace direct SlackAdapter imports from now on.
    if slack_module is not None and hasattr(slack_module, "SlackAdapter"):
        # Use capture adapter class.
        setattr(slack_module, "SlackAdapter", CapturingAdapter)
    # Patch already loaded graph and worker modules.
    for module_name in ("graph.nodes.auto_send", "graph.nodes.human_review", "worker"):
        # Read loaded module.
        module = sys.modules.get(module_name)
        # Skip missing modules.
        if module is None:
            # Next module.
            continue
        # Patch get_adapter references.
        if hasattr(module, "get_adapter"):
            # Use capture resolver.
            setattr(module, "get_adapter", _capture_get_adapter)
        # Patch direct SlackAdapter references.
        if hasattr(module, "SlackAdapter"):
            # Use capture adapter class.
            setattr(module, "SlackAdapter", CapturingAdapter)


# Auto install when registry loads with eval mode on.
def maybe_install_on_import() -> None:
    # Install only in eval mode.
    if capture_active():
        # Mutate registry in place.
        install_eval_capture()
