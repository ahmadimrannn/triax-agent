"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowRight, CheckCircle2, FlaskConical, Send, ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/dashboard/page-header";
import { UrgencyBadge } from "@/components/dashboard/status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { useSubmitTicket } from "@/lib/api/queries";
import type { PlaygroundSubmitResponse } from "@/lib/api/types";
import { humanizeHoldReason } from "@/lib/format";

const SAMPLES = [
  "Why am I getting 429 rate limit errors when I have only used 30% of my monthly quota?",
  "I was charged twice this month on my invoice. Please refund the duplicate charge.",
  "Someone leaked our production API key on GitHub. How do we rotate it?",
];

export default function PlaygroundPage({ embedded = false }: { embedded?: boolean }) {
  const [text, setText] = useState("");
  const [result, setResult] = useState<PlaygroundSubmitResponse | null>(null);
  const submitMutation = useSubmitTicket();

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    try {
      const res = await submitMutation.mutateAsync(text.trim());
      setResult(res);
      toast.success(`Processed (${res.gate_decision?.route ?? "done"})`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Pipeline execution failed.");
    }
  }

  return (
    <div className="space-y-6">
      {!embedded && <PageHeader
        title="Playground"
        description="Run a sample customer ticket through triage, retrieval, drafting, and the confidence gate."
      />}

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <FlaskConical className="size-4 text-primary" aria-hidden="true" />
            Test ticket input
          </CardTitle>
          <CardDescription>
            Held tickets appear in Review Queue. Nothing is emailed to external customers from Playground.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap gap-2">
            {SAMPLES.map((sample, idx) => (
              <Button
                key={idx}
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setText(sample)}
                className="max-w-full truncate text-xs"
              >
                Sample {idx + 1}
              </Button>
            ))}
          </div>

          <form onSubmit={handleSubmit} className="space-y-3">
            <Textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Paste a customer support message..."
              rows={4}
              aria-label="Customer support message"
            />
            <Button type="submit" disabled={submitMutation.isPending || !text.trim()} className="gap-2">
              <Send className="size-4" aria-hidden="true" />
              {submitMutation.isPending ? "Running pipeline..." : "Run pipeline"}
            </Button>
          </form>
        </CardContent>
      </Card>

      {result && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Result</CardTitle>
            <CardDescription className="font-mono text-xs">
              Ticket ID: {result.ticket_id}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <Alert>
              {result.gate_decision?.route === "auto_send" ? (
                <CheckCircle2 className="size-4 text-status-success" aria-hidden="true" />
              ) : (
                <ShieldAlert className="size-4 text-status-warning" aria-hidden="true" />
              )}
              <AlertTitle>
                Gate route:{" "}
                <span className="font-semibold">
                  {result.gate_decision?.route === "auto_send" ? "Auto-send" : "Human review"}
                </span>
              </AlertTitle>
              <AlertDescription className="mt-1 space-y-2">
                {result.gate_decision?.reasons?.length ? (
                  <ul className="list-disc pl-4 text-xs">
                    {result.gate_decision.reasons.map((r, i) => (
                      <li key={i}>{humanizeHoldReason(r)}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs">All policy and citation checks passed.</p>
                )}
                {result.gate_decision?.route === "human_review" && (
                  <Button
                    variant="outline"
                    size="sm"
                    render={<Link href="/dashboard/review" />}
                    className="gap-1.5"
                  >
                    Inspect in Review Queue
                    <ArrowRight className="size-3.5" aria-hidden="true" />
                  </Button>
                )}
              </AlertDescription>
            </Alert>

            {(result.issues?.length ?? 0) > 0 && (
              <div className="space-y-2">
                <h3 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                  Detected issues
                </h3>
                <div className="space-y-2">
                  {result.issues.map((iss, idx) => (
                    <div key={idx} className="flex items-center gap-2 rounded-lg border p-3 text-sm">
                      <Badge variant="outline" className="capitalize">
                        {iss.category}
                      </Badge>
                      <UrgencyBadge urgency={iss.urgency} />
                      <span className="text-foreground">{iss.summary}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
