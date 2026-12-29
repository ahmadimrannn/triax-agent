import type { ReviewIssueItem, ReviewQueueTicket } from "./api/types";

export function canApproveIssue(issue: Pick<ReviewIssueItem, "draft_text">, editedText?: string | null): boolean {
  const effective = (editedText !== undefined && editedText !== null ? editedText : issue.draft_text) ?? "";
  return effective.trim().length > 0;
}

export function canSubmitReject(reason: string): boolean {
  return reason.trim().length > 0;
}

export function selectReviewTicket(items: ReviewQueueTicket[], selectedId: string | null): ReviewQueueTicket | null {
  if (!items.length) return null;
  return selectedId ? items.find((item) => item.ticket_id === selectedId) ?? null : items[0];
}

export function formatDecisionProgress(decidedCount: number, totalIssues: number): string {
  return `${decidedCount} of ${totalIssues} decided — nothing is sent until all issues are decided`;
}

const URGENCY_ORDER: Record<string, number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
};

export function sortReviewTickets(items: ReviewQueueTicket[]): ReviewQueueTicket[] {
  return [...items].sort((a, b) => {
    if (a.sla_breached !== b.sla_breached) return a.sla_breached ? -1 : 1;
    const ua = Math.min(...a.issues.map((i) => URGENCY_ORDER[i.urgency?.toLowerCase()] ?? 9), 9);
    const ub = Math.min(...b.issues.map((i) => URGENCY_ORDER[i.urgency?.toLowerCase()] ?? 9), 9);
    if (ua !== ub) return ua - ub;
    return new Date(a.created_at).getTime() - new Date(b.created_at).getTime();
  });
}
