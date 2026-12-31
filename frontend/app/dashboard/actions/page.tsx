"use client";
import Link from "next/link";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { motion, useReducedMotion } from "motion/react";
import { ArrowRight, ShieldCheck, SlidersHorizontal } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  api,
  label,
  type Action,
  type Settings,
  type Policy,
} from "@/components/dashboard/actions/shared";
import "./actions.css";

function PolicyForm({
  policy,
  admin,
  ceiling,
  onSaved,
}: {
  policy: Policy;
  admin: boolean;
  ceiling: string;
  onSaved: () => void;
}) {
  const [draft, setDraft] = useState(policy);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  async function save() {
    setBusy(true);
    setMessage("");
    try {
      await api(`/dashboard/connectors/action-policies/${policy.action_type}`, {
        method: "PUT",
        body: JSON.stringify({
          enabled: draft.enabled,
          reviewer_cap_cents: draft.reviewer_cap_cents,
          max_per_customer_per_day: draft.max_per_customer_per_day,
        }),
      });
      setMessage("Saved");
      onSaved();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Could not save policy");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="action-policy">
      <div className="action-policy-heading">
        <div>
          <strong>{label(policy.action_type)}</strong>
          <p>Enable this action type for the workspace.</p>
        </div>
        <Switch
          aria-label={`Enable ${label(policy.action_type)}`}
          disabled={!admin || busy}
          checked={draft.enabled}
          onCheckedChange={(v) => setDraft({ ...draft, enabled: v })}
        />
      </div>
      <div className="action-policy-fields">
        <label>
          Reviewer cap in cents
          <Input
            type="number"
            min="0"
            max={ceiling}
            disabled={!admin}
            value={draft.reviewer_cap_cents}
            onChange={(e) =>
              setDraft({ ...draft, reviewer_cap_cents: Number(e.target.value) })
            }
          />
        </label>
        <label>
          Maximum per customer per UTC day
          <Input
            type="number"
            min="0"
            max="10000"
            disabled={!admin}
            value={draft.max_per_customer_per_day}
            onChange={(e) =>
              setDraft({
                ...draft,
                max_per_customer_per_day: Number(e.target.value),
              })
            }
          />
        </label>
      </div>
      <div className="action-policy-footer">
        <span role="status">{message}</span>
        <Button
          variant="outline"
          size="sm"
          disabled={!admin || busy}
          onClick={save}
        >
          Save policy
        </Button>
      </div>
    </div>
  );
}
export default function ActionsPage() {
  const client = useQueryClient(),
    reduced = useReducedMotion();
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const actions = useQuery({
    queryKey: ["actions", status],
    queryFn: () => api<{ actions: Action[] }>(`/actions?status=${status}`),
    refetchInterval: 30000,
  });
  const settings = useQuery({
    queryKey: ["action-settings"],
    queryFn: () => api<Settings>("/actions/settings"),
  });
  const admin =
    settings.data?.role === "admin" || settings.data?.role === "owner";
  async function toggle() {
    if (!settings.data) return;
    const kill = settings.data.actions_enabled;
    if (
      kill &&
      !window.confirm(
        "Stop workspace actions? Approved actions that have not executed will be blocked and require a new approval.",
      )
    )
      return;
    setBusy(true);
    setError("");
    try {
      await api("/actions/kill-switch", {
        method: "PUT",
        body: JSON.stringify({ enabled: kill }),
      });
      await client.invalidateQueries({ queryKey: ["action-settings"] });
      await client.invalidateQueries({ queryKey: ["actions"] });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not update switch");
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="action-shell">
      <motion.div
        initial={reduced ? false : { opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.45 }}
      >
        <div className="action-kicker">WORKSPACE / OPERATIONS</div>
        <header className="action-header">
          <div>
            <h1>Actions</h1>
            <p>Clarity and control for every customer action.</p>
          </div>
          <span className="action-hero-icon">
            <ShieldCheck size={22} />
          </span>
        </header>
        {error && (
          <p className="action-error" role="alert">
            {error}
          </p>
        )}
        <Tabs defaultValue="activity">
          <TabsList variant="line">
            <TabsTrigger value="activity">Activity</TabsTrigger>
            <TabsTrigger value="controls">Controls & policies</TabsTrigger>
          </TabsList>
          <TabsContent value="activity">
            <section className="action-panel action-section">
              <div className="action-title-row">
                <div>
                  <div className="action-kicker">ACTION REGISTER</div>
                  <h2>All actions</h2>
                  <p>Review proposals and follow their outcome.</p>
                </div>
                <label className="action-filter">
                  Status
                  <select
                    value={status}
                    onChange={(e) => setStatus(e.target.value)}
                  >
                    <option value="">All statuses</option>
                    {[
                      "proposed",
                      "approved",
                      "executing",
                      "succeeded",
                      "failed",
                      "needs_check",
                      "rejected",
                      "expired",
                      "blocked_by_kill_switch",
                    ].map((v) => (
                      <option key={v} value={v}>
                        {label(v)}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              {actions.isPending && <p>Loading actions...</p>}
              {actions.isError && (
                <p className="action-error" role="alert">
                  {actions.error.message}
                </p>
              )}
              {actions.data?.actions.length === 0 && (
                <p className="action-empty">No actions match this view.</p>
              )}
              {actions.data?.actions.map((a) => (
                <Link
                  className="action-row"
                  href={`/dashboard/actions/${a.id}`}
                  key={a.id}
                >
                  <span className="action-row-mark">↗</span>
                  <span className="action-grow">
                    <strong>{a.plain_text}</strong>
                    <small>
                      {label(a.action_type)} ·{" "}
                      {new Date(a.created_at).toLocaleString()}
                    </small>
                  </span>
                  <span className="action-badge">{label(a.status)}</span>
                  <ArrowRight size={16} />
                </Link>
              ))}
            </section>
          </TabsContent>
          <TabsContent value="controls">
            <div className="action-control-grid action-section">
              <section className="action-panel action-feature">
                <div className="action-title-row">
                  <div>
                    <div className="action-kicker">WORKSPACE CONTROL</div>
                    <h2>Action kill switch</h2>
                  </div>
                  <ShieldCheck size={20} />
                </div>
                {settings.isError && (
                  <p className="action-error">{settings.error.message}</p>
                )}
                {settings.data && (
                  <>
                    <p>
                      Stop new customer-impacting writes for this workspace.
                      Blocked approvals do not resume automatically.
                    </p>
                    <div className="action-control-state">
                      <span className="action-badge">
                        {settings.data.actions_enabled
                          ? "Workspace actions enabled"
                          : "Workspace actions stopped"}
                      </span>
                      <Button
                        variant={
                          settings.data.actions_enabled
                            ? "destructive"
                            : "outline"
                        }
                        disabled={!admin || busy}
                        onClick={toggle}
                      >
                        {settings.data.actions_enabled
                          ? "Stop actions"
                          : "Enable actions"}
                      </Button>
                    </div>
                    <p>
                      Global actions:{" "}
                      {settings.data.global_enabled ? "enabled" : "disabled"}.
                      The global switch is configured on the server.
                    </p>
                    {!admin && (
                      <p>Only an administrator can change controls.</p>
                    )}
                  </>
                )}
              </section>
              <section className="action-panel">
                <div className="action-title-row">
                  <div>
                    <div className="action-kicker">GUARDRAILS</div>
                    <h2>Action policies</h2>
                  </div>
                  <SlidersHorizontal size={20} />
                </div>
                <p>
                  Set reviewer limits and daily customer caps. The server
                  enforces a hard ceiling of{" "}
                  {settings.data?.hard_ceiling_cents ?? "0"} cents.
                </p>
                {settings.data?.policies.map((p) => (
                  <PolicyForm
                    key={`${p.action_type}-${p.enabled}-${p.reviewer_cap_cents}-${p.max_per_customer_per_day}`}
                    policy={p}
                    admin={!!admin}
                    ceiling={settings.data!.hard_ceiling_cents}
                    onSaved={() =>
                      void client.invalidateQueries({
                        queryKey: ["action-settings"],
                      })
                    }
                  />
                ))}
              </section>
            </div>
          </TabsContent>
        </Tabs>
      </motion.div>
    </main>
  );
}
