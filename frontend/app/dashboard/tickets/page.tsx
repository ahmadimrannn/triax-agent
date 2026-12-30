"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import type { ColumnDef } from "@tanstack/react-table";
import { Ticket } from "lucide-react";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState } from "@/components/dashboard/empty-state";
import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import { TicketStatusBadge, UrgencyBadge } from "@/components/dashboard/status-badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useTickets } from "@/lib/api/queries";
import type { TicketSummary } from "@/lib/api/types";
import { formatRelativeTime } from "@/lib/format";

export default function TicketsPage() {
  const [statusFilter, setStatusFilter] = useState<string | undefined>(undefined);
  const tickets = useTickets(100, statusFilter);

  const columns = useMemo<ColumnDef<TicketSummary>[]>(
    () => [
      {
        accessorKey: "body",
        header: "Ticket",
        cell: ({ row }) => (
          <Link href={`/dashboard/tickets/${encodeURIComponent(row.original.id)}`} className="block max-w-md truncate text-foreground hover:underline">{row.original.subject || row.original.body}</Link>
        ),
      },
      {
        accessorKey: "sender",
        header: "Customer",
        cell: ({ row }) => <span className="text-muted-foreground">{row.original.sender || "Unknown"}</span>,
      },
      {
        accessorKey: "category",
        header: "Category",
        cell: ({ row }) => (
          <span className="capitalize text-muted-foreground">{row.original.category}</span>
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
          <span title={new Date(row.original.created_at).toLocaleString()} className="text-xs text-muted-foreground tabular-nums">
            {formatRelativeTime(row.original.created_at)}
          </span>
        ),
      },
    ],
    []
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Tickets"
        description="All inbound customer tickets processed for your workspace."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant={statusFilter === undefined ? "default" : "outline"}
              onClick={() => setStatusFilter(undefined)}
            >
              All
            </Button>
            <Button
              size="sm"
              variant={statusFilter === "needs_human_reply" ? "default" : "outline"}
              onClick={() => setStatusFilter("needs_human_reply")}
            >
              Needs human reply
            </Button>
            <Button
              size="sm"
              variant={statusFilter === "failed" ? "default" : "outline"}
              onClick={() => setStatusFilter("failed")}
            >
              Failed
            </Button>
            <Button
              size="sm"
              variant={statusFilter === "ignored" ? "default" : "outline"}
              onClick={() => setStatusFilter("ignored")}
            >
              Ignored
            </Button>
          </div>
        }
      />

      {tickets.isError && (
        <ErrorState message={tickets.error.message} onRetry={() => tickets.refetch()} />
      )}

      {tickets.isPending ? (
        <Skeleton className="h-96 rounded-xl" />
      ) : !tickets.data?.tickets?.length ? (
        <EmptyState
          icon={Ticket}
          title="No tickets yet"
          description="Connect a channel or submit a test ticket in Playground."
        />
      ) : (
        <DataTable
          columns={columns}
          data={tickets.data.tickets}
          searchPlaceholder="Filter tickets..."
          caption="Customer support tickets"
        />
      )}
    </div>
  );
}
