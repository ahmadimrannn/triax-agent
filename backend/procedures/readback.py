"""Generate a deterministic description of a validated procedure."""

import json

from procedures.models import Act, Ask, Decide, Handoff, Procedure, Read, Reply


def describe_procedure(definition: dict) -> list[str]:
    procedure = Procedure.model_validate(definition)
    lines = [f"Start at {procedure.start_step_id} for {procedure.trigger_intent}."]
    for step in procedure.steps:
        prefix = f"{step.id}: "
        if isinstance(step, Ask):
            line = (f"Ask {step.question_text!r}, save a {step.expected_format} answer as "
                    f"{step.save_to_var}, then go to {step.next}. After {step.max_attempts} "
                    f"failed attempts go to {step.on_fail}.")
        elif isinstance(step, Read):
            line = (f"Read {step.connector}.{step.operation}; retain "
                    f"{', '.join(step.allowed_fields)} as {step.save_to_var}. "
                    f"Continue to {step.next}; not found goes to {step.on_not_found}, "
                    f"errors to {step.on_error}, missing fields to {step.on_missing}.")
        elif isinstance(step, Decide):
            branches = "; ".join(f"{json.dumps(branch.condition, sort_keys=True)} goes to {branch.next}"
                                 for branch in step.branches)
            line = f"Decide: {branches}; otherwise go to {step.default_next}."
        elif isinstance(step, Act):
            line = (f"Propose {step.action_type} and wait. Verified success goes to "
                    f"{step.on_approved}, rejection to {step.on_rejected}, uncertain outcome "
                    f"to {step.on_needs_check}, and blocked to {step.on_blocked}.")
        elif isinstance(step, Reply):
            line = f"Prepare a {step.mode} reply" + (f": {step.text!r}." if step.mode == "template" else ".")
        elif isinstance(step, Handoff):
            line = f"Hand off to a person with reason {step.reason_code}."
        else:
            raise ValueError("Unknown procedure step")
        lines.append(prefix + line)
    return lines
