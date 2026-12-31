"use client";

import { useEffect, useState } from "react";
import { useTheme } from "next-themes";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import ReviewWorkspace from "@/components/dashboard/review-workspace";
import { queryKeys } from "@/lib/api/queries";
import type { ReviewQueueTicket } from "@/lib/api/types";

const ticket: ReviewQueueTicket = {
  ticket_id: "sample-1048",
  ticket_source: "gmail",
  sender: "alex@example.invalid",
  subject: "Order #1048 · Delivery question",
  ticket_body: "Hi! Has my order shipped? Can I change the delivery date?",
  created_at: "2026-12-29T08:00:00Z",
  threshold: 0.5,
  sla_breached: false,
  decided_count: 0,
  total_issues: 2,
  connector_hold_reason: "The delivery change needs review.",
  issues: [
    {
      issue_id: "0",
      proposal_id: "sample-0",
      category: "shipping",
      urgency: "medium",
      summary: "Shipping status",
      draft_text: "Your order has shipped and is on its way.",
      grounding_status: "grounded",
      status: "drafted",
      citations: ["sample-source"],
      uncovered_aspects: [],
      retrieved_chunks: [
        {
          id: "sample-source",
          chunk_index: 0,
          document_title: "Shipping information",
          chunk_text: "Orders marked shipped have been handed to the carrier.",
          distance: 0.12,
        },
      ],
    },
    {
      issue_id: "1",
      proposal_id: "sample-1",
      category: "delivery",
      urgency: "high",
      summary: "Delivery date change",
      draft_text:
        "I'll check whether the delivery date can be changed and follow up with you.",
      grounding_status: "partial",
      status: "drafted",
      citations: [],
      uncovered_aspects: ["The requested date change needs a human review."],
      retrieved_chunks: [],
    },
  ],
};

export function ReviewPreview({ theme }: { theme: "light" | "dark" }) {
  const { setTheme } = useTheme();
  useEffect(() => {
    const previous = localStorage.getItem("theme") ?? "dark";
    setTheme(theme);
    return () => setTheme(previous);
  }, [setTheme, theme]);
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: { queries: { staleTime: Infinity, retry: false } },
      }),
  );
  const [ready, setReady] = useState(false);
  useEffect(() => {
    queryClient.setQueryData(queryKeys.reviewQueue, { items: [ticket] });
    queryClient.setQueryData(queryKeys.reviewPreview(ticket.ticket_id), {
      ticket_id: ticket.ticket_id,
      final_message: null,
      decided_count: 0,
      total_issues: 2,
      all_decided: false,
    });
    queryClient.setQueryData(queryKeys.ticketDetail(ticket.ticket_id), {
      transcript: { messages: [], next_before: null },
      unconfirmed_deliveries: [],
    });
    // The preview becomes interactive only after its isolated cache is populated on the client.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setReady(true);
  }, [queryClient]);
  return (
    <div className={theme}>
      <div className="min-h-screen bg-background text-foreground">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b px-5 py-4 text-sm">
          <span className="font-semibold">
            Triax{" "}
            <span className="ml-2 font-normal text-muted-foreground">
              Design preview · synthetic data
            </span>
          </span>
          <nav className="flex gap-4">
            <a href="?theme=light">Light</a>
            <a href="?theme=dark">Dark</a>
          </nav>
        </header>
        <QueryClientProvider client={queryClient}>
          <div className="mx-auto max-w-7xl p-4 md:p-6">
            {ready ? <ReviewWorkspace demo /> : <p>Loading preview…</p>}
          </div>
        </QueryClientProvider>
      </div>
    </div>
  );
}
