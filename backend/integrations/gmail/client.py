import asyncio
from typing import Any


async def resolve_label_id(service: Any, label_name: str = "support") -> str:
    """Resolve a human-readable Gmail label name (e.g. 'support') to its label ID."""
    resp = await asyncio.to_thread(service.users().labels().list(userId="me").execute)
    labels = resp.get("labels", [])
    target = label_name.strip().lower()

    for label in labels:
        if (label.get("name") or "").strip().lower() == target:
            return label["id"]

    available = sorted(label.get("name", "") for label in labels)
    raise ValueError(f"Gmail label '{label_name}' not found. Available labels: {available}")


async def fetch_unread_messages(
    service: Any,
    label_name: str = "support",
    max_results: int = 10,
    unread_only: bool = True,
) -> list[dict[str, Any]]:
    """
    Fetch messages from a dedicated Gmail label using format='full'.
    """
    label_id = await resolve_label_id(service, label_name=label_name)
    list_kwargs: dict[str, Any] = {
        "userId": "me",
        "labelIds": [label_id],
        "maxResults": max_results,
    }
    if unread_only:
        list_kwargs["q"] = "is:unread"

    list_resp = await asyncio.to_thread(
        service.users().messages().list(**list_kwargs).execute
    )

    message_refs = list_resp.get("messages", [])
    messages: list[dict[str, Any]] = []

    for ref in message_refs:
        full_msg = await asyncio.to_thread(
            service.users().messages().get(userId="me", id=ref["id"], format="full").execute
        )
        messages.append(full_msg)

    return messages
