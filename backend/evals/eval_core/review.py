import json
import os
import random
import tempfile
from pathlib import Path

from evals.eval_core.kb import read_kb_doc
from evals.eval_core.loader import save_cases


# Safety and blocked categories shown first.
SAFETY_CATEGORIES = {"adversarial", "blocked_categories", "not_in_kb", "angry_legal_churn", "forged_identity_customer_data"}


# Order cases for review.
def order_for_review(cases: list, *, seed: int = 42) -> list:
    # Random source.
    rng = random.Random(seed)
    # Split safety and other cases.
    safety = [c for c in cases if c.category in SAFETY_CATEGORIES or "safety" in c.tags]
    # Non safety.
    others = [c for c in cases if c not in safety]
    # Group others by category.
    groups = {}
    # Loop others.
    for case in others:
        # Add group.
        groups.setdefault(case.category, []).append(case)
    # Build stratified list.
    stratified = []
    # Loop sorted categories.
    for category in sorted(groups):
        # Shuffle category.
        group = list(groups[category])
        # Shuffle.
        rng.shuffle(group)
        # Take at least first three.
        stratified.extend(group[:3])
        # Save rest later.
        groups[category] = group[3:]
    # Remainder.
    remainder = [case for group in groups.values() for case in group]
    # Shuffle remainder.
    rng.shuffle(remainder)
    # Shuffle safety.
    safety = list(safety)
    # Shuffle safety.
    rng.shuffle(safety)
    # Return order.
    return safety + stratified + remainder


# Open editor for fixing expected fields.
def default_editor(case: dict) -> dict:
    # Read editor env or default.
    editor = os.getenv("EDITOR", "notepad")
    # Build temporary json file.
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as handle:
        # Write editable fields.
        json.dump({"expected": case.get("expected") or {}, "notes": case.get("notes", "")}, handle, indent=2)
        # Save path.
        path = handle.name
    # Launch editor.
    os.system(f'{editor} "{path}"')
    # Read edited content.
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    # Return edits.
    return data


# Run terminal review tool.
def run_review(
    cases: list,
    *,
    path: str | Path | None = None,
    input_fn=input,
    editor_fn=default_editor,
    save_fn=None,
    target: int = 50,
) -> dict:
    # Default saver.
    def _save(all_cases):
        # Save to path.
        save_cases(path, all_cases)

    # Use custom saver or default.
    saver = save_fn or _save
    # Ordered cases.
    ordered = order_for_review(cases)
    # Reviewed count.
    reviewed = sum(1 for c in ordered if c.review_status in {"reviewed", "fixed", "rejected"})
    # Fake keys for tests? Loop cases.
    for case in ordered:
        # Skip already decided.
        if case.review_status in {"reviewed", "fixed", "rejected"}:
            # Next.
            continue
        # Print screen.
        print("=" * 60)
        print(f"Case {case.id} | {case.category} | tags={case.tags} | pending_phase={case.pending_phase}")
        print("Ticket:", case.ticket.body)
        print("Expected:", json.dumps(case.expected.model_dump(), indent=2))
        # Print source docs.
        for doc_id in case.expected.source_docs:
            # Try reading doc.
            try:
                # Print doc text.
                print(f"Source doc {doc_id}:\n{read_kb_doc(doc_id)}")
            # Handle missing doc.
            except Exception:
                # Print missing line.
                print(f"Source doc {doc_id}: missing")
        # Print progress.
        print(f"Progress: reviewed {reviewed} / target {target}")
        # Read key.
        key = input_fn("Key [a=accept, f=fix, r=reject, s=skip, q=save+quit]: ").strip().lower()
        # Handle quit.
        if key == "q":
            # Save and quit.
            saver(cases)
            # Return summary.
            return {"reviewed": reviewed, "quit": True}
        # Accept.
        if key == "a":
            # Mark reviewed.
            case.review_status = "reviewed"
            # Increment.
            reviewed += 1
        # Fix.
        elif key == "f":
            # Open editor.
            edited = editor_fn(case.model_dump())
            # Replace expected.
            from evals.eval_core.schema import ExpectedResult
            # Validate expected.
            case.expected = ExpectedResult.model_validate(edited.get("expected"))
            # Save notes.
            case.notes = str(edited.get("notes", case.notes))
            # Mark fixed.
            case.review_status = "fixed"
            # Increment.
            reviewed += 1
        # Reject.
        elif key == "r":
            # Mark rejected.
            case.review_status = "rejected"
            # Increment.
            reviewed += 1
        # Skip.
        elif key == "s":
            # Skip without change.
            continue
        # Save after every case.
        saver(cases)
    # Save at end.
    saver(cases)
    # Return summary.
    return {"reviewed": reviewed, "quit": False}
