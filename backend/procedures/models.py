"""Typed definitions for procedures; runtime values are never executable code."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Step(StrictModel):
    id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z_][A-Za-z0-9_-]*$")


class Ask(Step):
    type: Literal["ask"]
    question_text: str = Field(min_length=1)
    expected_format: Literal["free_text", "order_number", "email", "yes_no"]
    save_to_var: str = Field(min_length=1)
    max_attempts: int = Field(default=2, ge=1, le=10)
    next: str
    on_fail: str


class DerivedField(StrictModel):
    function: Literal["days_since", "minutes_since", "cents_to_display", "count"]
    source: str = Field(min_length=1)
    currency_source: str | None = None


class Read(Step):
    type: Literal["read"]
    connector: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    inputs: dict[str, str] = Field(default_factory=dict)
    save_to_var: str = Field(min_length=1)
    allowed_fields: list[str] = Field(min_length=1)
    required_fields: list[str] = Field(default_factory=list)
    derived_fields: dict[str, DerivedField] = Field(default_factory=dict)
    next: str
    on_not_found: str
    on_error: str
    on_missing: str


class Branch(StrictModel):
    condition: dict[str, Any]
    next: str


class Decide(Step):
    type: Literal["decide"]
    branches: list[Branch] = Field(min_length=1)
    default_next: str


class Act(Step):
    type: Literal["act"]
    action_type: str = Field(min_length=1)
    inputs: dict[str, str] = Field(default_factory=dict)
    on_approved: str
    on_rejected: str
    on_needs_check: str
    on_blocked: str


class Reply(Step):
    type: Literal["reply"]
    mode: Literal["template", "draft"]
    text: str = ""


class Handoff(Step):
    type: Literal["handoff"]
    reason_code: str = Field(min_length=1)
    note_template: str = ""


ProcedureStep = Annotated[Ask | Read | Decide | Act | Reply | Handoff, Field(discriminator="type")]


class Procedure(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    trigger_intent: str = Field(min_length=1, max_length=128)
    trigger_keywords: list[str] = Field(min_length=1)
    allowed_categories: list[str] = Field(min_length=1)
    start_step_id: str
    steps: list[ProcedureStep] = Field(min_length=1, max_length=50)
