"use client";
import Link from "next/link";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";

export type Action = {
  id: string;
  ticket_id: string;
  action_type: string;
  plain_text: string;
  status: string;
  created_at: string;
  expires_at: string;
  amount_cents: number | null;
  currency: string | null;
  params_json?: Record<string, unknown>;
  params_hash?: string;
  slack_delivery?: string | null;
};
export type Policy = {
  action_type: string;
  enabled: boolean;
  reviewer_cap_cents: number;
  max_per_customer_per_day: number;
};
export type Settings = {
  actions_enabled: boolean;
  global_enabled: boolean;
  role: string;
  hard_ceiling_cents: string;
  policies: Policy[];
};
export type Event = {
  actor: string;
  event: string;
  params_hash: string;
  params_snapshot: Record<string, unknown>;
  result_summary: Record<string, unknown>;
  outside_object_ids: Record<string, unknown>;
  request_id: string | null;
  created_at: string;
};
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api/backend${path}`, {
    ...init,
    headers: { "content-type": "application/json", ...init?.headers },
  });
  const b = await r.json().catch(() => ({}));
  if (!r.ok)
    throw new Error(
      typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail ?? b),
    );
  return b as T;
}
export const label = (s: string) => s.replaceAll("_", " ");
export function ActionButtons({
  action,
  onDone,
  admin = false,
}: {
  action: Action;
  onDone: () => void;
  admin?: boolean;
}) {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  async function run(which: string) {
    if (
      which === "retry" &&
      !window.confirm(
        "Recheck the provider and retry with the same key if allowed?",
      )
    )
      return;
    if (
      which === "mark-failed" &&
      !window.confirm(
        "Mark this uncertain action as failed? Confirm the provider state first.",
      )
    )
      return;
    setBusy(which);
    setError("");
    try {
      await api(`/actions/${action.id}/${which}`, { method: "POST" });
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
      onDone();
    } finally {
      setBusy("");
    }
  }
  return (
    <div className="action-buttons">
      {action.status === "proposed" && (
        <>
          <Button disabled={!!busy} onClick={() => run("approve")}>
            Approve
          </Button>
          <Button
            variant="outline"
            disabled={!!busy}
            onClick={() => run("reject")}
          >
            Reject
          </Button>
        </>
      )}
      {action.status === "needs_check" && admin && (
        <>
          <Button
            variant="outline"
            disabled={!!busy}
            onClick={() => run("recheck")}
          >
            Recheck
          </Button>
          <Button
            variant="outline"
            disabled={!!busy}
            onClick={() => run("retry")}
          >
            Retry with same key
          </Button>
          <Button
            variant="outline"
            disabled={!!busy}
            onClick={() => run("mark-failed")}
          >
            Mark failed
          </Button>
        </>
      )}
      {error && (
        <p role="alert" className="action-error">
          {error}
        </p>
      )}
    </div>
  );
}
export function ReviewActionCards() {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["action-review"],
    queryFn: () => api<{ actions: Action[] }>("/actions?status=proposed"),
    refetchInterval: 30000,
  });
  if (query.isPending) return null;
  if (query.isError)
    return (
      <section className="action-review-card">
        <strong>Action approvals unavailable</strong>
        <p>{query.error.message}</p>
        <Button variant="outline" onClick={() => query.refetch()}>
          Retry
        </Button>
      </section>
    );
  if (!query.data.actions.length) return null;
  return (
    <section className="action-review-card">
      <div className="action-kicker">ACTION APPROVALS</div>
      <h2>Waiting for your decision</h2>
      <p>
        Review the exact action before approving. Provider writes begin only
        after approval.
      </p>
      {query.data.actions.map((action) => (
        <article className="action-review-row" key={action.id}>
          <div>
            <strong>{action.plain_text}</strong>
            <p>Expires {new Date(action.expires_at).toLocaleString()}</p>
            <Link href={`/dashboard/actions/${action.id}`}>
              View action details →
            </Link>
          </div>
          <ActionButtons
            action={action}
            onDone={() =>
              void client.invalidateQueries({ queryKey: ["action-review"] })
            }
          />
        </article>
      ))}
    </section>
  );
}
