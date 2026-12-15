"use client";

import { useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { CheckCircle2, XCircle } from "lucide-react";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState } from "@/components/dashboard/empty-state";
import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import { Badge } from "@/components/ui/badge";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useEvals } from "@/lib/api/queries";
import type { EvalRun } from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";

export default function EvalsPage() {
  const evals = useEvals();
  const [selectedRun, setSelectedRun] = useState<EvalRun | null>(null);

  const columns = useMemo<ColumnDef<EvalRun>[]>(
    () => [
      {
        accessorKey: "trigger_type",
        header: "Trigger",
        cell: ({ row }) => (
          <span className="font-medium capitalize">{row.original.trigger_type.replace(/_/g, " ")}</span>
        ),
      },
      {
        accessorKey: "passed",
        header: "Result",
        cell: ({ row }) =>
          row.original.passed ? (
            <Badge className="gap-1 border-status-success/30 bg-status-success/15 text-status-success">
              <CheckCircle2 className="size-3" aria-hidden="true" />
              Passed
            </Badge>
          ) : (
            <Badge variant="destructive" className="gap-1">
              <XCircle className="size-3" aria-hidden="true" />
              Blocked
            </Badge>
          ),
      },
      {
        accessorKey: "candidate_correct",
        header: "Correct",
        cell: ({ row }) => <span className="tabular-nums">{row.original.candidate_correct}</span>,
      },
      {
        accessorKey: "candidate_partial",
        header: "Partial",
        cell: ({ row }) => <span className="tabular-nums">{row.original.candidate_partial}</span>,
      },
      {
        accessorKey: "candidate_wrong",
        header: "Wrong",
        cell: ({ row }) => <span className="tabular-nums">{row.original.candidate_wrong}</span>,
      },
      {
        accessorKey: "created_at",
        header: "Run at",
        cell: ({ row }) => (
          <span className="text-xs text-muted-foreground">{formatDateTime(row.original.created_at)}</span>
        ),
      },
    ],
    []
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Regression Evals"
        description="Automated quality checks triggered before threshold or knowledge base changes take effect."
      />

      {evals.isError && <ErrorState message={evals.error.message} onRetry={() => evals.refetch()} />}

      {evals.isPending ? (
        <Skeleton className="h-72 rounded-xl" />
      ) : !evals.data?.eval_runs?.length ? (
        <EmptyState
          icon={CheckCircle2}
          title="No eval runs yet"
          description="Save automation rules or update a knowledge base document to trigger a regression check."
        />
      ) : (
        <DataTable
          columns={columns}
          data={evals.data.eval_runs}
          searchPlaceholder="Filter eval runs..."
          caption="Regression eval runs"
          onRowClick={(run) => setSelectedRun(run)}
        />
      )}

      <Sheet open={Boolean(selectedRun)} onOpenChange={(o) => !o && setSelectedRun(null)}>
        <SheetContent>
          <SheetHeader>
            <SheetTitle>Eval run details</SheetTitle>
            <SheetDescription>
              {selectedRun ? formatDateTime(selectedRun.created_at) : ""}
            </SheetDescription>
          </SheetHeader>
          {selectedRun && (
            <div className="mt-6 space-y-4 text-sm">
              <div className="grid grid-cols-3 gap-2 rounded-lg border p-3 text-center">
                <div>
                  <div className="text-xs text-muted-foreground">Correct</div>
                  <div className="text-lg font-semibold tabular-nums">
                    {selectedRun.candidate_correct}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted-foreground">Partial</div>
                  <div className="text-lg font-semibold tabular-nums">
                    {selectedRun.candidate_partial}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted-foreground">Wrong</div>
                  <div className="text-lg font-semibold tabular-nums">
                    {selectedRun.candidate_wrong}
                  </div>
                </div>
              </div>

              <div>
                <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                  Candidate config
                </h3>
                <pre className="overflow-x-auto rounded-lg border bg-muted/40 p-3 font-mono text-xs">
                  {JSON.stringify(selectedRun.candidate_config, null, 2)}
                </pre>
              </div>
            </div>
          )}
        </SheetContent>
      </Sheet>
    </div>
  );
}
