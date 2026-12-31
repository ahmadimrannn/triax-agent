"use client";
import { useMemo, useState } from "react";
import { Inbox } from "lucide-react";
import { EmptyState } from "@/components/dashboard/empty-state";
import { ErrorState } from "@/components/dashboard/error-state";
import type { ColumnDef } from "@tanstack/react-table";
import { Topbar } from "@/components/dashboard/topbar";
import { DataTable } from "@/components/dashboard/data-table";
import { PageHeader } from "@/components/dashboard/page-header";
import {
  BulkBar,
  Callout,
  CopyButton,
  DeltaText,
  FilterBar,
  Inspector,
  Sparkline,
  StatCell,
  StatStrip,
} from "@/components/dashboard/primitives";
import {
  TicketStatusBadge,
  UrgencyBadge,
} from "@/components/dashboard/status-badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

type Sample = { id: string; subject: string; priority: string; status: string };
const rows: Sample[] = [
  {
    id: "example-1",
    subject: "Question about an order",
    priority: "high",
    status: "human_review",
  },
  {
    id: "example-2",
    subject: "Billing question",
    priority: "medium",
    status: "sent",
  },
  {
    id: "example-3",
    subject: "Account access",
    priority: "low",
    status: "failed",
  },
];
export function DesignPreview() {
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [open, setOpen] = useState(false);
  const columns = useMemo<ColumnDef<Sample>[]>(
    () => [
      {
        id: "select",
        header: "Select",
        enableSorting: false,
        cell: ({ row }) => (
          <input
            type="checkbox"
            aria-label={`Select ${row.original.subject}`}
            checked={selected.includes(row.original.id)}
            onChange={(event) =>
              setSelected((current) =>
                event.target.checked
                  ? [...current, row.original.id]
                  : current.filter((id) => id !== row.original.id),
              )
            }
          />
        ),
      },
      { accessorKey: "subject", header: "Ticket" },
      {
        accessorKey: "priority",
        header: "Priority",
        cell: ({ row }) => <UrgencyBadge urgency={row.original.priority} />,
      },
      {
        accessorKey: "status",
        header: "Status",
        cell: ({ row }) => <TicketStatusBadge status={row.original.status} />,
      },
    ],
    [selected],
  );
  return (
    <div className="dashboard-shell">
      <Topbar userEmail="preview@example.com" />
      <main id="main-content" className="dashboard-main">
        <div className="dashboard-content space-y-6">
          <PageHeader
            title="Dashboard design"
            description="Development component preview with example data."
            actions={
              <Button onClick={() => setOpen(true)}>
                Open command preview
              </Button>
            }
          />
          <StatStrip>
            <StatCell
              label="Waiting for review"
              value="12"
              detail="Oldest waiting 2 days"
            />
            <StatCell label="Tickets" value="321" detail="Example data" />
            <StatCell label="Auto-sent" value="42%" detail="Example data" />
            <StatCell
              label="Estimated cost"
              value="$2.14"
              detail="Example data"
            />
          </StatStrip>
          <section className="dashboard-panel space-y-4">
            <h2>Statuses and priority</h2>
            <div className="flex flex-wrap gap-4">
              {[
                "human_review",
                "sent",
                "failed",
                "processing",
                "needs_human_reply",
              ].map((status) => (
                <TicketStatusBadge key={status} status={status} />
              ))}
            </div>
            <div className="flex gap-4">
              {["high", "medium", "low"].map((urgency) => (
                <UrgencyBadge key={urgency} urgency={urgency} />
              ))}
            </div>
            <Callout>Example callout</Callout>
            <CopyButton value="example-id" label="Copy example ID" />
          </section>
          <FilterBar
            value={filter}
            onChange={setFilter}
            placeholder="Search example data"
          >
            <Button variant="outline">Filter</Button>
          </FilterBar>
          <div className="dashboard-overview-grid">
            <section className="dashboard-panel">
              <h2>Example trend</h2>
              <Sparkline label="Example values" values={[2, 4, 3, 7, 6]} />
              <DeltaText value={12.5} period="30 days" />
            </section>
            <Inspector title="Sources">
              <p className="text-sm text-muted-foreground">
                Example source text.
              </p>
            </Inspector>
          </div>
          <DataTable
            columns={columns}
            data={rows}
            caption="Example tickets"
            searchPlaceholder="Search example tickets"
          />
          <div className="dashboard-overview-grid">
            <EmptyState
              icon={Inbox}
              title="Nothing is waiting"
              description="The example queue is clear."
              action={<Button variant="outline">View tickets</Button>}
            />
            <ErrorState message="Example error message." onRetry={() => {}} />
          </div>
          <BulkBar count={selected.length} onClear={() => setSelected([])}>
            <span>Example selection</span>
          </BulkBar>
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Command preview</DialogTitle>
              </DialogHeader>
              <p>Go to Overview, Review, Tickets, or Knowledge.</p>
            </DialogContent>
          </Dialog>
        </div>
      </main>
    </div>
  );
}
