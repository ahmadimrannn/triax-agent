"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import type { ColumnDef } from "@tanstack/react-table";
import { Ticket } from "lucide-react";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState } from "@/components/dashboard/empty-state";
import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import { TicketStatusBadge, UrgencyBadge } from "@/components/dashboard/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { PlatformMark } from "@/components/ui/platform-mark";
import { useTickets } from "@/lib/api/queries";
import type { TicketSummary } from "@/lib/api/types";
import { formatRelativeTime } from "@/lib/format";

export default function TicketsPage() {
  const router = useRouter();
  const [statusFilter, setStatusFilter] = useState<string | undefined>(undefined);
  const tickets = useTickets(100, statusFilter);

  const columns = useMemo<ColumnDef<TicketSummary>[]>(
    () => [
      {
        accessorKey: "body",
        header: "Ticket",
        cell: ({ row }) => (
          <div className="max-w-md"><p className="truncate font-medium text-foreground">{row.original.subject || "Untitled conversation"}</p><p className="mt-1 truncate text-xs text-muted-foreground">{row.original.body}</p></div>
        ),
      },
      {
        accessorKey: "category",
        header: "Category",
        cell: ({ row }) => (
          <Badge variant="outline" className="capitalize">
            {row.original.category}
          </Badge>
        ),
      },
      {
        accessorKey: "urgency",
        header: "Urgency",
        cell: ({ row }) => <UrgencyBadge urgency={row.original.urgency} />,
      },
      {
        accessorKey: "status",
        header: "Status",
        cell: ({ row }) => <TicketStatusBadge status={row.original.status} />,
      },
      {
        accessorKey: "source",
        header: "Channel",
        cell: ({ row }) => (
          <span className="inline-flex items-center gap-2 text-xs capitalize text-muted-foreground">
            <PlatformMark provider={row.original.source || "api"} size={16} />
            {row.original.source || "api"}
          </span>
        ),
      },
      {
        accessorKey: "created_at",
        header: "Created",
        cell: ({ row }) => (
          <span className="text-xs text-muted-foreground tabular-nums">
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
          onRowClick={(row) => router.push(`/dashboard/tickets/${row.id}`)}
        />
      )}
    </div>
  );
}
