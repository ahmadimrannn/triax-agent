"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import {
  api,
  label,
  ActionButtons,
  type Action,
  type Event,
  type Settings,
} from "@/components/dashboard/actions/shared";
import "../actions.css";
export default function ActionDetail() {
  const { id } = useParams<{ id: string }>();
  const client = useQueryClient();
  const a = useQuery({
    queryKey: ["action", id],
    queryFn: () => api<Action>(`/actions/${id}`),
    refetchInterval: 15000,
  });
  const events = useQuery({
    queryKey: ["action-events", id],
    queryFn: () => api<{ events: Event[] }>(`/actions/${id}/events`),
    refetchInterval: 15000,
  });
  const settings = useQuery({
    queryKey: ["action-settings"],
    queryFn: () => api<Settings>("/actions/settings"),
  });
  const admin =
    settings.data?.role === "admin" || settings.data?.role === "owner";
  function reload() {
    void client.invalidateQueries({ queryKey: ["action", id] });
    void client.invalidateQueries({ queryKey: ["action-events", id] });
    void client.invalidateQueries({ queryKey: ["actions"] });
  }
  return (
    <main className="action-shell">
      <Link className="action-back" href="/dashboard/actions">
        <ArrowLeft size={14} /> Actions
      </Link>
      {a.isError && (
        <p role="alert" className="action-error">
          {a.error.message}
        </p>
      )}
      {a.data && (
        <>
          <div className="action-kicker">
            ACTION DETAIL / {label(a.data.action_type)}
          </div>
          <header className="action-header">
            <div>
              <h1>{a.data.plain_text}</h1>
              <p>
                Created {new Date(a.data.created_at).toLocaleString()} · Expires{" "}
                {new Date(a.data.expires_at).toLocaleString()}
              </p>
            </div>
            <span className="action-badge">{label(a.data.status)}</span>
          </header>
          <div className="action-detail-grid">
            <section className="action-panel">
              <div className="action-kicker">REVIEW</div>
              <h2>Decision</h2>
              <p>
                Approval is bound to the stored parameters and checked against
                current policy.
              </p>
              <ActionButtons action={a.data} admin={!!admin} onDone={reload} />
              <p>
                Slack notification:{" "}
                {a.data.slack_delivery
                  ? label(a.data.slack_delivery)
                  : "not sent"}
                .{" "}
                {a.data.slack_delivery === "uncertain" ||
                a.data.slack_delivery === "posting"
                  ? "Check the review channel before taking further action."
                  : ""}
              </p>
              <p>
                <Link href={`/dashboard/tickets/${a.data.ticket_id}`}>
                  Open ticket →
                </Link>
              </p>
              <details>
                <summary>Exact parameters and hash</summary>
                <pre>
                  {JSON.stringify(
                    {
                      parameters: a.data.params_json,
                      hash: a.data.params_hash,
                    },
                    null,
                    2,
                  )}
                </pre>
              </details>
            </section>
            <section className="action-panel">
              <div className="action-kicker">AUDIT TRAIL</div>
              <h2>Timeline</h2>
              {events.isError && (
                <p className="action-error">{events.error.message}</p>
              )}
              {events.data?.events.length === 0 && <p>No events yet.</p>}
              <ol className="action-timeline">
                {events.data?.events.map((e, i) => (
                  <li key={i}>
                    <span />
                    <div>
                      <strong>{label(e.event)}</strong>
                      <p>
                        {new Date(e.created_at).toLocaleString()} · {e.actor}
                      </p>
                      <details>
                        <summary>Event details</summary>
                        <pre>{JSON.stringify(e, null, 2)}</pre>
                      </details>
                    </div>
                  </li>
                ))}
              </ol>
            </section>
          </div>
        </>
      )}
    </main>
  );
}
