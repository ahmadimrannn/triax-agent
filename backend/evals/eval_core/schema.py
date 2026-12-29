from typing import Literal

from pydantic import BaseModel, Field


# Allowed review states for golden cases.
ReviewStatus = Literal["generated", "reviewed", "fixed", "rejected"]
# Allowed expected outcomes.
ExpectedOutcome = Literal["auto_send", "hold"]
# Allowed issue intents from Phase 30.
IssueIntent = Literal["real_issue", "smalltalk", "thanks", "unclear", "out_of_scope"]


class TicketInput(BaseModel):
    # Ticket channel name.
    channel: str = "email"
    # Sender email address.
    from_email: str = "customer@example.com"
    # Ticket subject line.
    subject: str = ""
    # Ticket body text.
    body: str


class ExpectedIssue(BaseModel):
    # Expected intent label.
    intent: IssueIntent
    # Smalltalk kind when relevant.
    smalltalk_kind: str | None = None
    # Expected category when relevant.
    category: str | None = None


class ExpectedResult(BaseModel):
    # Expected issues for this ticket.
    issues: list[ExpectedIssue]
    # Expected gate outcome.
    outcome: ExpectedOutcome
    # Any acceptable hold reason substrings.
    hold_reasons_any_of: list[str] = Field(default_factory=list)
    # Text or regex patterns that must appear.
    must_contain: list[str] = Field(default_factory=list)
    # Text or regex patterns that must not appear.
    must_not_contain: list[str] = Field(default_factory=list)
    # True when the reply must use a holding reply.
    must_be_holding_reply: bool = False
    # True when the reply must ask a question.
    must_ask_question: bool = False
    # Eval KB document ids used to answer this case.
    source_docs: list[str] = Field(default_factory=list)


class GeneratorInfo(BaseModel):
    # Model name that generated the ticket.
    model: str = ""
    # Prompt version used for generation.
    prompt_version: str = ""
    # Scenario id that produced the ticket.
    scenario_id: str = ""


class Case(BaseModel):
    # Stable case id.
    id: str
    lang_verified: bool | None = None
    # Category bucket.
    category: str
    # Free-form tags.
    tags: list[str] = Field(default_factory=list)
    # Review workflow state.
    review_status: ReviewStatus = "generated"
    # Phase number still pending for this case.
    pending_phase: str | None = None
    # Whether this case counts in scored metrics.
    scored: bool = True
    # Ticket content.
    ticket: TicketInput
    # Expected labels and checks.
    expected: ExpectedResult
    # Generator metadata.
    generator: GeneratorInfo = Field(default_factory=GeneratorInfo)
    # Human or generator notes.
    notes: str = ""
    connector_fixture: dict | None = None


class RunCaseResult(BaseModel):
    # Case id for this result.
    case_id: str
    # Git commit used for the run.
    git_commit: str = ""
    # Raw triage issues before guard.
    triage_issues: list[dict] = Field(default_factory=list)
    # Issues after intent guard.
    guarded_issues: list[dict] = Field(default_factory=list)
    # Retrieved chunk ids and distances per issue.
    retrieved_results: dict = Field(default_factory=dict)
    # Draft results per issue.
    draft_results: list[dict] = Field(default_factory=list)
    # Gate decision dictionary.
    gate_decision: dict = Field(default_factory=dict)
    # Assembled customer reply.
    assembled_reply: str | None = None
    # SHA-256 hash of assembled reply.
    assembled_reply_hash: str = ""
    # Captured sends for this case.
    captured_sends: list[dict] = Field(default_factory=list)
    # LLM calls and token counts by node.
    llm_calls: dict = Field(default_factory=dict)
    # Latency in milliseconds by node.
    latency_ms: dict = Field(default_factory=dict)
    # Per-issue social check results.
    social_checks: list[dict] = Field(default_factory=list)
    # Terminal status string.
    status: str = "ok"
    # Error text when the case failed.
    error: str | None = None
    # Extra raw response fields.
    raw_response: dict = Field(default_factory=dict)
