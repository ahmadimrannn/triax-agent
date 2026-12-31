"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/dashboard/data-table";
import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import {
  TicketStatusBadge,
  UrgencyBadge,
} from "@/components/dashboard/status-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useReviewQueue, useTickets } from "@/lib/api/queries";
import type { TicketSummary } from "@/lib/api/types";
import { formatRelativeTime } from "@/lib/format";

export default function TicketsPage() {
  const [statusFilter, setStatusFilter] = useState<string | undefined>(
    undefined,
  );
  const tickets = useTickets(
    100,
    statusFilter === "waiting"
      ? undefined
      : statusFilter === "failed"
        ? "needs_human_reply"
        : statusFilter,
  );
  const queue = useReviewQueue();
  const waiting = statusFilter === "waiting";
  const rows: TicketSummary[] = waiting
    ? (queue.data?.items ?? []).map((item) => ({
        id: item.ticket_id,
        body: item.ticket_body,
        subject: item.subject,
        sender: item.sender,
        category: item.issues[0]?.category || "Unknown",
        urgency: item.issues[0]?.urgency || "unknown",
        status: item.issues.some((issue) => issue.status === "failed")
          ? "failed"
          : "human_review",
        source: item.ticket_source,
        created_at: item.created_at,
      }))
    : (tickets.data?.tickets ?? []).filter((item) =>
        statusFilter === "failed"
          ? ["failed", "send_failed"].includes(item.status)
          : statusFilter === "needs_human_reply"
            ? [
                "needs_human_reply",
                "partially_resolved",
                "held_connector",
              ].includes(item.status)
            : true,
      );
  const loading = waiting ? queue.isPending : tickets.isPending;
  const error = waiting ? queue.error : tickets.error;
  const retry = waiting ? queue.refetch : tickets.refetch;

  const columns = useMemo<ColumnDef<TicketSummary>[]>(
    () => [
      {
        accessorKey: "body",
        header: "Ticket",
        cell: ({ row }) => (
          <Link
            href={`/dashboard/tickets/${encodeURIComponent(row.original.id)}`}
            className="block max-w-md truncate text-foreground hover:underline"
          >
            <span className="block truncate">
              {row.original.subject || row.original.body}
            </span>
            <span className="block truncate text-xs text-muted-foreground">
              {row.original.id}
            </span>
          </Link>
        ),
      },
      {
        accessorKey: "sender",
        header: "Customer",
        cell: ({ row }) => (
          <span className="text-muted-foreground">
            {row.original.sender || "Unknown"}
          </span>
        ),
      },
      {
        accessorKey: "category",
        header: "Category",
        cell: ({ row }) => (
          <span className="capitalize text-muted-foreground">
            {row.original.category}
          </span>
        ),
      },
      {
        accessorKey: "urgency",
        header: "Priority",
        cell: ({ row }) => <UrgencyBadge urgency={row.original.urgency} />,
      },
      {
        accessorKey: "status",
        header: "Status",
        cell: ({ row }) => <TicketStatusBadge status={row.original.status} />,
      },
      {
        accessorKey: "source",
        header: "Source",
        cell: ({ row }) => (
          <span className="text-xs capitalize text-muted-foreground">
            {row.original.source || "api"}
          </span>
        ),
      },
      {
        accessorKey: "created_at",
        header: "Created",
        cell: ({ row }) => (
          <span
            title={new Date(row.original.created_at).toLocaleString()}
            className="text-xs text-muted-foreground tabular-nums"
          >
            {formatRelativeTime(row.original.created_at)}
          </span>
        ),
      },
    ],
    [],
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Tickets"
        description="All inbound customer tickets processed for your workspace."
      />

      {error && <ErrorState message={error.message} onRetry={() => retry()} />}

      {error ? null : loading ? (
        <Skeleton className="h-96 rounded-xl" />
      ) : (
        <>
          <DataTable
            columns={columns}
            data={rows}
            searchPlaceholder="Filter tickets..."
            caption="Customer support tickets"
            toolbar={
              <div
                className="review-filter-tabs"
                role="group"
                aria-label="Ticket status"
              >
                {[
                  { value: undefined, label: "All" },
                  { value: "waiting", label: "Waiting" },
                  { value: "needs_human_reply", label: "Needs human reply" },
                  { value: "failed", label: "Failed" },
                  { value: "resolved", label: "Resolved" },
                  { value: "ignored", label: "Ignored" },
                ].map((option) => (
                  <button
                    key={option.label}
                    type="button"
                    aria-pressed={statusFilter === option.value}
                    onClick={() => setStatusFilter(option.value)}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
            }
          />
          {!waiting && (
            <p className="text-xs text-muted-foreground">
              Showing up to 100 tickets.
            </p>
          )}
        </>
      )}
    </div>
  );
}
