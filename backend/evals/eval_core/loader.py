import json
from pathlib import Path

from evals.eval_core.schema import Case


class CaseValidationError(ValueError):
    # Error carrying the bad line number.
    pass


# Load and validate every JSONL line with line numbers.
def load_cases(path: str | Path) -> list[Case]:
    # Normalize path.
    file_path = Path(path)
    # Store validated cases.
    cases = []
    # Track ids for duplicate checks.
    seen = set()
    # Read line by line.
    for line_no, line in enumerate(file_path.read_text(encoding="utf-8").splitlines(), start=1):
        # Skip blanks.
        if not line.strip():
            # Next line.
            continue
        # Parse JSON first.
        try:
            # Parse one object.
            data = json.loads(line)
        # Report JSON errors with line number.
        except Exception as exc:
            # Raise a clear error.
            raise CaseValidationError(f"{file_path}:{line_no}: invalid JSON: {exc}") from exc
        # Validate with pydantic.
        try:
            # Build the Case model.
            case = Case.model_validate(data)
        # Report schema errors with line number.
        except Exception as exc:
            # Raise a clear error.
            raise CaseValidationError(f"{file_path}:{line_no}: invalid case: {exc}") from exc
        # Reject duplicate ids.
        if case.id in seen:
            # Raise a clear error.
            raise CaseValidationError(f"{file_path}:{line_no}: duplicate id: {case.id}")
        # Record id.
        seen.add(case.id)
        # Keep the case.
        cases.append(case)
    # Return all cases.
    return cases


# Save cases as JSONL.
def save_cases(path: str | Path, cases: list[Case]) -> None:
    # Normalize path.
    file_path = Path(path)
    # Create parent folders.
    file_path.parent.mkdir(parents=True, exist_ok=True)
    # Write one JSON line per case.
    lines = [json.dumps(case.model_dump(), ensure_ascii=False) for case in cases]
    # Save with a trailing newline.
    file_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
