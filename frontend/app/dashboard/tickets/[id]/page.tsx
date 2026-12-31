"use client";

import Link from "next/link";
import { useState } from "react";
import { useParams } from "next/navigation";
import { Coins } from "lucide-react";
import { ErrorState } from "@/components/dashboard/error-state";
import { AgeLabel, CopyButton } from "@/components/dashboard/primitives";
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
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { PlatformMark } from "@/components/ui/platform-mark";
import { useTicketDetail } from "@/lib/api/queries";
import { apiClient } from "@/lib/api/client";
import { formatDateTime, formatNumber } from "@/lib/format";

export default function TicketDetailPage() {
  const params = useParams<{ id: string }>();
  const ticketId = params?.id ?? "";
  const detail = useTicketDetail(ticketId);
  const [handling, setHandling] = useState(false);
  const [handleError, setHandleError] = useState("");
  const ticket = detail.data?.ticket;
  const safety = ticket?.intake_safety;
  const reasons = [
    ...new Set([...(safety?.reasons ?? []), ...(safety?.send_reasons ?? [])]),
  ];
  const canMarkHandled =
    (ticket?.status === "needs_human_reply" ||
      ticket?.status === "send_failed") &&
    (safety?.disposition === "manual_review" || !!safety?.send_reasons?.length);

  async function markHandled() {
    setHandling(true);
    setHandleError("");
    try {
      await apiClient.markTicketHandled(ticketId);
      await detail.refetch();
    } catch (error) {
      setHandleError(
        error instanceof Error
          ? error.message
          : "Could not mark this ticket as handled.",
      );
    } finally {
      setHandling(false);
    }
  }

  const totalTokens = (detail.data?.token_usage ?? []).reduce(
    (acc, row) => acc + row.total_tokens,
    0,
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title={ticket?.subject || "Ticket detail"}
        description={ticketId ? `Ticket ${ticketId}` : undefined}
        actions={
          <div className="flex items-center gap-2">
            {ticketId && <CopyButton value={ticketId} label="Copy ticket ID" />}
            <Button
              variant="outline"
              size="sm"
              render={<Link href="/dashboard/tickets" />}
              className="gap-1.5"
            >
              Back to tickets
            </Button>
          </div>
        }
      />

      {detail.isError && (
        <ErrorState
          message={detail.error.message}
          onRetry={() => detail.refetch()}
        />
      )}

      {detail.isPending ? (
        <Skeleton className="h-96 rounded-xl" />
      ) : detail.data ? (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="space-y-6 lg:col-span-2">
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center gap-2">
                  <UrgencyBadge urgency={detail.data.ticket.urgency} />
                  <Badge variant="outline" className="capitalize">
                    {detail.data.ticket.category}
                  </Badge>
                  <TicketStatusBadge status={detail.data.ticket.status} />
                  {ticket?.source && (
                    <Badge variant="outline" className="gap-1.5 capitalize">
                      <PlatformMark provider={ticket.source} size={14} />
                      {ticket.source}
                    </Badge>
                  )}
                  <Badge variant="outline" className="capitalize">
                    {ticket?.identity_level ?? "unverified"}
                  </Badge>
                  {ticket?.turn_status === "waiting_on_customer" && (
                    <Badge variant="secondary">Waiting on customer</Badge>
                  )}
                  <span className="ml-auto text-xs text-muted-foreground">
                    <AgeLabel date={detail.data.ticket.created_at} />
                  </span>
                </div>
                <CardTitle className="pt-2 text-base">Conversation</CardTitle>
              </CardHeader>
              <CardContent>
                {ticket?.connector_hold_reason && (
                  <p
                    role="alert"
                    className="mb-4 rounded-lg border p-3 text-sm"
                  >
                    {ticket.connector_hold_reason}
                  </p>
                )}
                {reasons.length > 0 && (
                  <div className="mb-4 space-y-2 rounded-lg border p-3 text-sm">
                    <p className="font-medium">Safety reasons</p>
                    <div className="flex flex-wrap gap-2">
                      {reasons.map((reason) => (
                        <Badge
                          key={reason}
                          variant="outline"
                          className="capitalize"
                        >
                          {reason.replaceAll("_", " ")}
                        </Badge>
                      ))}
                    </div>
                    {safety?.excerpt && <p>Excerpt: {safety.excerpt}</p>}
                    {safety?.retry_at && (
                      <p>
                        Estimated admission capacity returns{" "}
                        {formatDateTime(safety.retry_at)}. This ticket requires
                        manual handling.
                      </p>
                    )}
                    {safety?.send_retry_at && (
                      <p>
                        Conversation send capacity resets{" "}
                        {formatDateTime(safety.send_retry_at)}.
                      </p>
                    )}
                    {safety?.original_truncated && (
                      <p>
                        Stored message was truncated. Check the original channel
                        for the rest.
                      </p>
                    )}
                    {ticket?.external_id && (
                      <p className="break-all text-muted-foreground">
                        Source reference: {ticket.external_id}
                      </p>
                    )}
                    {canMarkHandled && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={markHandled}
                        disabled={handling}
                      >
                        Mark handled
                      </Button>
                    )}
                    {handleError && <p role="alert">{handleError}</p>}
                  </div>
                )}
                {ticket?.previous_ticket_id && (
                  <Link
                    className="mb-3 inline-block text-sm underline"
                    href={`/dashboard/tickets/${ticket.previous_ticket_id}`}
                  >
                    Previous ticket
                  </Link>
                )}
                {ticket?.identity_reason && (
                  <p className="mb-2 text-sm text-muted-foreground">
                    Identity: {ticket.identity_reason}
                  </p>
                )}
                {ticket?.customer_id && (
                  <Link
                    className="mb-3 inline-block text-sm underline"
                    href={`/dashboard/customers/${ticket.customer_id}`}
                  >
                    View customer
                  </Link>
                )}
                <TicketThread
                  key={ticketId}
                  ticketId={ticketId}
                  page={detail.data.transcript}
                  fallback={detail.data.ticket.body}
                  deliveries={detail.data.unconfirmed_deliveries}
                  refresh={() => {
                    void detail.refetch();
                  }}
                />
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">
                  Drafts & proposals ({detail.data.proposals.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                {detail.data.proposals.map((p) => (
                  <div
                    key={p.proposal_id}
                    className="space-y-2 rounded-lg border p-4"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Badge variant="outline">Issue #{p.issue_id}</Badge>
                        {p.intent && (
                          <Badge variant="outline" className="capitalize">
                            {p.intent.replaceAll("_", " ")}
                          </Badge>
                        )}
                        <GroundingBadge status={p.grounding_status} />
                      </div>
                      <TicketStatusBadge status={p.status} />
                    </div>
                    {p.reviewer_note && (
                      <div className="rounded-md border border-status-warning/40 bg-status-warning/15 p-2.5 text-xs text-foreground">
                        <div className="mb-1 font-medium text-status-warning">
                          Reviewer note: {p.reviewer_note.reason_code || "note"}
                        </div>
                        {p.reviewer_note.suggested_action && (
                          <p>{p.reviewer_note.suggested_action}</p>
                        )}
                      </div>
                    )}
                    <p className="text-sm leading-relaxed whitespace-pre-wrap">
                      {p.draft_text?.trim() || "Draft pending."}
                    </p>
                    {p.decided_by && (
                      <p className="text-xs text-muted-foreground">
                        Decided by {p.decided_by} ·{" "}
                        {formatDateTime(p.decided_at)}
                      </p>
                    )}
                  </div>
                ))}
              </CardContent>
            </Card>
          </div>

          <div className="space-y-6">
            {ticket?.order_snapshot?.length ? (
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Order facts used</CardTitle>
                </CardHeader>
                <CardContent className="space-y-3 text-sm">
                  {ticket.order_snapshot.map((order, index) => (
                    <div
                      key={`${order.order_id}-${index}`}
                      className="rounded-md border p-2"
                    >
                      <p>
                        Order: {order.order_id} · {order.placed_at}
                      </p>
                      <p>
                        Total: {order.currency} {order.totals}
                      </p>
                      <p>
                        Payment: {order.payment_status} · Refund:{" "}
                        {order.refund_status}
                      </p>
                      <p>Fulfilment: {order.fulfilment_status}</p>
                      {Array.isArray(order.items) &&
                        order.items.map((item, itemIndex) => (
                          <p key={itemIndex}>
                            {item.name} · {item.quantity} × {item.unit_price}
                          </p>
                        ))}
                      {order.shipments.map((shipment, shipmentIndex) => (
                        <p key={shipmentIndex}>
                          {shipment.carrier} {shipment.tracking_number} ·{" "}
                          {shipment.status} · ETA {shipment.estimated_arrival}
                          {shipment.tracking_stale
                            ? ` · cached ${shipment.tracking_age_seconds} seconds ago`
                            : ""}
                          {shipment.late === true ? " · late" : ""}
                        </p>
                      ))}
                    </div>
                  ))}
                </CardContent>
              </Card>
            ) : null}
            {ticket?.crm_context && (
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">CRM context</CardTitle>
                </CardHeader>
                <CardContent className="space-y-1 text-sm">
                  {ticket.crm_context.status && (
                    <p>
                      {ticket.crm_context.status === "not_in_crm"
                        ? "Not in CRM"
                        : ticket.crm_context.status.replaceAll("_", " ")}
                    </p>
                  )}
                  <p>Lifecycle: {ticket.crm_context.lifecycle || "unknown"}</p>
                  <p>Plan: {ticket.crm_context.plan || "unknown"}</p>
                  <p>VIP: {ticket.crm_context.vip_status || "unknown"}</p>
                  <p>Company: {ticket.crm_context.company || "unknown"}</p>
                  <p>Owner: {ticket.crm_context.owner || "unknown"}</p>
                  <p>
                    Last activity:{" "}
                    {ticket.crm_context.last_activity || "unknown"}
                  </p>
                  {ticket.crm_context.open_deals?.map((deal, index) => (
                    <p key={index}>
                      Deal: {deal.name} · {deal.amount} · {deal.stage}
                    </p>
                  ))}
                </CardContent>
              </Card>
            )}
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Timeline</CardTitle>
                <CardDescription>Audit trail for this ticket.</CardDescription>
              </CardHeader>
              <CardContent>
                <ol className="dashboard-timeline text-sm">
                  {[
                    {
                      id: `received-${ticketId}`,
                      at: detail.data.ticket.created_at,
                      label: `Received via ${detail.data.ticket.source || "API"}`,
                    },
                    ...detail.data.proposals
                      .filter((proposal) => proposal.decided_at)
                      .map((proposal) => ({
                        id: proposal.proposal_id,
                        at: proposal.decided_at!,
                        label: `Issue ${proposal.issue_id}: ${proposal.status.replaceAll("_", " ")}`,
                      })),
                    ...detail.data.outbound_log.map((entry) => ({
                      id: entry.id,
                      at: entry.sent_at,
                      label: `Reply sent via ${entry.source}`,
                    })),
                  ]
                    .sort((a, b) => Date.parse(a.at) - Date.parse(b.at))
                    .map((event) => (
                      <li key={event.id}>
                        <span
                          className="dashboard-timeline-dot"
                          aria-hidden="true"
                        />
                        <span>{event.label}</span>
                        <time
                          dateTime={event.at}
                          className="block font-mono text-xs text-muted-foreground"
                        >
                          {new Date(event.at).toLocaleString()}
                        </time>
                      </li>
                    ))}
                </ol>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <Coins
                    className="size-4 text-muted-foreground"
                    aria-hidden="true"
                  />
                  Token usage
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                <div className="flex justify-between font-medium">
                  <span>Total tokens</span>
                  <span className="tabular-nums">
                    {formatNumber(totalTokens)}
                  </span>
                </div>
                <div className="divide-y border-t pt-2">
                  {detail.data.token_usage.map((t, idx) => (
                    <div
                      key={idx}
                      className="flex justify-between py-1.5 text-muted-foreground"
                    >
                      <span>{t.node_name}</span>
                      <span className="tabular-nums">
                        {formatNumber(t.total_tokens)}
                      </span>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          </div>
        </div>
      ) : null}
    </div>
  );
}
