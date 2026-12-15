"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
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
import { GroundingBadge, UrgencyBadge } from "@/components/dashboard/status-badge";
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
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useDecideReview, useReviewQueue } from "@/lib/api/queries";
import type { ReviewQueueItem } from "@/lib/api/types";
import { ageMinutes, formatRelativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const URGENCY_ORDER: Record<string, number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
};

const SLA_WARNING_MINUTES = 60;

export default function ReviewQueuePage() {
  const queue = useReviewQueue();
  const decideMutation = useDecideReview();

  const sortedItems = useMemo(() => {
    const raw = queue.data?.items ?? [];
    return [...raw].sort((a, b) => {
      const ua = URGENCY_ORDER[a.urgency?.toLowerCase()] ?? 9;
      const ub = URGENCY_ORDER[b.urgency?.toLowerCase()] ?? 9;
      if (ua !== ub) return ua - ub;
      return new Date(a.created_at).getTime() - new Date(b.created_at).getTime();
    });
  }, [queue.data?.items]);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hoveredChunkId, setHoveredChunkId] = useState<string | null>(null);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [rejectReason, setRejectReason] = useState("");
  const [shortcutsOpen, setShortcutsOpen] = useState(false);

  const selected: ReviewQueueItem | null = useMemo(() => {
    if (!sortedItems.length) return null;
    return sortedItems.find((i) => i.proposal_id === selectedId) ?? sortedItems[0];
  }, [sortedItems, selectedId]);

  const selectedIndex = selected
    ? sortedItems.findIndex((i) => i.proposal_id === selected.proposal_id)
    : -1;

  const handleApprove = useCallback(
    async (item: ReviewQueueItem) => {
      try {
        await decideMutation.mutateAsync({ ticketId: item.ticket_id, action: "approve" });
        toast.success("Draft approved and sent to customer.");
      } catch (err) {
        toast.error(err instanceof Error ? err.message : "Failed to approve draft.");
      }
    },
    [decideMutation]
  );

  const handleConfirmReject = useCallback(async () => {
    if (!selected) return;
    try {
      await decideMutation.mutateAsync({ ticketId: selected.ticket_id, action: "reject" });
      toast.success("Draft rejected.");
      setRejectOpen(false);
      setRejectReason("");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Failed to reject draft.");
    }
  }, [decideMutation, selected]);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || target?.isContentEditable) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      if (e.key === "?") {
        e.preventDefault();
        setShortcutsOpen((v) => !v);
        return;
      }
      if (!sortedItems.length) return;

      if (e.key.toLowerCase() === "j") {
        e.preventDefault();
        const next = sortedItems[Math.min(sortedItems.length - 1, selectedIndex + 1)];
        if (next) setSelectedId(next.proposal_id);
      } else if (e.key.toLowerCase() === "k") {
        e.preventDefault();
        const prev = sortedItems[Math.max(0, selectedIndex - 1)];
        if (prev) setSelectedId(prev.proposal_id);
      } else if (e.key.toLowerCase() === "a" && selected && !rejectOpen) {
        e.preventDefault();
        handleApprove(selected);
      } else if (e.key.toLowerCase() === "r" && selected && !rejectOpen) {
        e.preventDefault();
        setRejectOpen(true);
      }
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [sortedItems, selectedIndex, selected, rejectOpen, handleApprove]);

  return (
    <div className="space-y-4">
      <PageHeader
        title="Review Queue"
        description="Inspect held drafts, verify cited sources, and approve or reject before anything reaches a customer."
        actions={
          <div className="flex items-center gap-2">
            <Badge variant="secondary" className="tabular-nums">
              {sortedItems.length} pending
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
        <ErrorState message={queue.error.message} onRetry={() => queue.refetch()} />
      )}

      {queue.isPending ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <Skeleton className="h-[520px] rounded-xl" />
          <Skeleton className="h-[520px] rounded-xl lg:col-span-2" />
        </div>
      ) : sortedItems.length === 0 ? (
        <EmptyState
          icon={Inbox}
          title="Inbox zero"
          description="Nothing is waiting for human review right now."
        />
      ) : (
        <div className="rounded-xl border bg-card">
          <ResizablePanelGroup orientation="horizontal" className="min-h-[600px]">
            {/* Left: Queue list */}
            <ResizablePanel defaultSize={28} minSize={20}>
              <ScrollArea className="h-[600px]">
                <div className="divide-y p-2">
                  {sortedItems.map((item) => {
                    const isSelected = selected?.proposal_id === item.proposal_id;
                    const age = ageMinutes(item.created_at);
                    const slaWarn = age >= SLA_WARNING_MINUTES;
                    return (
                      <button
                        key={item.proposal_id}
                        type="button"
                        onClick={() => setSelectedId(item.proposal_id)}
                        className={cn(
                          "w-full rounded-lg p-3 text-left transition-colors",
                          isSelected
                            ? "bg-primary/10 ring-1 ring-primary/40"
                            : "hover:bg-muted/60"
                        )}
                      >
                        <div className="mb-1.5 flex items-center justify-between gap-2">
                          <div className="flex items-center gap-1.5">
                            <UrgencyBadge urgency={item.urgency} />
                            <Badge variant="outline" className="capitalize">
                              {item.category}
                            </Badge>
                          </div>
                          <span
                            className={cn(
                              "inline-flex items-center gap-1 text-xs tabular-nums",
                              slaWarn ? "font-medium text-status-warning" : "text-muted-foreground"
                            )}
                          >
                            <Clock className="size-3" aria-hidden="true" />
                            {formatRelativeTime(item.created_at)}
                          </span>
                        </div>
                        <p className="line-clamp-2 text-sm text-foreground">{item.ticket_body}</p>
                        <p className="mt-1 text-xs text-muted-foreground">
                          {item.grounding_status === "grounded"
                            ? "Held by category policy"
                            : item.grounding_status === "partial"
                              ? "Partial doc coverage"
                              : "Insufficient evidence"}
                        </p>
                      </button>
                    );
                  })}
                </div>
              </ScrollArea>
            </ResizablePanel>

            <ResizableHandle withHandle />

            {/* Center: Ticket + Draft + Actions */}
            <ResizablePanel defaultSize={44} minSize={30}>
              {selected && (
                <div className="flex h-[600px] flex-col justify-between">
                  <ScrollArea className="flex-1 p-5">
                    <div className="space-y-5">
                      <div>
                        <div className="mb-1.5 flex items-center justify-between">
                          <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                            Customer message
                          </span>
                          {selected.ticket_source && (
                            <Badge variant="outline" className="capitalize">
                              {selected.ticket_source}
                            </Badge>
                          )}
                        </div>
                        <div className="rounded-lg border bg-muted/40 p-3.5 text-sm leading-relaxed whitespace-pre-wrap">
                          {selected.ticket_body}
                        </div>
                      </div>

                      {selected.issue_summary && (
                        <div>
                          <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                            Triaged issue
                          </span>
                          <p className="mt-1 text-sm text-foreground">{selected.issue_summary}</p>
                        </div>
                      )}

                      <div>
                        <div className="mb-1.5 flex items-center justify-between gap-2">
                          <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                            Proposed reply
                          </span>
                          <GroundingBadge status={selected.grounding_status} />
                        </div>
                        <div className="rounded-lg border bg-background p-3.5 text-sm leading-relaxed whitespace-pre-wrap">
                          {selected.draft_text?.trim() ? (
                            selected.draft_text
                          ) : (
                            <span className="italic text-muted-foreground">
                              No draft generated — not enough matching documentation.
                            </span>
                          )}
                        </div>

                        {(selected.citations?.length ?? 0) > 0 && (
                          <div className="mt-2 flex flex-wrap items-center gap-1.5">
                            <span className="text-xs text-muted-foreground">Citations:</span>
                            {selected.citations.map((cid, idx) => (
                              <button
                                key={cid}
                                type="button"
                                onMouseEnter={() => setHoveredChunkId(cid)}
                                onMouseLeave={() => setHoveredChunkId(null)}
                                className="inline-flex items-center rounded-md border bg-brand-accent/15 px-2 py-0.5 font-mono text-xs text-foreground transition-colors hover:bg-brand-accent/30"
                              >
                                [{idx + 1}]
                              </button>
                            ))}
                          </div>
                        )}
                      </div>

                      {(selected.uncovered_aspects?.length ?? 0) > 0 && (
                        <div className="rounded-lg border border-status-warning/30 bg-status-warning/10 p-3.5">
                          <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-status-warning">
                            <ShieldAlert className="size-4" aria-hidden="true" />
                            Why held / uncovered aspects
                          </div>
                          <ul className="list-disc space-y-1 pl-4 text-xs text-foreground">
                            {selected.uncovered_aspects.map((u, idx) => (
                              <li key={idx}>{u}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  </ScrollArea>

                  <div className="flex flex-wrap items-center justify-between gap-2 border-t bg-muted/20 p-4">
                    <div className="flex items-center gap-2">
                      <Button
                        disabled={decideMutation.isPending}
                        onClick={() => handleApprove(selected)}
                        className="gap-1.5"
                      >
                        <CheckCircle2 className="size-4" aria-hidden="true" />
                        Approve & send
                        <Kbd className="ml-1 hidden sm:inline-flex">A</Kbd>
                      </Button>
                      <Button
                        variant="outline"
                        disabled={decideMutation.isPending}
                        onClick={() => setRejectOpen(true)}
                        className="gap-1.5 text-destructive hover:bg-destructive/10 hover:text-destructive"
                      >
                        <XCircle className="size-4" aria-hidden="true" />
                        Reject
                        <Kbd className="ml-1 hidden sm:inline-flex">R</Kbd>
                      </Button>
                    </div>

                    <Tooltip>
                      <TooltipTrigger
                        render={
                          <Button variant="ghost" size="sm" disabled className="gap-1.5" />
                        }
                      >
                        <Pencil className="size-3.5" aria-hidden="true" />
                        Edit draft
                      </TooltipTrigger>
                      <TooltipContent>
                        Inline editing unlocks after backend draft-hash support lands.
                      </TooltipContent>
                    </Tooltip>
                  </div>
                </div>
              )}
            </ResizablePanel>

            <ResizableHandle withHandle />

            {/* Right: Cited Sources */}
            <ResizablePanel defaultSize={28} minSize={20}>
              <div className="flex h-[600px] flex-col">
                <div className="border-b px-4 py-3">
                  <h2 className="text-sm font-medium text-foreground">
                    Cited sources ({selected?.retrieved_chunks?.length ?? 0})
                  </h2>
                  <p className="text-xs text-muted-foreground">
                    Hover a citation chip to highlight its passage.
                  </p>
                </div>
                <ScrollArea className="flex-1 p-4">
                  {selected?.retrieved_chunks?.length ? (
                    <div className="space-y-3">
                      {selected.retrieved_chunks.map((chunk, idx) => {
                        const highlighted = hoveredChunkId === chunk.id;
                        return (
                          <Card
                            key={chunk.id}
                            className={cn(
                              "transition-all",
                              highlighted && "ring-2 ring-brand-accent"
                            )}
                          >
                            <CardHeader className="pb-2">
                              <CardTitle className="flex items-center justify-between text-xs font-mono text-muted-foreground">
                                <span>Source [{idx + 1}]</span>
                                <span className="truncate max-w-[140px]">{chunk.id.slice(0, 8)}</span>
                              </CardTitle>
                            </CardHeader>
                            <CardContent className="text-xs leading-relaxed text-foreground">
                              {chunk.chunk_text}
                            </CardContent>
                          </Card>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="flex flex-col items-center justify-center py-12 text-center text-xs text-muted-foreground">
                      <HelpCircle className="mb-2 size-5 opacity-60" aria-hidden="true" />
                      No document chunks were cited for this draft.
                    </div>
                  )}
                </ScrollArea>
              </div>
            </ResizablePanel>
          </ResizablePanelGroup>
        </div>
      )}

      {/* Reject confirmation dialog */}
      <Dialog open={rejectOpen} onOpenChange={setRejectOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Reject this draft?</DialogTitle>
            <DialogDescription>
              Nothing will be sent to the customer. This removes the draft from the queue.
            </DialogDescription>
          </DialogHeader>
          <Textarea
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            placeholder="Optional note (e.g. wrong policy, missing context)..."
            rows={3}
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setRejectOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={decideMutation.isPending}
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
            <DialogDescription>Navigate and decide tickets without a mouse.</DialogDescription>
          </DialogHeader>
          <div className="space-y-2 text-sm">
            <div className="flex items-center justify-between py-1">
              <span>Next / previous item</span>
              <div className="flex gap-1">
                <Kbd>J</Kbd>
                <Kbd>K</Kbd>
              </div>
            </div>
            <div className="flex items-center justify-between py-1">
              <span>Approve & send selected</span>
              <Kbd>A</Kbd>
            </div>
            <div className="flex items-center justify-between py-1">
              <span>Reject selected</span>
              <Kbd>R</Kbd>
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
