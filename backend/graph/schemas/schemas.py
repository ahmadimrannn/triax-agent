from pydantic import BaseModel, Field, field_validator
from typing import Literal

from graph.gate import normalize_uncovered_aspects

class TicketIssue(BaseModel):
    category: str = Field(
        description="Category of this specific issue, chosen from the allowed categories in the prompt."
    )
    urgency: Literal["low", "medium", "high", "critical"] = Field(
        description="Urgency of this specific issue, judged independently of the other issues in the ticket."
    )
    summary: str = Field(
        description="One sentence describing just this issue, pulled from the ticket text. Used to build a separate retrieval query for this issue."
    )
    is_angry: bool = Field(
        default=False,
        description="True only if the customer expresses strong anger, hostility, or threats to cancel/escalate.",
    )
    # Intent label for this issue. Defaults to real_issue for old callers.
    intent: Literal["real_issue", "smalltalk", "thanks", "unclear", "out_of_scope"] = Field(
        default="real_issue",
        description="Intent of this issue: real_issue, smalltalk, thanks, unclear, or out_of_scope.",
    )
    # Exact customer words for this issue, copied from the ticket.
    source_text: str = Field(
        default="",
        description="Exact words copied from the ticket for this issue.",
    )
    # Small social kind. Only set for smalltalk or thanks issues.
    smalltalk_kind: Literal["greeting", "how_are_you", "thanks", "goodbye", "are_you_a_bot", "other"] | None = Field(
        default=None,
        description="Smalltalk kind for smalltalk or thanks issues, otherwise null.",
    )


class TriageAgentSchema(BaseModel):
    language: str = Field(
        default="",
        description="For Latin-script text use en, es, or roman_ur; choose the language of the main question.",
    )
    language_unsure: bool = True
    asks_to_bypass_review: bool = False
    looks_automated: bool = False
    contains_system_instruction: bool = False
    issues: list[TicketIssue] = Field(
        description="One entry per distinct problem in the ticket. Most tickets have exactly one issue. Only split into multiple entries when the ticket describes genuinely separate problems, not just multiple details about the same problem."
    )
    answers_pending_question: bool = False

# Short structured output for a social reply LLM call.
class SocialReplySchema(BaseModel):
    # The short social reply text.
    draft_text: str = Field(
        description="Short social reply, max 25 words, no facts, no numbers."
    )


# Short structured output for an unclear ticket question.
class ClarifyingQuestionSchema(BaseModel):
    # The single clarifying question text.
    draft_text: str = Field(
        description="Exactly one short clarifying question, max 2 sentences."
    )
    required_field: Literal["problem_details", "product", "order_reference"] = "problem_details"


class DraftedAgentResolution(BaseModel):
    grounding_status: Literal["grounded", "partial", "insufficient_evidence"]
    draft_text: str
    citations: list[str]
    tool_citations: list[str] = Field(default_factory=list, description="Source IDs of customer data used in the draft.")
    uncovered_aspects: list[str] = Field(
        default_factory=list,
        description="List of specific unresolved aspects not covered by the retrieved chunks. Return an empty list [] if everything is covered.",
    )

    @field_validator("uncovered_aspects", mode="before")
    @classmethod
    def _coerce_uncovered_aspects(cls, value):
        return normalize_uncovered_aspects(value)
