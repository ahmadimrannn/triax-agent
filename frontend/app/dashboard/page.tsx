"use client";

import Link from "next/link";
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  Coins,
  FlaskConical,
  Inbox,
  ShieldAlert,
  Ticket,
} from "lucide-react";
import { EmptyState } from "@/components/dashboard/empty-state";
import { ErrorState } from "@/components/dashboard/error-state";
import { KpiCard } from "@/components/dashboard/kpi-card";
import { PageHeader } from "@/components/dashboard/page-header";
import { UrgencyBadge } from "@/components/dashboard/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { useReviewQueue, useUsage } from "@/lib/api/queries";
import { formatCurrency, formatRelativeTime } from "@/lib/format";

export default function OverviewPage() {
  const usage = useUsage();
  const queue = useReviewQueue();
  const connectors = useQuery({ queryKey: ["connectors"], queryFn: apiClient.listConnectors });
  const unhealthy = (connectors.data?.connectors || []).filter((item) => item.enabled && item.health === "unhealthy" && !["rest", "sql"].includes(item.kind));

  const pendingItems = queue.data?.items ?? [];
  const topAttention = [...pendingItems]
    .sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime())
    .slice(0, 5);

  const oldestAge = topAttention[0] ? formatRelativeTime(topAttention[0].created_at) : "None";
  const waitingCount = usage.data?.pending_review_count ?? (queue.data ? pendingItems.length : undefined);
  const failedCount = usage.data?.failed_count;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Overview"
        description="Live support automation health, pending approvals, and token spend."
        actions={
          <>
            <Button variant="outline" render={<Link href="/dashboard/playground" />} className="gap-1.5">
              <FlaskConical className="size-4" aria-hidden="true" />
              Test a ticket
            </Button>
            <Button render={<Link href="/dashboard/review" />} className="gap-1.5">
              <Inbox className="size-4" aria-hidden="true" />
              Open Review Queue
            </Button>
          </>
        }
      />

      {unhealthy.length > 0 && <div role="alert" className="rounded-lg border p-3 text-sm">Connector needs attention: {unhealthy.map((item) => item.name).join(", ")}. <Link className="underline" href="/dashboard/connectors">Review connections</Link></div>}

      {usage.isError && (
        <ErrorState
          message={usage.error.message}
          onRetry={() => usage.refetch()}
        />
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Tickets this period"
          value={usage.data?.ticket_volume ?? "—"}
          numeric
          icon={Ticket}
          loading={usage.isPending}
          helper={usage.data ? `${usage.data.auto_sent_count} auto-sent` : "Data unavailable"}
        />
        <KpiCard
          label="Auto-send rate"
          value={usage.data ? `${usage.data.auto_send_rate_pct}%` : "—"}
          icon={CheckCircle2}
          loading={usage.isPending}
          helper={usage.data ? `${usage.data.human_review_count} held for review` : "Data unavailable"}
        />
        <KpiCard
          label="Waiting for review"
          value={waitingCount ?? "—"}
          numeric
          icon={ShieldAlert}
          loading={queue.isPending && usage.isPending}
          helper={
            waitingCount === undefined ? "Data unavailable" : (failedCount ?? 0) > 0
              ? `${failedCount} failed · ${waitingCount > 0 ? `Oldest: ${oldestAge}` : "All caught up"}`
              : waitingCount > 0
                ? `Oldest: ${oldestAge}`
                : "All caught up"
          }
        />
        <KpiCard
          label="Estimated cost"
          value={usage.data ? formatCurrency(usage.data.estimated_cost_usd) : "—"}
          icon={Coins}
          loading={usage.isPending}
          helper={usage.data ? `${usage.data.total_tokens.toLocaleString()} tokens` : "Data unavailable"}
        />
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex flex-row items-center justify-between">
            <div>
              <CardTitle>Needs attention</CardTitle>
              <CardDescription>Oldest held drafts waiting for human approval.</CardDescription>
            </div>
            <Button variant="ghost" size="sm" render={<Link href="/dashboard/review" />} className="gap-1">
              View all
              <ArrowRight className="size-3.5" aria-hidden="true" />
            </Button>
          </CardHeader>
          <CardContent>
            {queue.isPending ? (
              <div className="space-y-3">
                <Skeleton className="h-14 w-full rounded-lg" />
                <Skeleton className="h-14 w-full rounded-lg" />
                <Skeleton className="h-14 w-full rounded-lg" />
              </div>
            ) : queue.isError ? (
              <ErrorState message={queue.error.message} onRetry={() => queue.refetch()} />
            ) : topAttention.length === 0 ? (
              <EmptyState
                icon={CheckCircle2}
                title="Inbox zero"
                description="Nothing is waiting for human review right now."
              />
            ) : (
              <div className="divide-y">
                {topAttention.map((item) => {
                  const topIssue = item.issues[0];
                  return (
                    <Link
                      key={item.ticket_id}
                      href={`/dashboard/review?ticket=${item.ticket_id}`}
                      className="flex items-center justify-between gap-4 py-3 transition-colors hover:bg-muted/40 px-2 rounded-md"
                    >
                      <div className="min-w-0 space-y-1">
                        <div className="flex items-center gap-2">
                          {topIssue && <UrgencyBadge urgency={topIssue.urgency} />}
                          {topIssue && (
                            <Badge variant="outline" className="capitalize">
                              {topIssue.category}
                            </Badge>
                          )}
                          <Badge variant="secondary" className="tabular-nums">
                            {item.decided_count}/{item.total_issues}
                          </Badge>
                          <span className="text-xs text-muted-foreground">
                            {formatRelativeTime(item.created_at)}
                          </span>
                        </div>
                        <p className="truncate text-sm text-foreground">{item.ticket_body}</p>
                      </div>
                      <ArrowRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                    </Link>
                  );
                })}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Quick actions</CardTitle>
            <CardDescription>Common tasks for your support workspace.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            <Button
              variant="outline"
              className="w-full justify-start gap-2"
              render={<Link href="/dashboard/knowledge" />}
            >
              <BookOpen className="size-4 text-primary" aria-hidden="true" />
              Upload knowledge base doc
            </Button>
            <Button
              variant="outline"
              className="w-full justify-start gap-2"
              render={<Link href="/dashboard/playground" />}
            >
              <FlaskConical className="size-4 text-primary" aria-hidden="true" />
              Test ticket in Playground
            </Button>
            <Button
              variant="outline"
              className="w-full justify-start gap-2"
              render={<Link href="/dashboard/automation" />}
            >
              <ShieldAlert className="size-4 text-primary" aria-hidden="true" />
              Adjust confidence thresholds
            </Button>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
