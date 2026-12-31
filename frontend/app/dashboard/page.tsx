"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { NumberTicker } from "@/components/dashboard/primitives";
import { PageHeader } from "@/components/dashboard/page-header";
import { ErrorState } from "@/components/dashboard/error-state";
import { UrgencyBadge } from "@/components/dashboard/status-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { HoldReasonChart } from "@/components/dashboard/hold-reason-chart";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { useEvals, useReviewQueue, useUsage } from "@/lib/api/queries";
import {
  ageMinutes,
  formatRelativeTime,
  formatWaitingAge,
  humanizeHoldReason,
} from "@/lib/format";

export default function OverviewPage() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const rawRange = params.get("range");
  const range = rawRange === "7" || rawRange === "90" ? Number(rawRange) : 30;
  const start = new Date();
  start.setUTCDate(start.getUTCDate() - (range - 1));
  const usage = useUsage(start.toISOString().slice(0, 10));
  const queue = useReviewQueue();
  const evals = useEvals();
  const latestEval = [...(evals.data?.eval_runs ?? [])].sort(
    (a, b) => Date.parse(b.created_at) - Date.parse(a.created_at),
  )[0];
  const connectors = useQuery({
    queryKey: ["connectors"],
    queryFn: apiClient.listConnectors,
  });
  const unhealthy = (connectors.data?.connectors ?? []).filter(
    (item) =>
      item.enabled &&
      item.health === "unhealthy" &&
      !["rest", "sql"].includes(item.kind),
  );
  const waiting = [...(queue.data?.items ?? [])].sort(
    (a, b) => Date.parse(a.created_at) - Date.parse(b.created_at),
  );
  const oldest = waiting[0];
  const reasons = new Map<string, number>();
  waiting.forEach((item) =>
    new Set(item.gate_reasons ?? []).forEach((reason) =>
      reasons.set(reason, (reasons.get(reason) ?? 0) + 1),
    ),
  );
  const ranked = [...reasons].sort((a, b) => b[1] - a[1]).slice(0, 5);
  function setRange(value: number) {
    const next = new URLSearchParams(params.toString());
    next.set("range", String(value));
    router.replace(`${pathname}?${next}`);
  }
  const stats = [
    {
      label: "Waiting for review",
      value: queue.data ? <NumberTicker value={waiting.length} /> : null,
      detail: oldest
        ? `Oldest waiting ${formatWaitingAge(oldest.created_at)}`
        : "Nothing waiting",
    },
    {
      label: "Tickets",
      value: usage.data ? (
        <NumberTicker value={usage.data.ticket_volume} />
      ) : null,
      detail: `Last ${range} days`,
    },
    {
      label: "Auto-sent",
      value: usage.data ? (
        <NumberTicker value={usage.data.auto_send_rate_pct} suffix="%" />
      ) : null,
      detail: usage.data
        ? `${usage.data.auto_sent_count.toLocaleString()} of ${usage.data.ticket_volume.toLocaleString()} tickets`
        : "",
    },
    {
      label: "Estimated cost",
      value: usage.data ? (
        <NumberTicker
          value={usage.data.estimated_cost_usd}
          prefix="$"
          fractionDigits={4}
        />
      ) : null,
      detail: usage.data
        ? `${usage.data.total_tokens.toLocaleString()} tokens`
        : "",
    },
  ];
  return (
    <div className="space-y-6">
      <PageHeader
        title="Overview"
        description={
          queue.data ? (
            waiting.length ? (
              <>
                <Link
                  className="underline underline-offset-2"
                  href="/dashboard/review"
                >
                  {waiting.length.toLocaleString()}
                </Link>{" "}
                replies are waiting for review. The oldest has waited{" "}
                <Link
                  className="underline underline-offset-2"
                  href={`/dashboard/review?ticket=${encodeURIComponent(oldest.ticket_id)}`}
                >
                  {formatWaitingAge(oldest.created_at)}
                </Link>
                .
              </>
            ) : (
              "Nothing is waiting for review."
            )
          ) : (
            "Review your support activity."
          )
        }
        actions={
          <div className="dashboard-range" aria-label="Date range">
            {[7, 30, 90].map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={range === value}
                onClick={() => setRange(value)}
              >
                {value}d
              </button>
            ))}
          </div>
        }
      />
      {unhealthy.length > 0 && (
        <Alert>
          <AlertTitle>Connector needs attention</AlertTitle>
          <AlertDescription>
            {unhealthy.map((item) => item.name).join(", ")}.{" "}
            <Link href="/dashboard/connectors">Review connections</Link>
          </AlertDescription>
        </Alert>
      )}
      {usage.isError && (
        <ErrorState
          message={usage.error.message}
          onRetry={() => usage.refetch()}
        />
      )}
      {queue.isError && (
        <ErrorState
          message={queue.error.message}
          onRetry={() => queue.refetch()}
        />
      )}
      <section
        className="dashboard-stat-strip"
        aria-label="Overview statistics"
      >
        {stats.map((stat) => (
          <div className="dashboard-stat" key={stat.label}>
            <p>{stat.label}</p>
            {stat.value == null ? (
              <Skeleton className="h-10 w-24" />
            ) : (
              <strong>{stat.value}</strong>
            )}
            <small>{stat.detail}</small>
          </div>
        ))}
      </section>
      <div className="dashboard-overview-grid">
        <section className="dashboard-panel">
          <div className="dashboard-panel-heading">
            <h2>Waiting longest</h2>
            <Link href="/dashboard/review">View all</Link>
          </div>
          {queue.isPending ? (
            <Skeleton className="h-24 w-full" />
          ) : queue.isError ? (
            <p className="text-sm text-muted-foreground">
              Waiting replies are unavailable.
            </p>
          ) : waiting.length === 0 ? (
            <p className="text-sm text-muted-foreground">Nothing is waiting.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="dashboard-overview-table dashboard-compact-list">
                <thead>
                  <tr>
                    <th>Ticket</th>
                    <th>Category</th>
                    <th>Priority</th>
                    <th>Waiting</th>
                  </tr>
                </thead>
                <tbody>
                  {waiting.slice(0, 6).map((item) => (
                    <tr key={item.ticket_id}>
                      <td data-label="Ticket">
                        <Link
                          href={`/dashboard/review?ticket=${encodeURIComponent(item.ticket_id)}`}
                        >
                          {item.subject || item.sender || item.ticket_body}
                        </Link>
                      </td>
                      <td data-label="Category">
                        {item.issues[0]?.category || "Unknown"}
                      </td>
                      <td data-label="Priority">
                        {item.issues[0] && (
                          <UrgencyBadge urgency={item.issues[0].urgency} />
                        )}
                      </td>
                      <td
                        data-label="Waiting"
                        title={new Date(item.created_at).toLocaleString()}
                      >
                        {formatRelativeTime(item.created_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
        <section className="dashboard-panel">
          <div className="dashboard-panel-heading">
            <h2>Why waiting replies were held</h2>
          </div>
          {queue.isPending ? (
            <Skeleton className="h-24 w-full" />
          ) : queue.isError ? (
            <p className="text-sm text-muted-foreground">
              Hold reasons are unavailable.
            </p>
          ) : ranked.length ? (
            <>
              <HoldReasonChart
                reasons={ranked.map(([reason, count]) => ({
                  label: humanizeHoldReason(reason),
                  count,
                }))}
              />
              <ul className="space-y-4">
                {ranked.map(([reason, count]) => (
                  <li key={reason} className="text-sm">
                    <div className="flex justify-between gap-3">
                      <span>{humanizeHoldReason(reason)}</span>
                      <span className="tabular-nums">{count}</span>
                    </div>
                    <div className="dashboard-reason-track">
                      <div
                        style={{ width: `${(count / waiting.length) * 100}%` }}
                      />
                    </div>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="text-sm text-muted-foreground">
              No hold reasons are available for waiting replies.
            </p>
          )}
        </section>
        <section className="dashboard-panel dashboard-notes">
          <div className="dashboard-panel-heading">
            <h2>Notes</h2>
          </div>
          {(oldest && ageMinutes(oldest.created_at) > 3 * 24 * 60) ||
          (ranked[0] && ranked[0][1] / waiting.length > 0.4) ||
          (latestEval && !latestEval.passed) ? (
            <div className="space-y-4">
              {oldest && ageMinutes(oldest.created_at) > 3 * 24 * 60 && (
                <p className="dashboard-callout">
                  The oldest waiting reply is more than 3 days old.
                </p>
              )}
              {ranked[0] && ranked[0][1] / waiting.length > 0.4 && (
                <p className="dashboard-callout">
                  {humanizeHoldReason(ranked[0][0])} appears on {ranked[0][1]}{" "}
                  of {waiting.length} waiting replies.
                </p>
              )}
              {latestEval && !latestEval.passed && (
                <p className="dashboard-callout">
                  The latest eval was blocked.{" "}
                  <Link href="/dashboard/evals" className="underline">
                    View evals
                  </Link>
                </p>
              )}
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">
              {queue.isPending || evals.isPending
                ? "Checking for notes..."
                : queue.isError || evals.isError
                  ? "Some notes are unavailable."
                  : "Nothing needs attention."}
            </p>
          )}
        </section>
      </div>
    </div>
  );
}
