from graph.gate import GateConfig, run_gate


# Build one issue with an intent.
def _issue(intent="real_issue", category="usage", **extra):
    # Base issue fields.
    issue = {"category": category, "urgency": "low", "summary": "summary", "intent": intent}
    # Add a smalltalk kind for social issues.
    if intent == "smalltalk":
        # Default smalltalk kind.
        issue["smalltalk_kind"] = extra.pop("smalltalk_kind", "greeting")
    # Thanks kind is fixed.
    if intent == "thanks":
        # Thanks kind.
        issue["smalltalk_kind"] = "thanks"
    # Add test fields.
    issue.update(extra)
    # Return the issue.
    return issue


# Build one chunk.
def _chunk(chunk_id="c1", distance=0.1):
    # Chunk row with an id and distance.
    return {"chunk_id": chunk_id, "chunk_text": "doc text", "distance": distance}


# Build one draft result.
def _draft(issue_id="0", intent="real_issue", category="usage", text="Answer.", grounding="grounded", status="ok", cites=("c1",), **extra):
    # Base draft fields.
    draft = {
        "issue_id": issue_id,
        "category": category,
        "intent": intent,
        "status": status,
        "grounding_status": grounding,
        "draft_text": text,
        "citations": list(cites),
        "uncovered_aspects": [],
    }
    # Add test fields.
    draft.update(extra)
    # Return the draft.
    return draft


# Insufficient evidence on a real issue gets the no evidence hold code.
def test_real_issue_insufficient_evidence_hold_code():
    # Real issue with an empty evidence draft.
    issues = [_issue("real_issue")]
    # Retrieved chunks exist.
    chunks = {"0": [_chunk()]}
    # Holding reply draft is not empty.
    drafts = [_draft(grounding="insufficient_evidence", text="A team member can review this.", cites=())]
    # Run the gate.
    decision = run_gate(issues, chunks, drafts)
    # Must hold for review.
    assert decision["route"] == "human_review"
    # Reason must include the new code.
    assert any("no_evidence_holding_reply" in r for r in decision["reasons"])


# Unclear issues always hold.
def test_unclear_issue_holds_with_code():
    # One unclear issue.
    issues = [_issue("unclear", category="other")]
    # Draft is a clarifying question.
    drafts = [_draft(intent="unclear", category="other", text="Could you share more detail?", cites=())]
    # Run the gate.
    decision = run_gate(issues, {}, drafts)
    # Must hold.
    assert decision["route"] == "human_review"
    # Reason must use the clear code.
    assert any("unclear_review" in r for r in decision["reasons"])


# Out of scope issues always hold.
def test_out_of_scope_issue_holds_with_code():
    # One out of scope issue.
    issues = [_issue("out_of_scope", category="other")]
    # Draft is the out of scope template.
    drafts = [_draft(intent="out_of_scope", category="other", text="I can only help with product questions.", cites=())]
    # Run the gate.
    decision = run_gate(issues, {}, drafts)
    # Must hold.
    assert decision["route"] == "human_review"
    # Reason must use the out of scope code.
    assert any("out_of_scope_review" in r for r in decision["reasons"])


# All social ticket holds while auto send is disabled.
def test_social_ticket_holds_when_auto_send_disabled():
    # One greeting issue and one thanks issue.
    issues = [_issue("smalltalk"), _issue("thanks")]
    # Clean short replies.
    drafts = [
        _draft("0", intent="smalltalk", category="other", text="Thanks for reaching out!", cites=()),
        _draft("1", intent="thanks", category="other", text="You are welcome!", cites=()),
    ]
    # Run the gate with auto send off.
    decision = run_gate(issues, {}, drafts, GateConfig(smalltalk_auto_send=False))
    # Must hold for review.
    assert decision["route"] == "human_review"
    # Reason must be the social review code.
    assert any("social_review_mode" in r for r in decision["reasons"])


# All clean social ticket can auto send when enabled.
def test_social_ticket_auto_sends_when_enabled_and_clean():
    # One greeting issue.
    issues = [_issue("smalltalk")]
    # Clean short reply.
    drafts = [_draft("0", intent="smalltalk", category="other", text="Thanks for reaching out!", cites=())]
    # Run the gate with auto send on.
    decision = run_gate(issues, {}, drafts, GateConfig(smalltalk_auto_send=True))
    # Must auto send.
    assert decision["route"] == "auto_send"
    # No hold reasons should remain.
    assert decision["reasons"] == []


# A social reply with a number is blocked even when auto send is on.
def test_social_reply_with_number_is_blocked_by_gate():
    # One greeting issue.
    issues = [_issue("smalltalk")]
    # Reply contains a number.
    drafts = [_draft("0", intent="smalltalk", category="other", text="Thanks! Call 5551234 now.", cites=())]
    # Run the gate with auto send on.
    decision = run_gate(issues, {}, drafts, GateConfig(smalltalk_auto_send=True))
    # Must hold.
    assert decision["route"] == "human_review"
    # Reason must be the social review code.
    assert any("social_review_mode" in r for r in decision["reasons"])


# A social reply with a link is blocked even when auto send is on.
def test_social_reply_with_link_is_blocked_by_gate():
    # One thanks issue.
    issues = [_issue("thanks")]
    # Reply contains a link.
    drafts = [_draft("0", intent="thanks", category="other", text="See https://example.com", cites=())]
    # Run the gate with auto send on.
    decision = run_gate(issues, {}, drafts, GateConfig(smalltalk_auto_send=True))
    # Must hold.
    assert decision["route"] == "human_review"
    # Reason must be the social review code.
    assert any("social_review_mode" in r for r in decision["reasons"])


# In a mixed ticket, a social issue never changes the real issue decision.
def test_mixed_ticket_social_issue_does_not_change_decision():
    # One good real issue and one messy social issue.
    issues = [_issue("real_issue"), _issue("smalltalk")]
    # Chunk for the real issue.
    chunks = {"0": [_chunk()], "1": []}
    # Good real draft and a bad social draft.
    drafts = [
        _draft("0", intent="real_issue", text="Answer.", cites=("c1",)),
        _draft("1", intent="smalltalk", category="other", text="Bad reply 123 https://x.com", cites=()),
    ]
    # Run with social auto send off.
    decision = run_gate(issues, chunks, drafts, GateConfig(smalltalk_auto_send=False))
    # Real issue decides the ticket and it passes.
    assert decision["route"] == "auto_send"
    # No hold reasons.
    assert decision["reasons"] == []


# In a mixed ticket, existing real issue holds still apply.
def test_mixed_ticket_real_billing_still_holds():
    # Billing real issue plus social issue.
    issues = [_issue("real_issue", category="billing"), _issue("smalltalk")]
    # Chunk for billing issue.
    chunks = {"0": [_chunk()], "1": []}
    # Grounded drafts.
    drafts = [
        _draft("0", category="billing", text="Refund info.", cites=("c1",)),
        _draft("1", intent="smalltalk", category="other", text="Thanks for reaching out!", cites=()),
    ]
    # Run the gate.
    decision = run_gate(issues, chunks, drafts)
    # Billing always holds.
    assert decision["route"] == "human_review"
    # Reason mentions billing review.
    assert any("always reviewed" in r for r in decision["reasons"])
