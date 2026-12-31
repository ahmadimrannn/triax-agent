"use client";

import { useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import {
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CheckCircle2 } from "lucide-react";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState } from "@/components/dashboard/empty-state";
import { ErrorState } from "@/components/dashboard/error-state";
import { useReducedMotion } from "@/components/dashboard/use-reduced-motion";
import { PageHeader } from "@/components/dashboard/page-header";
import { TicketStatusBadge } from "@/components/dashboard/status-badge";
import { StatCell, StatStrip } from "@/components/dashboard/primitives";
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
  const reducedMotion = useReducedMotion();
  const [selectedRun, setSelectedRun] = useState<EvalRun | null>(null);

  const columns = useMemo<ColumnDef<EvalRun>[]>(
    () => [
      {
        accessorKey: "trigger_type",
        header: "Trigger",
        cell: ({ row }) => (
          <button
            type="button"
            className="capitalize hover:underline"
            onClick={() => setSelectedRun(row.original)}
          >
            {row.original.trigger_type.replace(/_/g, " ")}
          </button>
        ),
      },
      {
        accessorKey: "passed",
        header: "Result",
        cell: ({ row }) => (
          <TicketStatusBadge
            status={row.original.passed ? "Passed" : "Failed"}
          />
        ),
      },
      {
        accessorKey: "candidate_correct",
        header: "Correct",
        cell: ({ row }) => (
          <span className="tabular-nums">{row.original.candidate_correct}</span>
        ),
      },
      {
        accessorKey: "candidate_partial",
        header: "Partial",
        cell: ({ row }) => (
          <span className="tabular-nums">{row.original.candidate_partial}</span>
        ),
      },
      {
        accessorKey: "candidate_wrong",
        header: "Wrong",
        cell: ({ row }) => (
          <span className="tabular-nums">{row.original.candidate_wrong}</span>
        ),
      },
      {
        accessorKey: "created_at",
        header: "Run at",
        cell: ({ row }) => (
          <span className="text-xs text-muted-foreground">
            {formatDateTime(row.original.created_at)}
          </span>
        ),
      },
    ],
    [],
  );

  const runs = [...(evals.data?.eval_runs ?? [])].sort(
    (a, b) => Date.parse(b.created_at) - Date.parse(a.created_at),
  );
  const trend = [...runs].reverse().map((run) => {
    const total =
      run.candidate_correct + run.candidate_partial + run.candidate_wrong;
    return {
      date: new Date(run.created_at).toLocaleDateString(),
      correct: run.candidate_correct,
      total,
      score: total ? (run.candidate_correct / total) * 100 : null,
    };
  });
  const score = (run: EvalRun | undefined) =>
    run
      ? `${run.candidate_correct} of ${run.candidate_correct + run.candidate_partial + run.candidate_wrong}`
      : "Not available";
  return (
    <div className="space-y-6">
      <PageHeader
        title="Evals"
        description="Automated quality checks triggered before threshold or knowledge base changes take effect."
      />

      {evals.isError && (
        <ErrorState
          message={evals.error.message}
          onRetry={() => evals.refetch()}
        />
      )}
      {runs.length > 0 && (
        <StatStrip>
          <StatCell
            label="Latest score"
            value={score(runs[0])}
            detail="Correct results"
          />
          <StatCell
            label="Previous score"
            value={score(runs[1])}
            detail="Correct results"
          />
          <StatCell
            label="Dataset size"
            value={
              runs[0].candidate_correct +
              runs[0].candidate_partial +
              runs[0].candidate_wrong
            }
          />
          <StatCell
            label="Latest result"
            value={runs[0].passed ? "Passed" : "Blocked"}
          />
        </StatStrip>
      )}
      {trend.length > 1 && (
        <section className="dashboard-panel">
          <div className="dashboard-panel-heading">
            <h2>Score trend</h2>
          </div>
          <p className="mb-4 text-sm text-muted-foreground">
            Correct results as a share of each run. Exact counts are in the run
            history below.
          </p>
          <div
            className="h-64"
            role="img"
            aria-label={`Score trend for ${trend.length} evaluation runs. The run history below contains the counts.`}
          >
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={trend}>
                <XAxis dataKey="date" fontSize={12} />
                <YAxis domain={[0, 100]} fontSize={12} />
                <Tooltip
                  formatter={(value) =>
                    typeof value === "number"
                      ? `${value.toLocaleString(undefined, { maximumFractionDigits: 2 })}%`
                      : "Not available"
                  }
                />
                <Line
                  dataKey="score"
                  name="Correct"
                  stroke="var(--foreground)"
                  strokeWidth={2}
                  dot={false}
                  connectNulls={false}
                  isAnimationActive={!reducedMotion}
                  animationDuration={500}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </section>
      )}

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
        />
      )}

      <Sheet
        open={Boolean(selectedRun)}
        onOpenChange={(o) => !o && setSelectedRun(null)}
      >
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
                  <div className="text-lg font-medium tabular-nums">
                    {selectedRun.candidate_correct}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted-foreground">Partial</div>
                  <div className="text-lg font-medium tabular-nums">
                    {selectedRun.candidate_partial}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted-foreground">Wrong</div>
                  <div className="text-lg font-medium tabular-nums">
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
