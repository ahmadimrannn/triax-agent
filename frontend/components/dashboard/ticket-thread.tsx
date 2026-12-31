"use client";

import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/lib/api/client";
import type {
  ConversationPage,
  DeliveryEvidence,
  UnconfirmedDelivery,
} from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";

export function TicketThread({
  ticketId,
  page,
  fallback,
  deliveries = [],
  refresh,
}: {
  ticketId: string;
  page?: ConversationPage;
  fallback: string;
  deliveries?: UnconfirmedDelivery[];
  refresh: () => void;
}) {
  const [earlier, setEarlier] = useState<ConversationPage>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const before = earlier ? earlier.next_before : page?.next_before;
  const messages = [...(earlier?.messages ?? []), ...(page?.messages ?? [])];

  async function loadEarlier(cursor: string) {
    setBusy(true);
    setError("");
    try {
      const next = await apiClient.getEarlierMessages(ticketId, cursor);
      setEarlier((last) => ({
        ...next,
        messages: [...next.messages, ...(last?.messages ?? [])],
      }));
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Could not load earlier messages.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Conversation transcript" className="space-y-3">
      {before && (
        <Button
          variant="outline"
          size="sm"
          disabled={busy}
          onClick={() => loadEarlier(before)}
        >
          Load earlier messages
        </Button>
      )}
      {error && (
        <p role="alert" className="text-sm">
          {error}
        </p>
      )}
      {!messages.length && (
        <p className="whitespace-pre-wrap break-words rounded-lg border p-3 text-sm">
          {fallback}
        </p>
      )}
      {messages.length > 0 && (
        <ol className="space-y-3">
          {messages.map((message) => (
            <li
              key={message.id}
              className="space-y-2 rounded-lg border bg-muted/25 p-3 text-sm"
            >
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <Badge variant="outline" className="capitalize">
                  {message.sender_role}
                </Badge>
                <span className="min-w-0 break-all font-medium">
                  {message.sender ?? "Unknown sender"}
                </span>
                <span className="text-muted-foreground">
                  {message.direction === "outbound" ? "Outgoing" : "Incoming"}
                </span>
                <time
                  className="ml-auto text-xs text-muted-foreground"
                  dateTime={message.provider_timestamp ?? message.recorded_at}
                >
                  {message.provider_timestamp ? "" : "Recorded "}
                  {formatDateTime(
                    message.provider_timestamp ?? message.recorded_at,
                  )}
                </time>
              </div>
              <p className="break-words text-muted-foreground">
                {message.subject || "No subject recorded"}
              </p>
              <p className="whitespace-pre-wrap break-words">
                {message.body ?? "Message text unavailable"}
              </p>
              {!!message.admission.reasons?.length && (
                <p className="text-xs text-muted-foreground">
                  {message.admission.reasons
                    .map((reason) => reason.replaceAll("_", " "))
                    .join(" · ")}
                </p>
              )}
            </li>
          ))}
        </ol>
      )}
      {deliveries.map((delivery) => (
        <DeliveryRecovery
          key={delivery.turn_id}
          delivery={delivery}
          ticketId={ticketId}
          refresh={refresh}
        />
      ))}
    </section>
  );
}

function DeliveryRecovery({
  delivery,
  ticketId,
  refresh,
}: {
  delivery: UnconfirmedDelivery;
  ticketId: string;
  refresh: () => void;
}) {
  const [evidence, setEvidence] = useState<DeliveryEvidence>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const turnId = delivery.turn_id;

  async function act(action: "lookup" | "confirm" | "retry") {
    setBusy(true);
    setMessage("");
    try {
      if (action === "lookup") {
        setEvidence(await apiClient.lookupDelivery(ticketId, turnId));
        refresh();
      } else if (action === "confirm" && evidence?.provider_message_id) {
        await apiClient.confirmDelivery(
          ticketId,
          turnId,
          evidence.provider_message_id,
        );
        refresh();
      } else if (action === "retry" && evidence?.lookup_id) {
        const result = await apiClient.retryDelivery(
          ticketId,
          turnId,
          evidence.lookup_id,
        );
        setEvidence(undefined);
        setMessage(
          result.sent
            ? "Reply sent."
            : (result.reason ?? "Delivery could not be confirmed.").replaceAll(
                "_",
                " ",
              ),
        );
        refresh();
      }
    } catch (cause) {
      setMessage(
        cause instanceof Error ? cause.message : "Delivery check failed.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-2 rounded-lg border p-3 text-sm">
      <p className="font-medium">Unconfirmed reply</p>
      <p className="text-muted-foreground">
        Attempted {formatDateTime(delivery.claimed_at)}
      </p>
      {evidence?.status === "found" && (
        <p>Matching provider message {evidence.provider_message_id}</p>
      )}
      {evidence?.status === "no_match" && (
        <p>The provider search found no matching reply.</p>
      )}
      {evidence?.status === "ambiguous" && (
        <p>Multiple matches were found. {evidence.candidate_ids.join(", ")}</p>
      )}
      {evidence?.status === "inconclusive" && (
        <p>The provider lookup could not confirm the outcome.</p>
      )}
      {message && <p role="status">{message}</p>}
      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          variant="outline"
          disabled={busy}
          onClick={() => act("lookup")}
        >
          Check provider
        </Button>
        {evidence?.status === "found" && (
          <Button size="sm" disabled={busy} onClick={() => act("confirm")}>
            Confirm delivery
          </Button>
        )}
        {evidence?.status === "no_match" && delivery.retry_eligible && (
          <Button size="sm" disabled={busy} onClick={() => act("retry")}>
            Confirm one retry
          </Button>
        )}
      </div>
    </div>
  );
}
