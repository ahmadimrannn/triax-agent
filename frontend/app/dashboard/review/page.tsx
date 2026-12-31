"use client";

import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useSearchParams } from "next/navigation";
import {
  ChevronDown,
  ChevronRight,
  Search,
  HelpCircle,
  Keyboard,
} from "lucide-react";
import { toast } from "sonner";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { ErrorState } from "@/components/dashboard/error-state";
import { ReviewActionCards } from "@/components/dashboard/actions/shared";
import "../actions/actions.css";
import { AgeLabel, CopyButton } from "@/components/dashboard/primitives";
import { useWideReview } from "@/components/dashboard/use-wide-review";
import { PageHeader } from "@/components/dashboard/page-header";
import { TicketThread } from "@/components/dashboard/ticket-thread";
import {
  GroundingBadge,
  TicketStatusBadge,
  UrgencyBadge,
} from "@/components/dashboard/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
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
import {
  useDecideReview,
  useMe,
  useReviewPreview,
  useReviewQueue,
  useTicketDetail,
} from "@/lib/api/queries";
import type { ReviewIssueItem, ReviewQueueTicket } from "@/lib/api/types";
import { ageMinutes, formatWaitingAge, humanizeHoldReason } from "@/lib/format";
import {
  canApproveIssue,
  canSubmitReject,
  formatDecisionProgress,
} from "@/lib/review-utils";
import { cn } from "@/lib/utils";

export default function ReviewQueuePage() {
  const searchParams = useSearchParams();
  const wideReview = useWideReview();
  const queue = useReviewQueue();
  const decideMutation = useDecideReview();
  const meQuery = useMe();
  const me = meQuery.data;

  const [selectedTicketId, setSelectedTicketId] = useState<string | null>(null);
  const [visibleTicketIds, setVisibleTicketIds] = useState<string[] | null>(
    null,
  );
  useEffect(() => {
    if (!queue.data) return;
    const ids = queue.data.items.map((ticket) => ticket.ticket_id);
    const idSet = new Set(ids);
    // Keep newly fetched rows out of the list until the reviewer chooses to show them.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setVisibleTicketIds((current) =>
      current === null ? ids : current.filter((id) => idSet.has(id)),
    );
  }, [queue.data]);
  const sortedTickets = useMemo(() => {
    const visible =
      visibleTicketIds === null ? null : new Set(visibleTicketIds);
    return [...(queue.data?.items ?? [])]
      .filter(
        (ticket) =>
          !visible ||
          visible.has(ticket.ticket_id) ||
          ticket.ticket_id === selectedTicketId,
      )
      .sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at));
  }, [queue.data?.items, visibleTicketIds, selectedTicketId]);
  const allWaiting = queue.data?.items ?? [];
  const oldestWaiting = allWaiting.reduce<ReviewQueueTicket | null>(
    (oldest, ticket) =>
      !oldest || Date.parse(ticket.created_at) < Date.parse(oldest.created_at)
        ? ticket
        : oldest,
    null,
  );
  const visibleIdSet = new Set(visibleTicketIds ?? []);
  const newTicketCount =
    visibleTicketIds === null
      ? 0
      : allWaiting.filter(
          (ticket) =>
            !visibleIdSet.has(ticket.ticket_id) &&
            ticket.ticket_id !== selectedTicketId,
        ).length;

  const [search, setSearch] = useState("");
  const [queuePage, setQueuePage] = useState(0);
  const [reviewColumns, setReviewColumns] = useState<Record<string, boolean>>({
    Issues: true,
    Category: true,
    Priority: true,
    "Why held": true,
    Source: true,
    Waiting: true,
  });
  const [statusFilter, setStatusFilter] = useState<
    "waiting" | "human" | "failed" | "all"
  >("waiting");
  const otherTickets = useQuery({
    queryKey: ["tickets", 100, "needs_human_reply", me?.tenant_id],
    queryFn: () => apiClient.listTickets(100, "needs_human_reply"),
    enabled: statusFilter !== "waiting" && Boolean(me?.tenant_id),
  });
  const [expanded, setExpanded] = useState<string[]>([]);
  const toggleExpanded = useCallback(
    (id: string) =>
      setExpanded((current) =>
        current.includes(id)
          ? current.filter((item) => item !== id)
          : [...current, id],
      ),
    [],
  );
  const searchRef = useRef<HTMLInputElement>(null);
  const filteredTickets = useMemo(() => {
    const query = search.trim().toLowerCase();
    const eligible =
      statusFilter === "human"
        ? []
        : statusFilter === "failed"
          ? sortedTickets.filter((ticket) =>
              ticket.issues.some((issue) => issue.status === "failed"),
            )
          : sortedTickets;
    return query
      ? eligible.filter((ticket) =>
          [
            ticket.ticket_body,
            ticket.subject,
            ticket.sender,
            ticket.ticket_source,
            ...ticket.issues.map((issue) => issue.category),
          ].some((value) => value?.toLowerCase().includes(query)),
        )
      : eligible;
  }, [search, sortedTickets, statusFilter]);
  const additionalTickets = useMemo(() => {
    const existing = new Set(
      (queue.data?.items ?? []).map((ticket) => ticket.ticket_id),
    );
    const query = search.trim().toLowerCase();
    return (otherTickets.data?.tickets ?? [])
      .filter((ticket) => !existing.has(ticket.id))
      .filter(
        (ticket) =>
          statusFilter === "all" ||
          (statusFilter === "human" &&
            ["needs_human_reply", "partially_resolved"].includes(
              ticket.status,
            )) ||
          (statusFilter === "failed" &&
            ["failed", "send_failed"].includes(ticket.status)),
      )
      .filter(
        (ticket) =>
          !query ||
          [ticket.body, ticket.subject, ticket.sender, ticket.source].some(
            (value) => value?.toLowerCase().includes(query),
          ),
      );
  }, [otherTickets.data, queue.data, search, statusFilter]);
  const queuePageSize = 25;
  const safeQueuePage = Math.min(
    queuePage,
    Math.max(0, Math.ceil(filteredTickets.length / queuePageSize) - 1),
  );
  const pageTickets = filteredTickets.slice(
    safeQueuePage * queuePageSize,
    (safeQueuePage + 1) * queuePageSize,
  );
  const [mobileShowDetail, setMobileShowDetail] = useState(false);
  const [activeIssueId, setActiveIssueId] = useState<string>("0");
  const [openDecisions, setOpenDecisions] = useState<string[]>([]);
  const [editingIssueId, setEditingIssueId] = useState<string | null>(null);
  const [editDraftMap, setEditDraftMap] = useState<Record<string, string>>({});
  const [highlightedChunkId, setHighlightedChunkId] = useState<string | null>(
    null,
  );
  const [rejectTargetIssue, setRejectTargetIssue] =
    useState<ReviewIssueItem | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [shortcutsOpen, setShortcutsOpen] = useState(false);

  const chunkRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const sourcesRef = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const ticketParam = searchParams.get("ticket");
    if (ticketParam) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- one-time deep-link selection from the Slack "Open in dashboard" button
      setSelectedTicketId(ticketParam);
      setMobileShowDetail(true);
    }
  }, [searchParams]);

  const selected: ReviewQueueTicket | null = useMemo(() => {
    if (!selectedTicketId) return null;
    return sortedTickets.find((t) => t.ticket_id === selectedTicketId) ?? null;
  }, [sortedTickets, selectedTicketId]);

  useEffect(() => {
    if (!selectedTicketId || !queue.data || queue.isFetching) return;
    if (
      !queue.data.items.some((ticket) => ticket.ticket_id === selectedTicketId)
    ) {
      // The completed ticket left the queue after the server refreshed it.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setSelectedTicketId(null);
      setMobileShowDetail(false);
      window.history.replaceState(
        window.history.state,
        "",
        "/dashboard/review",
      );
    }
  }, [selectedTicketId, queue.data, queue.isFetching]);

  const activeIssue: ReviewIssueItem | null = useMemo(() => {
    if (!selected?.issues?.length) return null;
    return (
      selected.issues.find((i) => i.issue_id === activeIssueId) ??
      selected.issues[0]
    );
  }, [selected, activeIssueId]);

  const preview = useReviewPreview(selected?.ticket_id);
  const ticketDetail = useTicketDetail(selected?.ticket_id ?? "");

  const handleSelectTicket = useCallback((ticketId: string) => {
    setSelectedTicketId(ticketId);
    window.history.replaceState(
      window.history.state,
      "",
      `/dashboard/review?ticket=${encodeURIComponent(ticketId)}`,
    );
    setActiveIssueId("0");
    setEditingIssueId(null);
    setHighlightedChunkId(null);
    setMobileShowDetail(true);
  }, []);

  const handleApproveIssue = useCallback(
    async (
      ticket: ReviewQueueTicket,
      issue: ReviewIssueItem,
      editedText?: string,
    ) => {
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
        setOpenDecisions((current) =>
          current.filter(
            (key) => key !== `${ticket.ticket_id}:${issue.proposal_id}`,
          ),
        );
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
      } catch (err) {
        toast.error(
          err instanceof Error ? err.message : "Failed to approve issue.",
        );
      }
    },
    [decideMutation],
  );

  async function handleConfirmReject() {
    if (!selected || !rejectTargetIssue || !canSubmitReject(rejectReason))
      return;
    try {
      const res = await decideMutation.mutateAsync({
        ticketId: selected.ticket_id,
        issue_id: rejectTargetIssue.issue_id,
        review_ref: rejectTargetIssue.review_ref ?? undefined,
        action: "reject",
        reject_reason: rejectReason.trim(),
      });
      setOpenDecisions((current) =>
        current.filter(
          (key) =>
            key !== `${selected.ticket_id}:${rejectTargetIssue.proposal_id}`,
        ),
      );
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
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Failed to reject issue.",
      );
    }
  }

  const handleCitationClick = useCallback(
    (chunkId: string) => setHighlightedChunkId(chunkId),
    [],
  );
  useEffect(() => {
    if (!highlightedChunkId) return;
    if (sourcesRef.current) sourcesRef.current.open = true;
    const element = chunkRefs.current[highlightedChunkId];
    if (element && typeof element.scrollIntoView === "function") {
      element.scrollIntoView({
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
          ? "auto"
          : "smooth",
        block: "nearest",
      });
    }
  }, [highlightedChunkId, activeIssueId]);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (
        tag === "input" ||
        tag === "textarea" ||
        tag === "select" ||
        target?.isContentEditable ||
        target?.closest("[role=dialog]")
      )
        return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      if (!selectedTicketId && !mobileShowDetail) {
        if (e.key === "/") {
          e.preventDefault();
          searchRef.current?.focus();
          return;
        }
        if (e.key.toLowerCase() === "e") {
          const id = target
            ?.closest("[data-ticket-id]")
            ?.getAttribute("data-ticket-id");
          if (id) {
            e.preventDefault();
            toggleExpanded(id);
          }
          return;
        }
        if (e.key.toLowerCase() === "j" || e.key.toLowerCase() === "k") {
          const links = Array.from(
            document.querySelectorAll<HTMLAnchorElement>("[data-review-link]"),
          );
          if (!links.length) return;
          e.preventDefault();
          const index = links.indexOf(
            document.activeElement as HTMLAnchorElement,
          );
          const next =
            e.key.toLowerCase() === "j"
              ? Math.min(index + 1, links.length - 1)
              : Math.max(index - 1, 0);
          links[next]?.focus();
        }
        return;
      }
      if (!selected || !selected.issues.length) return;

      const idx = selected.issues.findIndex(
        (i) => i.issue_id === activeIssue?.issue_id,
      );
      if (e.key.toLowerCase() === "j") {
        e.preventDefault();
        const next =
          selected.issues[
            Math.min(selected.issues.length - 1, Math.max(0, idx) + 1)
          ];
        if (next) setActiveIssueId(next.issue_id);
      } else if (e.key.toLowerCase() === "k") {
        e.preventDefault();
        const prev = selected.issues[Math.max(0, idx - 1)];
        if (prev) setActiveIssueId(prev.issue_id);
      }
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    selected,
    activeIssue,
    selectedTicketId,
    mobileShowDetail,
    toggleExpanded,
  ]);

  return (
    <div className="space-y-4">
      <PageHeader
        title="Review"
        description={
          queue.isPending
            ? "Loading the review queue."
            : queue.isError
              ? "The review queue is unavailable."
              : oldestWaiting
                ? `${allWaiting.length.toLocaleString()} waiting. Oldest ${formatWaitingAge(oldestWaiting.created_at)}.`
                : "Nothing is waiting for review."
        }
        actions={
          <div className="flex items-center gap-2">
            <Badge variant="secondary" className="tabular-nums">
              {allWaiting.length} pending tickets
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

      <ReviewActionCards />

      {selectedTicketId && (
        <div className="flex flex-wrap items-center gap-3">
          <Button
            variant="ghost"
            onClick={() => {
              setSelectedTicketId(null);
              setMobileShowDetail(false);
              window.history.replaceState(null, "", "/dashboard/review");
            }}
          >
            Back to Review
          </Button>
          <span className="font-mono text-xs text-muted-foreground">
            {selectedTicketId}
          </span>
          <CopyButton value={selectedTicketId} label="Copy ticket ID" />
          <TicketStatusBadge status="human_review" />
          {selected && (
            <span className="text-xs text-muted-foreground">
              Waiting <AgeLabel date={selected.created_at} />
            </span>
          )}
          <Button
            variant="ghost"
            disabled={
              sortedTickets.findIndex(
                (item) => item.ticket_id === selectedTicketId,
              ) <= 0
            }
            onClick={() => {
              const index = sortedTickets.findIndex(
                (item) => item.ticket_id === selectedTicketId,
              );
              if (index > 0)
                handleSelectTicket(sortedTickets[index - 1].ticket_id);
            }}
          >
            Previous
          </Button>
          <Button
            variant="ghost"
            disabled={
              sortedTickets.findIndex(
                (item) => item.ticket_id === selectedTicketId,
              ) >=
              sortedTickets.length - 1
            }
            onClick={() => {
              const index = sortedTickets.findIndex(
                (item) => item.ticket_id === selectedTicketId,
              );
              if (index >= 0 && index < sortedTickets.length - 1)
                handleSelectTicket(sortedTickets[index + 1].ticket_id);
            }}
          >
            Next
          </Button>
        </div>
      )}
      {queue.isError && (
        <ErrorState
          message={queue.error.message}
          onRetry={() => queue.refetch()}
        />
      )}

      {queue.isPending ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <Skeleton className="h-96 rounded-xl" />
          <Skeleton className="h-96 rounded-xl lg:col-span-2" />
        </div>
      ) : !selectedTicketId && !mobileShowDetail ? (
        <section
          className="dashboard-panel review-list-panel"
          aria-label="Waiting replies"
        >
          <div className="review-list-toolbar">
            <div
              className="review-filter-tabs"
              role="group"
              aria-label="Review status"
            >
              {(
                [
                  { value: "waiting", label: "Waiting" },
                  { value: "human", label: "Needs human reply" },
                  { value: "failed", label: "Failed" },
                  { value: "all", label: "All" },
                ] as const
              ).map((option) => (
                <button
                  key={option.value}
                  type="button"
                  aria-pressed={statusFilter === option.value}
                  onClick={() => {
                    setStatusFilter(option.value);
                    setQueuePage(0);
                  }}
                >
                  {option.label}
                  {option.value === "waiting" && (
                    <span className="review-filter-count">
                      {allWaiting.length}
                    </span>
                  )}
                </button>
              ))}
            </div>
            <label className="review-search">
              <Search aria-hidden="true" />
              <span className="sr-only">Search waiting replies</span>
              <input
                ref={searchRef}
                id="review-search"
                placeholder="Search tickets..."
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value);
                  setQueuePage(0);
                }}
              />
            </label>
            <DropdownMenu>
              <DropdownMenuTrigger
                render={<Button type="button" variant="outline" size="sm" />}
              >
                Columns
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {Object.entries(reviewColumns).map(([label, visible]) => (
                  <DropdownMenuCheckboxItem
                    key={label}
                    checked={visible}
                    onCheckedChange={(checked) =>
                      setReviewColumns((current) => ({
                        ...current,
                        [label]: Boolean(checked),
                      }))
                    }
                  >
                    {label}
                  </DropdownMenuCheckboxItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
          {newTicketCount > 0 && (
            <button
              type="button"
              className="mb-4 block text-sm underline underline-offset-2"
              onClick={() =>
                setVisibleTicketIds(
                  (queue.data?.items ?? []).map((ticket) => ticket.ticket_id),
                )
              }
            >
              {newTicketCount.toLocaleString()} new, show
            </button>
          )}

          {meQuery.isError && statusFilter !== "waiting" && (
            <ErrorState
              message={meQuery.error.message}
              onRetry={() => meQuery.refetch()}
            />
          )}
          {otherTickets.isError && statusFilter !== "waiting" && (
            <ErrorState
              message={otherTickets.error.message}
              onRetry={() => otherTickets.refetch()}
            />
          )}
          {statusFilter !== "waiting" &&
            (meQuery.isPending || otherTickets.isFetching) && (
              <p className="py-4 text-sm text-muted-foreground">
                Loading tickets...
              </p>
            )}
          {filteredTickets.length === 0 &&
            additionalTickets.length === 0 &&
            (statusFilter === "waiting" ||
              (!meQuery.isPending && !otherTickets.isFetching)) &&
            !queue.isError &&
            (statusFilter === "waiting" ||
              (!meQuery.isError && !otherTickets.isError)) && (
              <p className="py-4 text-sm text-muted-foreground">
                {statusFilter === "waiting" && !search
                  ? "Nothing is waiting."
                  : "No replies match this filter."}
              </p>
            )}
          <div className="overflow-x-auto">
            <table className="dashboard-overview-table dashboard-review-table">
              <thead>
                <tr>
                  <th>Ticket</th>
                  {Object.entries(reviewColumns).map(
                    ([label, visible]) =>
                      visible && <th key={label}>{label}</th>,
                  )}
                </tr>
              </thead>
              <tbody>
                {pageTickets.map((ticket) => (
                  <Fragment key={ticket.ticket_id}>
                    <tr data-ticket-id={ticket.ticket_id}>
                      <td data-label="Ticket">
                        <div className="review-ticket-cell">
                          <button
                            type="button"
                            aria-expanded={expanded.includes(ticket.ticket_id)}
                            aria-label={`Show details for ${ticket.subject || ticket.sender || "ticket"}`}
                            onClick={() => toggleExpanded(ticket.ticket_id)}
                            className="mr-2"
                          >
                            {expanded.includes(ticket.ticket_id) ? (
                              <ChevronDown aria-hidden="true" />
                            ) : (
                              <ChevronRight aria-hidden="true" />
                            )}
                          </button>
                          <a
                            data-review-link
                            href={`/dashboard/review?ticket=${encodeURIComponent(ticket.ticket_id)}`}
                            onClick={(event) => {
                              if (
                                !event.metaKey &&
                                !event.ctrlKey &&
                                !event.shiftKey &&
                                event.button === 0
                              ) {
                                event.preventDefault();
                                handleSelectTicket(ticket.ticket_id);
                              }
                            }}
                            className="block hover:underline"
                          >
                            <span
                              className="block review-ticket-id"
                              title={ticket.ticket_id}
                            >
                              {ticket.ticket_id}
                            </span>
                            <span className="block truncate text-muted-foreground">
                              {ticket.subject ||
                                ticket.sender ||
                                ticket.ticket_body}
                            </span>
                          </a>
                        </div>
                      </td>
                      {reviewColumns["Issues"] && (
                        <td data-label="Issues">
                          <TicketStatusBadge
                            status={
                              ticket.issues.some(
                                (issue) => issue.status === "failed",
                              )
                                ? "failed"
                                : "human_review"
                            }
                          />
                          <span className="review-issue-count">
                            {ticket.decided_count} of {ticket.total_issues}{" "}
                            decided
                          </span>
                        </td>
                      )}
                      <td data-label="Category" className="capitalize">
                        {ticket.issues[0]?.category || "Unknown"}
                      </td>
                      {reviewColumns["Priority"] && (
                        <td data-label="Priority">
                          {ticket.issues[0] && (
                            <UrgencyBadge urgency={ticket.issues[0].urgency} />
                          )}
                        </td>
                      )}
                      {reviewColumns["Why held"] && (
                        <td data-label="Why held">
                          {ticket.gate_reasons?.[0]
                            ? humanizeHoldReason(ticket.gate_reasons[0])
                            : ticket.connector_hold_reason || "Review required"}
                        </td>
                      )}
                      {reviewColumns["Source"] && (
                        <td data-label="Source">
                          {ticket.ticket_source || "Unknown"}
                        </td>
                      )}
                      <td
                        data-label="Waiting"
                        title={new Date(ticket.created_at).toLocaleString()}
                      >
                        <span
                          className={cn(
                            "dashboard-status dashboard-status-badge dashboard-status-badge-held",
                            ageMinutes(ticket.created_at) > 3 * 24 * 60 &&
                              "font-medium text-foreground",
                          )}
                        >
                          <span
                            className="dashboard-status-dot dashboard-status-held"
                            aria-hidden="true"
                          />
                          {formatWaitingAge(ticket.created_at)}
                        </span>
                      </td>
                    </tr>
                    {expanded.includes(ticket.ticket_id) && (
                      <tr>
                        <td
                          colSpan={
                            1 +
                            Object.values(reviewColumns).filter(Boolean).length
                          }
                        >
                          <div className="review-expanded">
                            <div>
                              <h3>Why this was held</h3>
                              {ticket.gate_reasons?.length ? (
                                <ul>
                                  {ticket.gate_reasons.map((reason) => (
                                    <li key={reason}>
                                      {humanizeHoldReason(reason)}
                                    </li>
                                  ))}
                                </ul>
                              ) : (
                                <p>
                                  {ticket.connector_hold_reason ||
                                    "Review required"}
                                </p>
                              )}
                            </div>
                            <div>
                              <h3>Draft reply (preview)</h3>
                              <p className="line-clamp-3 whitespace-pre-wrap">
                                {ticket.issues[0]?.draft_text ||
                                  "No draft is available."}
                              </p>
                            </div>
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              onClick={() =>
                                handleSelectTicket(ticket.ticket_id)
                              }
                            >
                              Review
                            </Button>
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
          <div className="review-list-footer">
            <span>
              {filteredTickets.length
                ? `Showing ${safeQueuePage * queuePageSize + 1}–${Math.min((safeQueuePage + 1) * queuePageSize, filteredTickets.length)} of ${filteredTickets.length} waiting replies`
                : "No waiting replies"}
            </span>
            <div>
              <Button
                variant="outline"
                size="sm"
                disabled={safeQueuePage === 0}
                onClick={() => setQueuePage(safeQueuePage - 1)}
              >
                Previous
              </Button>
              <span>{safeQueuePage + 1}</span>
              <Button
                variant="outline"
                size="sm"
                disabled={
                  (safeQueuePage + 1) * queuePageSize >= filteredTickets.length
                }
                onClick={() => setQueuePage(safeQueuePage + 1)}
              >
                Next
              </Button>
            </div>
          </div>
          {additionalTickets.length > 0 && (
            <>
              <p className="mt-4 text-xs text-muted-foreground">
                Showing up to 100 follow-up tickets.
              </p>
              <div className="overflow-x-auto">
                <table className="dashboard-overview-table dashboard-compact-list">
                  <caption className="sr-only">
                    Tickets needing follow-up
                  </caption>
                  <thead>
                    <tr>
                      <th>Ticket</th>
                      <th>Status</th>
                      <th>Source</th>
                      <th>Created</th>
                    </tr>
                  </thead>
                  <tbody>
                    {additionalTickets.map((ticket) => (
                      <tr key={ticket.id}>
                        <td data-label="Ticket">
                          <a
                            data-review-link
                            className="hover:underline"
                            href={`/dashboard/tickets/${encodeURIComponent(ticket.id)}`}
                          >
                            {ticket.subject || ticket.sender || ticket.body}
                          </a>
                        </td>
                        <td data-label="Status">
                          <TicketStatusBadge status={ticket.status} />
                        </td>
                        <td data-label="Source">
                          {ticket.source || "Unknown"}
                        </td>
                        <td data-label="Created">
                          <AgeLabel date={ticket.created_at} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </section>
      ) : (
        <div className="dashboard-review-workspace grid grid-cols-1 lg:min-h-96">
          {/* Customer message and facts */}
          <div
            className={cn(
              "rounded-xl border bg-card lg:col-span-3 lg:flex lg:flex-col lg:min-h-0",
              mobileShowDetail ? "block" : "hidden lg:flex",
            )}
          >
            <ScrollArea className="h-full p-4">
              {selected && (
                <div className="space-y-4">
                  <h2 className="text-base">Customer message</h2>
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
                      <p
                        role="alert"
                        className="mb-3 rounded-md border p-3 text-sm"
                      >
                        {selected.connector_hold_reason}
                      </p>
                    )}
                    {(selected.gate_reasons ?? []).map((reason) => (
                      <p key={reason} className="text-sm">
                        {humanizeHoldReason(reason)}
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
                </div>
              )}
            </ScrollArea>
          </div>

          {/* Center: Ticket + Per-Issue Breakdown + Final Message Preview */}
          <div
            className={cn(
              "rounded-xl border bg-card lg:col-span-6 lg:flex lg:flex-col lg:min-h-0",
              mobileShowDetail ? "block" : "hidden lg:flex",
            )}
          >
            {selected && (
              <>
                <div className="flex items-center justify-between border-b px-4 py-2.5 lg:hidden">
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                      setSelectedTicketId(null);
                      setMobileShowDetail(false);
                      window.history.replaceState(
                        window.history.state,
                        "",
                        "/dashboard/review",
                      );
                    }}
                    className="gap-1.5"
                  >
                    Back to queue
                  </Button>
                  <Badge variant="outline" className="tabular-nums">
                    {selected.decided_count}/{selected.total_issues} decided
                  </Badge>
                </div>

                <ScrollArea className="lg:flex-1 p-4">
                  <div className="space-y-5">
                    {/* Per-issue cards */}
                    <div className="space-y-3">
                      <div className="flex items-center justify-between">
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
                        const decisionKey = `${selected.ticket_id}:${issue.proposal_id}`;
                        if (
                          issue.decision &&
                          !openDecisions.includes(decisionKey)
                        ) {
                          return (
                            <div
                              key={issue.issue_id}
                              className="flex flex-wrap items-center gap-3 border-t py-3 text-sm"
                            >
                              <span>Issue {Number(issue.issue_id) + 1}</span>
                              <TicketStatusBadge status={issue.decision} />
                              {issue.decision === "rejected" &&
                                issue.reject_reason && (
                                  <span className="text-muted-foreground">
                                    {issue.reject_reason}
                                  </span>
                                )}
                              <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                onClick={() => {
                                  setActiveIssueId(issue.issue_id);
                                  setOpenDecisions((current) => [
                                    ...current,
                                    decisionKey,
                                  ]);
                                }}
                              >
                                Change
                              </Button>
                            </div>
                          );
                        }

                        return (
                          <Card
                            key={issue.issue_id}
                            onClick={() => setActiveIssueId(issue.issue_id)}
                            className={cn(
                              "cursor-pointer transition-all",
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
                                  <Badge
                                    variant="outline"
                                    className="text-muted-foreground"
                                  >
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
                                  Draft failed - write a reply via Edit or
                                  reject this issue.
                                </div>
                              )}

                              {isEditing ? (
                                <div
                                  className="space-y-2"
                                  onClick={(e) => e.stopPropagation()}
                                >
                                  <Textarea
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
                                    {currentEditText !==
                                      (issue.draft_text ?? "") && (
                                      <>
                                        <span className="text-xs text-muted-foreground">
                                          Edited
                                        </span>
                                        <Button
                                          size="sm"
                                          variant="ghost"
                                          type="button"
                                          onClick={() =>
                                            setEditDraftMap((previous) => ({
                                              ...previous,
                                              [issue.proposal_id]:
                                                issue.draft_text ?? "",
                                            }))
                                          }
                                        >
                                          Revert
                                        </Button>
                                      </>
                                    )}
                                    <Button
                                      size="sm"
                                      disabled={
                                        decideMutation.isPending ||
                                        !currentEditText.trim()
                                      }
                                      onClick={() =>
                                        handleApproveIssue(
                                          selected,
                                          issue,
                                          currentEditText,
                                        )
                                      }
                                    >
                                      Save & Approve
                                    </Button>
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      onClick={() => setEditingIssueId(null)}
                                    >
                                      Cancel
                                    </Button>
                                  </div>
                                </div>
                              ) : (
                                <div className="rounded-md border bg-background p-3 text-sm whitespace-pre-wrap">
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
                                      onMouseEnter={() => {
                                        setActiveIssueId(issue.issue_id);
                                        handleCitationClick(cid);
                                      }}
                                      onFocus={() => {
                                        setActiveIssueId(issue.issue_id);
                                        handleCitationClick(cid);
                                      }}
                                      className="font-mono text-xs underline underline-offset-2"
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

                              <div
                                className="flex flex-wrap items-center gap-2 pt-1"
                                onClick={(e) => e.stopPropagation()}
                              >
                                <Button
                                  size="sm"
                                  disabled={
                                    decideMutation.isPending || !approvable
                                  }
                                  onClick={() =>
                                    handleApproveIssue(
                                      selected,
                                      issue,
                                      issue.edited_text ?? undefined,
                                    )
                                  }
                                  className="gap-1.5"
                                >
                                  Approve
                                </Button>
                                <Button
                                  size="sm"
                                  variant="outline"
                                  disabled={decideMutation.isPending}
                                  onClick={() => {
                                    setActiveIssueId(issue.issue_id);
                                    setEditDraftMap((prev) => ({
                                      ...prev,
                                      [issue.proposal_id]:
                                        issue.edited_text ??
                                        issue.draft_text ??
                                        "",
                                    }));
                                    setEditingIssueId(issue.proposal_id);
                                  }}
                                  className="gap-1.5"
                                >
                                  Edit
                                </Button>
                                <Button
                                  size="sm"
                                  variant="outline"
                                  disabled={decideMutation.isPending}
                                  onClick={() => {
                                    setActiveIssueId(issue.issue_id);
                                    setRejectTargetIssue(issue);
                                  }}
                                  className="gap-1.5 text-destructive hover:bg-destructive/10 hover:text-destructive"
                                >
                                  Reject
                                </Button>
                              </div>
                            </CardContent>
                          </Card>
                        );
                      })}
                    </div>

                    {/* Final assembled message preview */}
                    <Accordion className="border-t pt-2">
                      <AccordionItem value="final-reply">
                        <AccordionTrigger>Final reply</AccordionTrigger>
                        <AccordionContent>
                          <p className="text-xs text-muted-foreground">
                            {formatDecisionProgress(
                              selected.decided_count,
                              selected.total_issues,
                            )}
                          </p>
                          <div className="pt-3 text-sm whitespace-pre-wrap">
                            {preview.isPending ? (
                              <Skeleton className="h-20 w-full" />
                            ) : preview.data?.final_message ? (
                              preview.data.final_message
                            ) : selected.decided_count === 0 ? (
                              <span className="italic text-muted-foreground">
                                Approve or reject issues above to preview the
                                final customer reply.
                              </span>
                            ) : (
                              <span className="italic text-muted-foreground">
                                All decided issues are rejected - nothing will
                                be sent; ticket moves to Needs human reply.
                              </span>
                            )}
                          </div>
                        </AccordionContent>
                      </AccordionItem>
                    </Accordion>
                  </div>
                </ScrollArea>
              </>
            )}
          </div>

          {/* Right: Retrieved & Cited Sources for active issue */}
          <div
            className={cn(
              "rounded-xl border bg-card lg:col-span-3 lg:flex lg:flex-col lg:min-h-0",
              mobileShowDetail ? "block" : "hidden lg:flex",
            )}
          >
            <details
              ref={sourcesRef}
              open={wideReview ? true : undefined}
              className="dashboard-sources"
            >
              <summary className="dashboard-sources-summary">Sources</summary>
              <div className="border-b px-4 py-3">
                <h2 className="text-sm font-medium text-foreground">
                  Sources - Issue{" "}
                  {activeIssue ? Number(activeIssue.issue_id) + 1 : 1} (
                  {activeIssue?.retrieved_chunks?.length ?? 0})
                </h2>
                <p className="text-xs text-muted-foreground">
                  Threshold:{" "}
                  {selected?.threshold?.toFixed(2) ?? "Not available"} · Click a
                  citation chip to scroll.
                </p>
              </div>
              <ScrollArea className="h-full max-h-96 lg:max-h-none lg:flex-1 p-4">
                <h3 className="text-sm font-medium">Data used</h3>
                {(selected?.tool_facts ?? [])
                  .filter((fact) =>
                    (activeIssue?.tool_citations ?? []).includes(
                      fact.source_id,
                    ),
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
                          "ring-2 ring-foreground",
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
                              highlighted && "ring-2 ring-foreground",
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
                                    : "-"}{" "}
                                  /{" "}
                                  {selected?.threshold?.toFixed(2) ??
                                    "Not available"}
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
            </details>
          </div>
        </div>
      )}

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
              Navigate the selected issue without a mouse.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2 text-sm">
            <div className="flex items-center justify-between py-1">
              <span>Next / previous issue</span>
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
