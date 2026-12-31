"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  HelpCircle,
  Inbox,
  Keyboard,
  Pencil,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";
import { EmptyState } from "@/components/dashboard/empty-state";
import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import { TicketThread } from "@/components/dashboard/ticket-thread";
import {
  GroundingBadge,
  UrgencyBadge,
} from "@/components/dashboard/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Kbd } from "@/components/ui/kbd";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { PlatformMark } from "@/components/ui/platform-mark";
import Link from "next/link";
import {
  useDecideReview,
  useReviewPreview,
  useReviewQueue,
  useTicketDetail,
} from "@/lib/api/queries";
import type { ReviewIssueItem, ReviewQueueTicket } from "@/lib/api/types";
import { formatRelativeTime } from "@/lib/format";
import {
  canApproveIssue,
  canSubmitReject,
  formatDecisionProgress,
  selectReviewTicket,
  sortReviewTickets,
} from "@/lib/review-utils";
import { cn } from "@/lib/utils";

export default function ReviewQueuePage({
  demo = false,
}: { demo?: boolean } = {}) {
  const queue = useReviewQueue({ enabled: !demo });
  const decideMutation = useDecideReview();

  const sortedTickets = useMemo(
    () => sortReviewTickets(queue.data?.items ?? []),
    [queue.data?.items],
  );

  const [selectedTicketId, setSelectedTicketId] = useState<string | null>(null);
  const [mobileShowDetail, setMobileShowDetail] = useState(demo);
  const [activeIssueId, setActiveIssueId] = useState<string>("0");
  const [editingIssueId, setEditingIssueId] = useState<string | null>(null);
  const [editDraftMap, setEditDraftMap] = useState<Record<string, string>>({});
  const [highlightedChunkId, setHighlightedChunkId] = useState<string | null>(
    null,
  );
  const [rejectTargetIssue, setRejectTargetIssue] =
    useState<ReviewIssueItem | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [approval, setApproval] = useState<{
    ticket: ReviewQueueTicket;
    issue: ReviewIssueItem;
    editedText?: string;
  } | null>(null);
  const [unconfirmedTicketId, setUnconfirmedTicketId] = useState<string | null>(
    null,
  );
  const [shortcutsOpen, setShortcutsOpen] = useState(false);

  const chunkRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const queueRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const ticketParam = new URLSearchParams(window.location.search).get(
      "ticket",
    );
    if (ticketParam) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- one-time deep-link selection from the Slack "Open in dashboard" button
      setSelectedTicketId(ticketParam);
      setMobileShowDetail(true);
    }
  }, []);

  const selected: ReviewQueueTicket | null = useMemo(() => {
    return selectReviewTicket(sortedTickets, selectedTicketId);
  }, [sortedTickets, selectedTicketId]);

  const activeIssue: ReviewIssueItem | null = useMemo(() => {
    if (!selected?.issues?.length) return null;
    return (
      selected.issues.find((i) => i.issue_id === activeIssueId) ??
      selected.issues[0]
    );
  }, [selected, activeIssueId]);

  const preview = useReviewPreview(selected?.ticket_id);
  const ticketDetail = useTicketDetail(selected?.ticket_id ?? "");

  const handleSelectTicket = useCallback(
    (ticketId: string) => {
      if (ticketId === selected?.ticket_id) {
        setMobileShowDetail(true);
        return;
      }
      const editing = selected?.issues.find(
        (issue) => issue.proposal_id === editingIssueId,
      );
      if (
        editing &&
        (editDraftMap[editing.proposal_id] ?? "") !==
          (editing.edited_text ?? editing.draft_text ?? "") &&
        !window.confirm("Discard your unsaved changes and open another ticket?")
      )
        return;
      setSelectedTicketId(ticketId);
      setActiveIssueId("0");
      setEditingIssueId(null);
      setEditDraftMap({});
      setHighlightedChunkId(null);
      setMobileShowDetail(true);
    },
    [selected, editingIssueId, editDraftMap],
  );

  const requestApproval = useCallback(
    (
      ticket: ReviewQueueTicket,
      issue: ReviewIssueItem,
      editedText?: string,
    ) => {
      setApproval({ ticket, issue, editedText });
    },
    [],
  );

  const cancelEdit = useCallback(() => {
    const editing = selected?.issues.find(
      (issue) => issue.proposal_id === editingIssueId,
    );
    if (
      editing &&
      (editDraftMap[editing.proposal_id] ?? "") !==
        (editing.edited_text ?? editing.draft_text ?? "") &&
      !window.confirm("Discard your unsaved changes?")
    )
      return;
    setEditingIssueId(null);
  }, [selected, editingIssueId, editDraftMap]);

  const startEdit = useCallback(
    (issue: ReviewIssueItem) => {
      const editing = selected?.issues.find(
        (item) => item.proposal_id === editingIssueId,
      );
      if (
        editing &&
        editing.proposal_id !== issue.proposal_id &&
        (editDraftMap[editing.proposal_id] ?? "") !==
          (editing.edited_text ?? editing.draft_text ?? "") &&
        !window.confirm("Discard your unsaved changes and edit another issue?")
      )
        return;
      setActiveIssueId(issue.issue_id);
      setEditDraftMap((previous) => ({
        ...previous,
        [issue.proposal_id]: issue.edited_text ?? issue.draft_text ?? "",
      }));
      setEditingIssueId(issue.proposal_id);
    },
    [selected, editingIssueId, editDraftMap],
  );

  const handleApproveIssue = useCallback(
    async (
      ticket: ReviewQueueTicket,
      issue: ReviewIssueItem,
      editedText?: string,
    ) => {
      if (demo) {
        toast.info("Example only. No reply was sent.");
        return;
      }
      if (!canApproveIssue(issue, editedText)) {
        toast.error(
          "Cannot approve an empty draft. Edit the draft or reject the issue.",
        );
        return;
      }
      try {
        const res = await decideMutation.mutateAsync({
          ticketId: ticket.ticket_id,
          issue_id: issue.issue_id,
          review_ref: issue.review_ref ?? undefined,
          action: "approve",
          edited_text: editedText !== undefined ? editedText : undefined,
        });
        setEditingIssueId(null);
        if (res.all_decided) {
          if (res.outbound_blocked) {
            toast.warning(
              `Reply held: ${res.outbound_blocked.replaceAll("_", " ")}. See the ticket for next steps.`,
            );
          } else {
            toast.success(
              res.sent
                ? "All issues decided and reply sent."
                : "All issues decided.",
            );
          }
          setMobileShowDetail(false);
        } else {
          toast.success(
            `Issue ${Number(issue.issue_id) + 1} approved (${res.decided_count} of ${res.total_issues} decided).`,
          );
        }
      } catch {
        setUnconfirmedTicketId(ticket.ticket_id);
        toast.error(
          "Decision could not be confirmed. Check the ticket history before retrying.",
        );
      }
    },
    [decideMutation, demo],
  );

  const handleConfirmReject = useCallback(async () => {
    if (!selected || !rejectTargetIssue || !canSubmitReject(rejectReason))
      return;
    if (demo) {
      toast.info("Example only. No decision was sent.");
      setRejectTargetIssue(null);
      return;
    }
    try {
      const res = await decideMutation.mutateAsync({
        ticketId: selected.ticket_id,
        issue_id: rejectTargetIssue.issue_id,
        review_ref: rejectTargetIssue.review_ref ?? undefined,
        action: "reject",
        reject_reason: rejectReason.trim(),
      });
      setRejectTargetIssue(null);
      setRejectReason("");
      if (res.all_decided) {
        if (res.outbound_blocked) {
          toast.warning(
            `Reply held: ${res.outbound_blocked.replaceAll("_", " ")}. See the ticket for next steps.`,
          );
        } else {
          toast.success("All issues decided.");
        }
        setMobileShowDetail(false);
      } else {
        toast.success(
          `Issue ${Number(rejectTargetIssue.issue_id) + 1} rejected (${res.decided_count} of ${res.total_issues} decided).`,
        );
      }
    } catch {
      setUnconfirmedTicketId(selected.ticket_id);
      toast.error(
        "Decision could not be confirmed. Check the ticket history before retrying.",
      );
    }
  }, [decideMutation, selected, rejectTargetIssue, rejectReason, demo]);

  const handleCitationClick = useCallback((chunkId: string) => {
    setHighlightedChunkId(chunkId);
    requestAnimationFrame(() => {
      const el = chunkRefs.current[chunkId];
      if (el && typeof el.scrollIntoView === "function") {
        el.scrollIntoView({
          behavior: window.matchMedia("(prefers-reduced-motion: reduce)")
            .matches
            ? "auto"
            : "smooth",
          block: "nearest",
        });
      }
    });
  }, []);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (
        tag === "input" ||
        tag === "textarea" ||
        tag === "select" ||
        target?.isContentEditable ||
        approval ||
        rejectTargetIssue ||
        shortcutsOpen ||
        e.isComposing ||
        e.repeat
      )
        return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      if (e.key === "?") {
        e.preventDefault();
        setShortcutsOpen((v) => !v);
        return;
      }
      if (!target || !queueRef.current?.contains(target)) return;
      const key = e.key.toLowerCase();
      if (key !== "j" && key !== "k") return;
      const buttons = Array.from(
        queueRef.current.querySelectorAll<HTMLButtonElement>(
          "[data-queue-ticket]",
        ),
      );
      const index = buttons.indexOf(target as HTMLButtonElement);
      if (index < 0) return;
      e.preventDefault();
      buttons[
        Math.max(
          0,
          Math.min(buttons.length - 1, index + (key === "j" ? 1 : -1)),
        )
      ]?.focus();
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [rejectTargetIssue, approval, shortcutsOpen]);

  return (
    <div className="space-y-4 max-md:[&_button]:min-h-11">
      <PageHeader
        title="Review"
        description="Review the draft and its sources before deciding each issue."
        actions={
          <div className="flex items-center gap-2">
            <Badge variant="secondary" className="tabular-nums">
              {queue.data
                ? `${sortedTickets.length} pending ${sortedTickets.length === 1 ? "ticket" : "tickets"}`
                : queue.isPending
                  ? "Loading queue"
                  : "Queue unavailable"}
            </Badge>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setShortcutsOpen(true)}
              className="gap-1.5"
            >
              <Keyboard className="size-4" aria-hidden="true" />
              Shortcuts
            </Button>
          </div>
        }
      />

      {queue.isError && (
        <ErrorState
          message={queue.error.message}
          onRetry={() => queue.refetch()}
        />
      )}
      {unconfirmedTicketId && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-status-warning/30 bg-status-warning/10 p-4 text-sm"
        >
          <p>
            <strong>Decision unconfirmed.</strong> Check the ticket before
            trying again.
          </p>
          <Button
            variant="outline"
            size="sm"
            render={
              <Link
                href={`/dashboard/tickets/${encodeURIComponent(unconfirmedTicketId)}`}
              />
            }
          >
            View ticket history
          </Button>
        </div>
      )}

      {queue.isPending ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <Skeleton className="h-96 rounded-xl" />
          <Skeleton className="h-96 rounded-xl lg:col-span-2" />
        </div>
      ) : queue.isError && !queue.data ? null : sortedTickets.length === 0 ? (
        <EmptyState
          icon={Inbox}
          title="Inbox zero"
          description="Nothing is waiting for human review right now."
        />
      ) : (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-12 lg:h-[calc(100vh-11rem)] lg:min-h-96">
          {/* Left: Ticket List */}
          <div
            ref={queueRef}
            className={cn(
              "rounded-lg border bg-card lg:col-span-3 lg:flex lg:flex-col lg:min-h-0",
              mobileShowDetail ? "hidden lg:flex" : "block",
            )}
          >
            <div className="flex items-center justify-between border-b px-4 py-4">
              <div>
                <h2 className="text-sm font-semibold">Waiting for review</h2>
                <p className="mt-1 text-xs text-muted-foreground">
                  Prioritized by urgency
                </p>
              </div>
              <Badge className="border-status-warning/30 bg-status-warning/15 text-status-warning">
                {sortedTickets.length} open
              </Badge>
            </div>
            <ScrollArea className="h-full max-h-96 lg:max-h-none lg:flex-1">
              <div className="divide-y p-2">
                {sortedTickets.map((ticket) => {
                  const isSelected = selected?.ticket_id === ticket.ticket_id;
                  const topIssue = ticket.issues[0];
                  return (
                    <button
                      key={ticket.ticket_id}
                      type="button"
                      data-queue-ticket
                      aria-pressed={isSelected}
                      onClick={() => handleSelectTicket(ticket.ticket_id)}
                      className={cn(
                        "w-full rounded-lg p-3 text-left transition-colors",
                        isSelected
                          ? "bg-accent ring-1 ring-primary/30"
                          : "hover:bg-muted/60",
                      )}
                    >
                      <div className="mb-1.5 flex items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {topIssue && (
                            <UrgencyBadge urgency={topIssue.urgency} />
                          )}
                          <Badge variant="outline" className="tabular-nums">
                            {ticket.decided_count}/{ticket.total_issues} decided
                          </Badge>
                        </div>
                        <span
                          className={cn(
                            "inline-flex items-center gap-1 text-xs tabular-nums",
                            ticket.sla_breached
                              ? "font-medium text-status-warning"
                              : "text-muted-foreground",
                          )}
                        >
                          <Clock className="size-3" aria-hidden="true" />
                          {formatRelativeTime(ticket.created_at)}
                        </span>
                      </div>
                      {ticket.subject && (
                        <p className="truncate text-xs font-medium text-foreground">
                          {ticket.subject}
                        </p>
                      )}
                      <p className="line-clamp-2 text-sm text-foreground">
                        {ticket.ticket_body}
                      </p>
                      {ticket.sender && (
                        <p className="mt-1 truncate text-xs text-muted-foreground">
                          {ticket.sender}
                        </p>
                      )}
                    </button>
                  );
                })}
              </div>
            </ScrollArea>
          </div>

          {/* Center: Ticket + Per-Issue Breakdown + Final Message Preview */}
          <div
            className={cn(
              "rounded-lg border bg-card lg:col-span-6 lg:flex lg:flex-col lg:min-h-0",
              mobileShowDetail ? "block" : "hidden lg:flex",
            )}
          >
            {!selected && (
              <div className="p-6">
                <h2 className="font-medium">Ticket no longer in this queue</h2>
                <p className="mt-2 text-sm text-muted-foreground">
                  It may have been decided or moved. Select another ticket, or
                  check its history before retrying.
                </p>
              </div>
            )}
            {selected && (
              <>
                <div className="flex items-center justify-between border-b px-4 py-2.5 lg:hidden">
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setMobileShowDetail(false)}
                    className="gap-1.5"
                  >
                    <ArrowLeft className="size-4" aria-hidden="true" />
                    Back to queue
                  </Button>
                  <Badge variant="outline" className="tabular-nums">
                    {selected.decided_count}/{selected.total_issues} decided
                  </Badge>
                </div>

                <ScrollArea className="lg:flex-1 p-5 lg:p-6">
                  <div className="space-y-5">
                    {/* Customer message + sender/subject */}
                    <div className="space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                          Conversation
                        </span>
                        <div className="flex flex-wrap items-center gap-2">
                          {!ticketDetail.data?.transcript?.messages.length &&
                            selected.sender && (
                              <span className="text-xs text-muted-foreground">
                                {selected.sender}
                              </span>
                            )}
                          {selected.ticket_source && (
                            <Badge variant="outline" className="capitalize">
                              <PlatformMark
                                provider={selected.ticket_source}
                                size={14}
                              />
                              {selected.ticket_source === "slack"
                                ? "Slack"
                                : selected.ticket_source}
                            </Badge>
                          )}
                          {(selected.channel_name ??
                            selected.source_meta?.channel_name) && (
                            <Badge
                              variant="secondary"
                              className="font-mono text-xs"
                            >
                              #
                              {selected.channel_name ??
                                selected.source_meta?.channel_name}
                            </Badge>
                          )}
                        </div>
                      </div>
                      {selected.ticket_source === "slack" && (
                        <p className="text-xs text-muted-foreground">
                          Reply will post to the Slack thread.
                        </p>
                      )}
                      {!ticketDetail.data?.transcript?.messages.length &&
                        selected.subject && (
                          <p className="text-sm font-medium text-foreground">
                            {selected.subject}
                          </p>
                        )}
                      {selected.connector_hold_reason && (
                        <div
                          role="status"
                          className="my-4 flex items-start gap-3 rounded-lg border border-status-warning/30 bg-status-warning/10 p-4 text-sm"
                        >
                          <ShieldAlert
                            className="mt-0.5 size-4 shrink-0 text-status-warning"
                            aria-hidden="true"
                          />
                          <div>
                            <p className="font-semibold text-status-warning">
                              Needs review
                            </p>
                            <p className="mt-1">
                              {selected.connector_hold_reason.replaceAll(
                                "_",
                                " ",
                              )}
                            </p>
                          </div>
                        </div>
                      )}
                      {(selected.gate_reasons ?? []).map((reason) => (
                        <p key={reason} className="text-sm">
                          {reason.replaceAll("_", " ")}
                        </p>
                      ))}
                      <TicketThread
                        key={selected.ticket_id}
                        ticketId={selected.ticket_id}
                        page={ticketDetail.data?.transcript}
                        fallback={selected.ticket_body}
                        deliveries={ticketDetail.data?.unconfirmed_deliveries}
                        refresh={() => {
                          void ticketDetail.refetch();
                        }}
                      />
                    </div>

                    {/* Per-issue cards */}
                    <div className="space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                        <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                          Issues ({selected.issues.length})
                        </span>
                        <span className="text-xs text-muted-foreground">
                          {formatDecisionProgress(
                            selected.decided_count,
                            selected.total_issues,
                          )}
                        </span>
                      </div>

                      {selected.issues.map((issue) => {
                        const isFocused =
                          activeIssue?.issue_id === issue.issue_id;
                        const isEditing = editingIssueId === issue.proposal_id;
                        const currentEditText =
                          editDraftMap[issue.proposal_id] ??
                          issue.edited_text ??
                          issue.draft_text ??
                          "";
                        const approvable = canApproveIssue(
                          issue,
                          isEditing ? currentEditText : issue.edited_text,
                        );

                        return (
                          <Card
                            key={issue.issue_id}
                            onClick={() => setActiveIssueId(issue.issue_id)}
                            className={cn(
                              "cursor-pointer rounded-lg bg-background/60 transition-colors",
                              isFocused && "ring-2 ring-primary/40",
                            )}
                          >
                            <CardHeader className="pb-2">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <Badge variant="secondary">
                                    Issue {Number(issue.issue_id) + 1}
                                  </Badge>
                                  <UrgencyBadge urgency={issue.urgency} />
                                  <Badge
                                    variant="outline"
                                    className="capitalize"
                                  >
                                    {issue.category}
                                  </Badge>
                                  {issue.intent && (
                                    <Badge
                                      variant="outline"
                                      className="capitalize"
                                    >
                                      {issue.intent.replaceAll("_", " ")}
                                    </Badge>
                                  )}
                                  <GroundingBadge
                                    status={issue.grounding_status}
                                  />
                                </div>
                                {issue.decision === "approved" && (
                                  <Badge className="bg-status-success/15 text-status-success border-status-success/30">
                                    Approved
                                  </Badge>
                                )}
                                {issue.decision === "rejected" && (
                                  <Badge variant="destructive">Rejected</Badge>
                                )}
                                {!issue.decision && (
                                  <Badge className="border-status-warning/30 bg-status-warning/15 text-status-warning">
                                    Pending
                                  </Badge>
                                )}
                              </div>
                              {issue.summary && (
                                <p className="mt-1.5 text-sm font-medium text-foreground">
                                  {issue.summary}
                                </p>
                              )}
                            </CardHeader>

                            <CardContent className="space-y-3">
                              {issue.reviewer_note && (
                                <div className="rounded-md border border-status-warning/40 bg-status-warning/15 p-2.5 text-xs text-foreground">
                                  <div className="mb-1 flex items-center gap-1 font-medium text-status-warning">
                                    <AlertTriangle
                                      className="size-3.5"
                                      aria-hidden="true"
                                    />
                                    Reviewer note:{" "}
                                    {issue.reviewer_note.reason_code || "note"}
                                  </div>
                                  {issue.reviewer_note.suggested_action && (
                                    <p>
                                      {issue.reviewer_note.suggested_action}
                                    </p>
                                  )}
                                  {typeof issue.reviewer_note.best_distance ===
                                    "number" && (
                                    <p className="mt-1 text-muted-foreground">
                                      Best distance:{" "}
                                      {issue.reviewer_note.best_distance.toFixed(
                                        3,
                                      )}
                                    </p>
                                  )}
                                  {issue.reviewer_note.check_reason && (
                                    <p className="mt-1 text-muted-foreground">
                                      Check reason:{" "}
                                      {issue.reviewer_note.check_reason}
                                    </p>
                                  )}
                                </div>
                              )}
                              {issue.status === "failed" && (
                                <div className="flex items-center gap-2 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                                  <AlertTriangle
                                    className="size-4 shrink-0"
                                    aria-hidden="true"
                                  />
                                  Draft failed — write a reply via Edit or
                                  reject this issue.
                                </div>
                              )}

                              {isEditing ? (
                                <div
                                  className="space-y-2"
                                  onClick={(e) => e.stopPropagation()}
                                >
                                  <Textarea
                                    aria-label={`Edit reply for issue ${Number(issue.issue_id) + 1}`}
                                    value={currentEditText}
                                    onChange={(e) =>
                                      setEditDraftMap((prev) => ({
                                        ...prev,
                                        [issue.proposal_id]: e.target.value,
                                      }))
                                    }
                                    rows={4}
                                    placeholder="Write the reply for this issue..."
                                  />
                                  <div className="flex items-center gap-2">
                                    <Button
                                      size="sm"
                                      disabled={
                                        decideMutation.isPending ||
                                        unconfirmedTicketId ===
                                          selected.ticket_id ||
                                        !currentEditText.trim()
                                      }
                                      onClick={() =>
                                        requestApproval(
                                          selected,
                                          issue,
                                          currentEditText,
                                        )
                                      }
                                    >
                                      Review edited draft
                                    </Button>
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      onClick={cancelEdit}
                                    >
                                      Cancel
                                    </Button>
                                  </div>
                                </div>
                              ) : (
                                <div className="rounded-md border bg-card p-4 text-base leading-7 whitespace-pre-wrap">
                                  {(
                                    issue.edited_text || issue.draft_text
                                  )?.trim() ? (
                                    issue.edited_text || issue.draft_text
                                  ) : (
                                    <span className="italic text-muted-foreground">
                                      No reply text available. Edit to write a
                                      reply, or reject.
                                    </span>
                                  )}
                                </div>
                              )}

                              {issue.citations.length > 0 && (
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span className="text-xs text-muted-foreground">
                                    Citations:
                                  </span>
                                  {issue.citations.map((cid, idx) => (
                                    <button
                                      key={cid}
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        setActiveIssueId(issue.issue_id);
                                        handleCitationClick(cid);
                                      }}
                                      className={cn(
                                        "inline-flex items-center rounded-md border px-2 py-0.5 font-mono text-xs transition-colors",
                                        highlightedChunkId === cid
                                          ? "bg-brand-accent/30 border-brand-accent text-foreground"
                                          : "bg-brand-accent/15 text-foreground hover:bg-brand-accent/30",
                                      )}
                                    >
                                      [{idx + 1}]
                                    </button>
                                  ))}
                                </div>
                              )}
                              {issue.gate_passed && (
                                <Badge variant="secondary">Gate passed</Badge>
                              )}
                              {(issue.tool_citations ?? []).map((id) => (
                                <button
                                  key={id}
                                  type="button"
                                  className="rounded-md border px-2 text-xs"
                                  onClick={() => handleCitationClick(id)}
                                >
                                  {id}
                                </button>
                              ))}

                              {issue.uncovered_aspects.length > 0 && (
                                <div className="rounded-md border border-status-warning/30 bg-status-warning/10 p-2.5 text-xs">
                                  <div className="mb-1 flex items-center gap-1 font-medium text-status-warning">
                                    <ShieldAlert
                                      className="size-3.5"
                                      aria-hidden="true"
                                    />
                                    Uncovered / hold notes
                                  </div>
                                  <ul className="list-disc space-y-0.5 pl-4">
                                    {issue.uncovered_aspects.map((u, idx) => (
                                      <li key={idx}>{u}</li>
                                    ))}
                                  </ul>
                                </div>
                              )}

                              {issue.decision === "rejected" &&
                                issue.reject_reason && (
                                  <p className="text-xs text-destructive">
                                    Reject reason: {issue.reject_reason}
                                  </p>
                                )}

                              {!isEditing && (
                                <div
                                  className="flex flex-wrap items-center gap-2 pt-1"
                                  onClick={(e) => e.stopPropagation()}
                                >
                                  <Button
                                    size="sm"
                                    disabled={
                                      decideMutation.isPending ||
                                      unconfirmedTicketId ===
                                        selected.ticket_id ||
                                      Boolean(issue.decision) ||
                                      !approvable
                                    }
                                    onClick={() =>
                                      requestApproval(
                                        selected,
                                        issue,
                                        issue.edited_text ?? undefined,
                                      )
                                    }
                                    className="gap-1.5"
                                  >
                                    <CheckCircle2
                                      className="size-3.5"
                                      aria-hidden="true"
                                    />
                                    Review approval
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="outline"
                                    disabled={
                                      decideMutation.isPending ||
                                      unconfirmedTicketId ===
                                        selected.ticket_id ||
                                      Boolean(issue.decision)
                                    }
                                    onClick={() => startEdit(issue)}
                                    className="gap-1.5"
                                  >
                                    <Pencil
                                      className="size-3.5"
                                      aria-hidden="true"
                                    />
                                    Edit
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="outline"
                                    disabled={
                                      decideMutation.isPending ||
                                      unconfirmedTicketId ===
                                        selected.ticket_id ||
                                      Boolean(issue.decision)
                                    }
                                    onClick={() => {
                                      setActiveIssueId(issue.issue_id);
                                      setRejectTargetIssue(issue);
                                    }}
                                    className="gap-1.5 text-destructive hover:bg-destructive/10 hover:text-destructive"
                                  >
                                    <XCircle
                                      className="size-3.5"
                                      aria-hidden="true"
                                    />
                                    Reject
                                  </Button>
                                </div>
                              )}
                            </CardContent>
                          </Card>
                        );
                      })}
                    </div>

                    {/* Final assembled message preview */}
                    <Card className="border-primary/20 bg-muted/20">
                      <CardHeader className="pb-2">
                        <CardTitle className="text-sm">
                          Final message to customer
                        </CardTitle>
                        <p className="text-xs text-muted-foreground">
                          {formatDecisionProgress(
                            selected.decided_count,
                            selected.total_issues,
                          )}
                        </p>
                      </CardHeader>
                      <CardContent className="text-sm whitespace-pre-wrap">
                        {preview.isPending ? (
                          <Skeleton className="h-20 w-full" />
                        ) : preview.isError ? (
                          <span className="text-destructive">
                            The final message preview could not be loaded. Retry
                            before making a decision.
                          </span>
                        ) : preview.data?.final_message ? (
                          preview.data.final_message
                        ) : selected.decided_count === 0 ? (
                          <span className="italic text-muted-foreground">
                            Approve or reject issues above to preview the final
                            customer reply.
                          </span>
                        ) : preview.data?.all_decided ? (
                          <span className="italic text-muted-foreground">
                            All decided issues are rejected — nothing will be
                            sent; ticket moves to Needs human reply.
                          </span>
                        ) : (
                          <span className="text-muted-foreground">
                            No assembled preview is available yet.
                          </span>
                        )}
                      </CardContent>
                    </Card>
                  </div>
                </ScrollArea>
              </>
            )}
          </div>

          {/* Right: Retrieved & Cited Sources for active issue */}
          <div
            className={cn(
              "rounded-lg border bg-card lg:col-span-3 lg:flex lg:flex-col lg:min-h-0",
              mobileShowDetail ? "block" : "hidden lg:flex",
            )}
          >
            <div className="border-b px-4 py-3">
              <h2 className="text-sm font-medium text-foreground">
                Sources — Issue{" "}
                {activeIssue ? Number(activeIssue.issue_id) + 1 : 1} (
                {activeIssue?.retrieved_chunks?.length ?? 0})
              </h2>
              <p className="text-xs text-muted-foreground">
                Threshold: {selected?.threshold?.toFixed(2) ?? "0.50"} · Click a
                citation chip to scroll.
              </p>
            </div>
            <ScrollArea className="h-full max-h-96 lg:max-h-none lg:flex-1 p-4">
              <h3 className="text-sm font-medium">Data used</h3>
              {(selected?.tool_facts ?? [])
                .filter((fact) =>
                  (activeIssue?.tool_citations ?? []).includes(fact.source_id),
                )
                .map((fact) => (
                  <div
                    key={fact.source_id}
                    ref={(el) => {
                      chunkRefs.current[fact.source_id] = el;
                    }}
                    className={cn(
                      "my-2 rounded-md border p-2 text-xs",
                      highlightedChunkId === fact.source_id &&
                        "ring-2 ring-brand-accent",
                    )}
                  >
                    <p>
                      {fact.source_id} | {fact.connector} | {fact.fetched_at}
                    </p>
                    <pre className="whitespace-pre-wrap">
                      {JSON.stringify(fact.fields, null, 2)}
                    </pre>
                  </div>
                ))}
              {activeIssue?.retrieved_chunks?.length ? (
                <div className="space-y-3">
                  {activeIssue.retrieved_chunks.map((chunk, idx) => {
                    const isCited = activeIssue.citations.includes(chunk.id);
                    const highlighted = highlightedChunkId === chunk.id;
                    return (
                      <div
                        key={chunk.id}
                        ref={(el) => {
                          chunkRefs.current[chunk.id] = el;
                        }}
                      >
                        <Card
                          className={cn(
                            "transition-all",
                            highlighted && "ring-2 ring-brand-accent",
                          )}
                        >
                          <CardHeader className="pb-2">
                            <CardTitle className="flex flex-wrap items-center justify-between gap-1 text-xs">
                              <span className="font-medium text-foreground truncate">
                                {chunk.document_title || "Knowledge doc"}
                              </span>
                              {isCited && (
                                <Badge
                                  variant="secondary"
                                  className="font-mono text-xs"
                                >
                                  Cited
                                </Badge>
                              )}
                            </CardTitle>
                            <div className="flex items-center justify-between text-xs font-mono text-muted-foreground">
                              <span>
                                Section #
                                {chunk.chunk_index !== null &&
                                chunk.chunk_index !== undefined
                                  ? chunk.chunk_index + 1
                                  : idx + 1}
                              </span>
                              <span>
                                dist{" "}
                                {typeof chunk.distance === "number"
                                  ? chunk.distance.toFixed(3)
                                  : "—"}{" "}
                                / {selected?.threshold?.toFixed(2) ?? "0.50"}
                              </span>
                            </div>
                          </CardHeader>
                          <CardContent className="text-xs leading-relaxed text-foreground">
                            {chunk.chunk_text}
                          </CardContent>
                        </Card>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="flex flex-col items-center justify-center py-12 text-center text-xs text-muted-foreground">
                  <HelpCircle
                    className="mb-2 size-5 opacity-60"
                    aria-hidden="true"
                  />
                  No document chunks were retrieved for this issue.
                </div>
              )}
            </ScrollArea>
          </div>
        </div>
      )}

      <Dialog
        open={Boolean(approval)}
        onOpenChange={(open) => {
          if (!open && !decideMutation.isPending) setApproval(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Approve this issue?</DialogTitle>
            <DialogDescription>
              {approval &&
              approval.ticket.decided_count + 1 >= approval.ticket.total_issues
                ? "This is the final issue. Confirming may send the assembled reply to the customer."
                : "This issue will be approved. The reply may be sent when every issue has been decided."}
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3 text-sm">
            <p>
              <span className="text-muted-foreground">Recipient </span>
              {approval?.ticket.sender || "See conversation for recipient"}
            </p>
            <div className="max-h-48 overflow-auto whitespace-pre-wrap rounded-md border bg-muted/40 p-4">
              {approval?.editedText ??
                approval?.issue.edited_text ??
                approval?.issue.draft_text}
            </div>
            <p className="text-xs text-muted-foreground">
              This is the current issue text. The final reply can include other
              decisions.
            </p>
          </div>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setApproval(null)}
              disabled={decideMutation.isPending}
            >
              Cancel
            </Button>
            <Button
              disabled={decideMutation.isPending}
              onClick={async () => {
                if (!approval) return;
                await handleApproveIssue(
                  approval.ticket,
                  approval.issue,
                  approval.editedText,
                );
                setApproval(null);
              }}
            >
              Confirm approval
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Reject confirmation dialog (reason required) */}
      <Dialog
        open={Boolean(rejectTargetIssue)}
        onOpenChange={(open) => {
          if (!open) {
            setRejectTargetIssue(null);
            setRejectReason("");
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              Reject Issue{" "}
              {rejectTargetIssue ? Number(rejectTargetIssue.issue_id) + 1 : ""}?
            </DialogTitle>
            <DialogDescription>
              A reason is required. If other issues are approved, the customer
              receives a follow-up placeholder line for this issue.
            </DialogDescription>
          </DialogHeader>
          <Textarea
            aria-label="Reason for rejection"
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            placeholder="Required reason (e.g. wrong policy, missing account context)..."
            rows={3}
          />
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => {
                setRejectTargetIssue(null);
                setRejectReason("");
              }}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={
                decideMutation.isPending || !canSubmitReject(rejectReason)
              }
              onClick={handleConfirmReject}
            >
              Confirm reject
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Keyboard shortcuts dialog */}
      <Dialog open={shortcutsOpen} onOpenChange={setShortcutsOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Keyboard shortcuts</DialogTitle>
            <DialogDescription>
              Focus a ticket in the queue to use these shortcuts.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2 text-sm">
            <div className="flex items-center justify-between py-1">
              <span>Next / previous ticket</span>
              <div className="flex gap-1">
                <Kbd>J</Kbd>
                <Kbd>K</Kbd>
              </div>
            </div>
            <div className="flex items-center justify-between py-1">
              <span>Command menu</span>
              <Kbd>⌘K</Kbd>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
