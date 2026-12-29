import assert from "node:assert/strict";
import test from "node:test";
import {
  canApproveIssue,
  canSubmitReject,
  formatDecisionProgress,
  selectReviewTicket,
  sortReviewTickets,
} from "./review-utils.ts";
import type { ReviewQueueTicket } from "./api/types.ts";

test("canApproveIssue blocks empty drafts and allows non-empty or edited drafts", () => {
  assert.equal(canApproveIssue({ draft_text: "" }), false);
  assert.equal(canApproveIssue({ draft_text: "   " }), false);
  assert.equal(canApproveIssue({ draft_text: null }), false);
  assert.equal(canApproveIssue({ draft_text: "Valid reply" }), true);
  assert.equal(canApproveIssue({ draft_text: "" }, "Human edited reply"), true);
  assert.equal(canApproveIssue({ draft_text: "Valid reply" }, "   "), false);
});

test("canSubmitReject requires a non-empty reason", () => {
  assert.equal(canSubmitReject(""), false);
  assert.equal(canSubmitReject("   \n "), false);
  assert.equal(canSubmitReject("Wrong policy"), true);
});

test("formatDecisionProgress renders expected count string", () => {
  assert.equal(
    formatDecisionProgress(2, 3),
    "2 of 3 decided — nothing is sent until all issues are decided"
  );
});

test("a removed selected ticket never silently switches to a different ticket", () => {
  const first = { ticket_id: "first" } as ReviewQueueTicket;
  const second = { ticket_id: "second" } as ReviewQueueTicket;
  assert.equal(selectReviewTicket([first, second], null), first);
  assert.equal(selectReviewTicket([first, second], "second"), second);
  assert.equal(selectReviewTicket([first], "second"), null);
  assert.equal(selectReviewTicket([], null), null);
});

test("sortReviewTickets puts SLA-breached tickets first, then urgency, then oldest", () => {
  const makeTicket = (id: string, sla: boolean, urgency: string, iso: string): ReviewQueueTicket => ({
    ticket_id: id,
    ticket_body: id,
    ticket_source: "api",
    created_at: iso,
    threshold: 0.5,
    sla_breached: sla,
    decided_count: 0,
    total_issues: 1,
    issues: [
      {
        issue_id: "0",
        proposal_id: id,
        category: "usage",
        urgency,
        summary: id,
        draft_text: "Draft",
        grounding_status: "grounded",
        status: "drafted",
        citations: [],
        uncovered_aspects: [],
        retrieved_chunks: [],
      },
    ],
  });

  const sorted = sortReviewTickets([
    makeTicket("low-new", false, "low", "2026-12-01T10:00:00Z"),
    makeTicket("crit-fresh", false, "critical", "2026-12-01T11:00:00Z"),
    makeTicket("med-sla", true, "medium", "2026-12-01T08:00:00Z"),
  ]);
  assert.deepEqual(
    sorted.map((t) => t.ticket_id),
    ["med-sla", "crit-fresh", "low-new"]
  );
});
