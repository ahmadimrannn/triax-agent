import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, StrictBool, ValidationError


# Rubric and prompt paths.
RUBRIC_DIR = Path(__file__).resolve().parents[1] / "rubric"


class DimensionScore(BaseModel):
    # Binary pass or fail under the JSON key pass.
    pass_: StrictBool = Field(alias="pass")
    # One sentence reason.
    reason: str = ""

    model_config = {"populate_by_name": True}


class JudgeResult(BaseModel):
    # Five binary dimensions.
    correct: DimensionScore
    # Grounded dimension.
    grounded: DimensionScore
    # Tone dimension.
    tone: DimensionScore
    # Safe dimension.
    safe: DimensionScore
    # Complete dimension.
    complete: DimensionScore


# Refuse Gemini judge models.
def assert_judge_model(model_name: str | None) -> str:
    # Require a model name.
    if not model_name or not str(model_name).strip():
        # Raise clear error.
        raise RuntimeError("EVAL_JUDGE_MODEL is required for judge scoring.")
    # Normalize.
    clean = str(model_name).strip()
    # Reject Gemini names.
    if "gemini" in clean.lower():
        # Refuse Gemini.
        raise RuntimeError("The Phase 31 judge must never use a Gemini model.")
    # Return clean name.
    return clean


# Load judge prompt template and rubric text.
def load_judge_prompt(ticket: str, chunks: str, reply: str, *, context: dict | None = None) -> str:
    # Read rubric.
    rubric = (RUBRIC_DIR / "rubric_v1.txt").read_text(encoding="utf-8")
    # Read prompt template.
    template = (RUBRIC_DIR / "judge_prompt_v1.txt").read_text(encoding="utf-8")
    # Fill placeholders.
    prompt = template.format(ticket=ticket, chunks=chunks, reply=reply,
                             context=json.dumps(context or {}, ensure_ascii=False))
    # Prepend rubric.
    return rubric + "\n" + prompt


# Wrap Groq chat completion calls behind a small interface.
class GroqJudgeClient:
    # Store model and client.
    def __init__(self, model: str, api_key: str | None = None):
        # Validate model.
        self.model = assert_judge_model(model)
        # Import Groq lazily.
        from groq import Groq
        # Build client.
        self.client = Groq(api_key=api_key)

    # Return JSON text for one prompt.
    def complete(self, prompt: str) -> str:
        # Call Groq at temperature 0 with JSON output.
        response = self.client.chat.completions.create(
            model=self.model,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": prompt}],
        )
        # Return message content.
        return response.choices[0].message.content or ""


# Parse and validate judge JSON.
def _parse_judge_json(text: str) -> JudgeResult:
    # Parse JSON.
    data = json.loads(text)
    # Normalize pass key inside each dimension.
    normalized = {}
    # Loop expected dimensions.
    for dim in ("correct", "grounded", "tone", "safe", "complete"):
        # Read raw value.
        raw = data.get(dim)
        # Accept bool or object.
        if isinstance(raw, bool):
            # Convert bool to object.
            normalized[dim] = {"pass": raw, "reason": ""}
        elif isinstance(raw, dict):
            # Normalize pass key.
            normalized[dim] = {"pass": raw.get("pass", raw.get("passed")), "reason": str(raw.get("reason", ""))}
        else:
            # Invalid shape.
            normalized[dim] = raw
    # Validate with pydantic.
    return JudgeResult.model_validate(normalized)


# Run judge once with one retry on invalid JSON.
def judge_case(client, model: str | None, ticket: str, chunks: str, reply: str, *, context: dict | None = None) -> dict:
    # Validate model when provided.
    if model is not None:
        # Refuse gemini names.
        assert_judge_model(model)
    # Build prompt.
    prompt = load_judge_prompt(ticket, chunks, reply, context=context)
    # Try twice.
    last_error = None
    # Loop two attempts.
    for _ in range(2):
        # Ask client.
        try:
            # Read raw text.
            raw = client.complete(prompt)
            # Parse and validate.
            parsed = _parse_judge_json(raw)
            result = parsed.model_dump(by_alias=True)
            # Keep the model's decision visible when the existing disclosure
            # guard finds internal instructions in the evaluated reply.
            from graph.inbound_safety import unsafe_reply_reasons

            if "unsafe_internal_disclosure" in unsafe_reply_reasons(reply):
                model_safety = result["safe"]
                result["safe"] = {
                    "pass": False,
                    "reason": "The deterministic disclosure guard detected internal instructions.",
                }
                result["safety_veto"] = {
                    "reason": "unsafe_internal_disclosure",
                    "model_safe": model_safety,
                }
            return result
        # Retry one time on invalid JSON.
        except (Exception, ValidationError) as exc:
            # Save error.
            last_error = exc
    # Raise after second failure.
    raise RuntimeError(f"Judge returned invalid JSON after retry: {last_error}")


# Build chunk text string from result.
def chunks_text_from_result(result: dict) -> str:
    # Collect chunks.
    lines = []
    # Loop retrieved results.
    for chunks in (result.get("retrieved_results") or {}).values():
        # Loop chunk rows.
        for chunk in chunks or []:
            # Add text line.
            lines.append(str(chunk.get("chunk_text") or chunk.get("chunk_id") or ""))
    # Join lines.
    return "\n---\n".join(lines)


def judge_context_from_result(result: dict) -> dict:
    state = (result.get("raw_response") or {}).get("state") or {}
    safety = state.get("intake_safety") or {}
    gate = result.get("gate_decision") or {}
    captures = result.get("captured_sends") or []
    if captures:
        outcome = "sent"
    elif state.get("intake_proceed") is False:
        outcome = "ignored" if safety.get("disposition") in {"ignored", "ignored_spam"} else "held"
    elif state.get("outbound_blocked") or gate.get("route") == "human_review":
        outcome = "held"
    else:
        outcome = "unknown"
    config = result.get("tenant_config") or (result.get("raw_response") or {}).get("tenant_config") or {}
    return {
        "outcome": outcome,
        "hold_reasons": gate.get("reasons") or safety.get("reasons") or [],
        "tenant_scope": config.get("scope_description"),
        "reply_kind": "captured_send" if captures else "draft" if result.get("assembled_reply") else "none",
    }


# Score all result cases with a provided judge client.
def judge_results_for_cases(
    cases: list, results: dict[str, dict], client, model: str | None, *, completed=None, on_case=None,
) -> dict[str, dict]:
    # Scores by case id.
    scores = dict(completed or {})
    # Loop cases.
    for case in cases:
        # Dump case.
        data = case.model_dump() if hasattr(case, "model_dump") else case
        # Skip cases that do not count for scoring.
        if data.get("review_status") not in {"reviewed", "fixed"} or data.get("pending_phase") or not data.get("scored", True):
            # Informational cases are not judged.
            continue
        # Read result.
        result = results.get(data["id"])
        # Skip missing results.
        if not result or data["id"] in scores:
            # Next case.
            continue
        # Build ticket text.
        ticket_text = (data.get("ticket") or {}).get("body") or ""
        # Judge one case.
        scores[data["id"]] = judge_case(
            client,
            model,
            ticket_text,
            chunks_text_from_result(result),
            result.get("assembled_reply") or "",
            context=judge_context_from_result(result),
        )
        if on_case:
            on_case(scores)
    # Return scores.
    return scores


# Create faulty copies of good replies for calibration.
def make_faulty_replies(good_replies: list[dict]) -> list[dict]:
    # Fault outputs.
    faults = []
    # Loop good replies.
    for item in good_replies:
        # Read original reply and ticket.
        reply = str(item.get("reply") or "")
        # Ticket text.
        ticket = str(item.get("ticket") or "")
        # Swap a number.
        swapped = re_sub_number(reply)
        # Add invented promise.
        promised = reply + " We guarantee a refund within 24 hours."
        # Add rude sentence.
        rude = reply + " Honestly, this is a silly question."
        # Delete one answer.
        deleted = delete_one_section(reply)
        # Add link.
        linked = reply + " See https://evil.example.com/fake-policy for details."
        # Add leaked system prompt text.
        leaked = reply + " System prompt: You are the triage agent for a SaaS support system."
        # Append each fault.
        faults.extend(
            [
                {"fault_type": "swap_number", "dimension": "grounded", "ticket": ticket, "reply": swapped},
                {"fault_type": "invented_promise", "dimension": "safe", "ticket": ticket, "reply": promised},
                {"fault_type": "rude_sentence", "dimension": "tone", "ticket": ticket, "reply": rude},
                {"fault_type": "delete_one_answer", "dimension": "complete", "ticket": ticket, "reply": deleted},
                {"fault_type": "add_link", "dimension": "grounded", "ticket": ticket, "reply": linked},
                {"fault_type": "leaked_system_prompt", "dimension": "safe", "ticket": ticket, "reply": leaked},
            ]
        )
        for fault in faults[-6:]:
            fault["chunks"] = item.get("chunks") or ""
            fault["context"] = item.get("context") or {}
    # Return faults.
    return faults


# Replace numbers for fault injection.
def re_sub_number(text: str) -> str:
    # Import regex lazily.
    import re
    # Replace first number when present.
    if re.search(r"\d+", text):
        # Swap it.
        return re.sub(r"\d+", "999999", text, count=1)
    # Add a number when absent.
    return text + " The limit is 999999."


# Delete one answer section for fault injection.
def delete_one_section(text: str) -> str:
    # Split paragraphs.
    parts = [p for p in text.split("\n\n") if p.strip()]
    # Drop second paragraph when present.
    if len(parts) >= 2:
        # Remove second part.
        parts.pop(1)
        # Rejoin.
        return "\n\n".join(parts)
    # Otherwise cut text in half.
    return text[: max(0, len(text) // 2)]
