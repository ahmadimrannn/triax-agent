import os
from uuid import UUID

from integrations.base import ChannelAdapter
from integrations.email_forward.adapter import EmailForwardAdapter
from integrations.gmail.adapter import GmailAdapter
from integrations.slack.adapter import SlackAdapter
from integrations.webhook import WebhookAdapter

ADAPTER_REGISTRY: dict[str, type[ChannelAdapter]] = {
    "gmail": GmailAdapter,
    "slack": SlackAdapter,
    "webhook": WebhookAdapter,
    "email_forward": EmailForwardAdapter,
}


def get_adapter(source: str, tenant_id: UUID, **kwargs) -> ChannelAdapter:
    """Resolve a ChannelAdapter instance from ticket.source without vendor conditionals."""
    adapter_cls = ADAPTER_REGISTRY.get(source)
    if adapter_cls is None:
        raise ValueError(f"Unsupported channel source: '{source}'. Registered: {sorted(ADAPTER_REGISTRY)}")
    return adapter_cls(tenant_id=tenant_id, **kwargs)


# Install capture adapter when eval mode is on.
if os.getenv("EVAL_MODE") == "1":
    # Import lazily to avoid circular imports.
    from evals.eval_core.capture import install_eval_capture
    # Mutate registry and loaded modules in place.
    install_eval_capture()
