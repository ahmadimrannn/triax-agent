"""Render recent conversation data with a conservative offline token budget."""

from graph.prompts.prompts import _customer_data


# Count each UTF-8 byte of the prompt-ready JSON as one budget unit. This
# leaves headroom without depending on a remote model tokenizer or package download.
CONVERSATION_TOKEN_BUDGET = 8_192


def bound_recent_messages(newest_first, budget=CONVERSATION_TOKEN_BUDGET):
    window = []
    for row in newest_first:
        message = {key: row[key] for key in ("sender_role", "direction", "subject", "body")}
        candidate = [message, *window]
        if len(_customer_data(candidate).encode("utf-8")) <= budget:
            window = candidate
            continue
        if window:
            break
        # A single long message can still provide a useful excerpt.
        body = message["body"] or ""
        message["subject"] = (message["subject"] or "")[:128]
        low, high = 0, min(len(body), budget)
        while low < high:
            middle = (low + high + 1) // 2
            message["body"] = body[:middle] + "…"
            if len(_customer_data([message]).encode("utf-8")) <= budget:
                low = middle
            else:
                high = middle - 1
        message["body"] = body[:low] + "…"
        if len(_customer_data([message]).encode("utf-8")) <= budget:
            window = [message]
        break
    return window
