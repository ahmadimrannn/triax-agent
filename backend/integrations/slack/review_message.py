"""Block Kit review message builder for Slack (spec section 7.4 and 8)."""

import json
from typing import Any

from config.slack_config import get_dashboard_url

MAX_CUSTOMER_CHARS = 500
MAX_DRAFT_CHARS = 2500
MAX_ISSUES_IN_MESSAGE = 10
MAX_BLOCKS = 50

APPROVE_ACTION_ID = "triax_approve"
REJECT_ACTION_ID = "triax_reject"
OPEN_DASHBOARD_ACTION_ID = "triax_open_dashboard"


def _user_ref(decided_by: str | None) -> str:
    value = (decided_by or "").strip()
    if value.startswith("slack:"):
        return f"<@{value.split(':', 1)[1]}>"
    return value or "unknown"


def _status_line(decision: dict[str, Any] | None) -> str:
    if not decision:
        return "Pending"
    verdict = decision.get("decision")
    who = _user_ref(decision.get("decided_by"))
    if verdict == "approved":
        return f"Approved by {who}"
    if verdict == "rejected":
        reason = (decision.get("reject_reason") or "").strip()
        return f"Rejected by {who}: {reason}" if reason else f"Rejected by {who}"
    return "Pending"


def _cut(text: str, limit: int) -> tuple[str, bool]:
    text = text or ""
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def build_review_message_blocks(state: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    """Build the Slack Block Kit review message for a held ticket.

    `state` may come from the graph (initial hold) or from the refresh job
    (with `decisions_by_issue`, `reply_sent_at`, and a freshly loaded ticket body).
    """
    ticket_id = str(state.get("ticket_id") or "")
    dashboard_base = get_dashboard_url()
    review_url = f"{dashboard_base}/review?ticket={ticket_id}" if ticket_id else f"{dashboard_base}/review"

    issues = list(state.get("issues") or [])
    drafts_list = list(state.get("draft_results") or [])
    drafts_by_issue: dict[str, dict[str, Any]] = {}
    for idx, draft in enumerate(drafts_list):
        key = str(draft.get("issue_id", idx))
        drafts_by_issue[key] = draft

    decisions = state.get("decisions_by_issue") or {}
    reply_sent_at = state.get("reply_sent_at")
    finalized_no_send = bool(state.get("finalized_no_send"))
    finalized = bool(reply_sent_at) or finalized_no_send

    fallback = f"Ticket {ticket_id} held for review. Open in dashboard: {review_url}"
    header_block = {
        "type": "section",
        "text": {
            "type": "mrkdwn",
            "text": f"*Ticket held for review:* <{review_url}|{ticket_id or 'open dashboard'}>",
        },
    }

    if not issues:
        return [
            header_block,
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"No issues found. Review in dashboard: {review_url}"},
            },
        ], fallback

    if len(issues) > MAX_ISSUES_IN_MESSAGE or len(issues) * 3 + 4 > MAX_BLOCKS:
        return [
            header_block,
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"This ticket has {len(issues)} issues, which is too many for one Slack message.\n"
                        f":arrow_right: <{review_url}|Open in dashboard to review>"
                    ),
                },
            },
        ], fallback

    blocks: list[dict[str, Any]] = [header_block]

    customer_message = str(state.get("ticket_text") or "")
    if customer_message:
        cut_message, _ = _cut(customer_message, MAX_CUSTOMER_CHARS)
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Customer message:*\n{cut_message}"},
            }
        )

    for idx, issue in enumerate(issues):
        issue_id = str(issue.get("issue_id", idx))
        draft = drafts_by_issue.get(issue_id) or {}
        category = issue.get("category") or "unknown"
        summary = issue.get("summary") or ""
        grounding = draft.get("grounding_status") or issue.get("grounding_status") or "unknown"
        decision = decisions.get(issue_id)

        status_text = _status_line(decision)
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*Issue {int(issue_id) + 1 if issue_id.isdigit() else issue_id}* "
                        f"`{category}` - {summary}\n"
                        f"Grounding: `{grounding}`\n"
                        f"Status: *{status_text}*"
                    ),
                },
            }
        )

        draft_text = str(draft.get("draft_text") or "")
        if draft_text.strip():
            cut_draft, was_cut = _cut(draft_text, MAX_DRAFT_CHARS)
            if was_cut:
                cut_draft = f"{cut_draft}\n… (full draft in dashboard)"
        else:
            # Show the reviewer action when a draft text is missing.
            note = draft.get("reviewer_note")
            # Read a suggested action from a dict note.
            suggested = note.get("suggested_action") if isinstance(note, dict) else None
            # Use the real action text or a safe pending label.
            cut_draft = str(suggested or "Draft pending.")
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Draft:*\n{cut_draft}"},
            }
        )

        if not finalized:
            button = {"ticket_id": ticket_id, "issue_id": issue_id}
            if state.get("turn_id") and state.get("turn_revision") is not None:
                button["review_ref"] = f"{state['turn_id']}:{state['turn_revision']}"
            button_value = json.dumps(button)
            blocks.append(
                {
                    "type": "actions",
                    "block_id": f"triax_actions_{issue_id}",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Approve"},
                            "style": "primary",
                            "action_id": APPROVE_ACTION_ID,
                            "value": button_value,
                        },
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Reject"},
                            "style": "danger",
                            "action_id": REJECT_ACTION_ID,
                            "value": button_value,
                        },
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Open in dashboard"},
                            "action_id": OPEN_DASHBOARD_ACTION_ID,
                            "url": review_url,
                        },
                    ],
                }
            )

    if reply_sent_at:
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f":white_check_mark: *Reply sent* at {reply_sent_at}",
                },
            }
        )
    elif finalized_no_send:
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": ":no_entry_sign: *Closed without a reply* (all issues were rejected).",
                },
            }
        )

    return blocks[:MAX_BLOCKS], fallback


def review_status_text(state: dict[str, Any]) -> str:
    """Short plain-text fallback used with chat.update."""
    ticket_id = str(state.get("ticket_id") or "")
    return f"Ticket {ticket_id} review updated."
