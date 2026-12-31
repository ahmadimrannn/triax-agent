"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ArrowRight, BookOpen, Clock3, Plus, Sparkles } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  request,
  type ProcedureListItem,
  type Run,
} from "@/components/dashboard/procedures/shared";
import "./procedures.css";

const templates = [
  ["late_parcel", "Late parcel"],
  ["cancel_order", "Cancel order"],
  ["change_address", "Change address"],
  ["refund_request", "Refund request"],
  ["invoice_copy", "Invoice copy"],
  ["login_help", "Login help"],
];

export default function ProceduresPage() {
  const router = useRouter();
  const [items, setItems] = useState<ProcedureListItem[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [search, setSearch] = useState("");
  const reduced = useReducedMotion();
  useEffect(() => {
    Promise.all([request<ProcedureListItem[]>(""), request<Run[]>("/runs")])
      .then(([a, b]) => {
        setItems(a);
        setRuns(b);
      })
      .catch((e) => setError(e.message));
  }, []);
  async function install(name: string) {
    setBusy(name);
    setError("");
    try {
      const data = await request<{ procedure_id: string }>(
        `/templates/${name}/install`,
        { method: "POST" },
      );
      router.push(`/dashboard/procedures/${data.procedure_id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not install template");
      setBusy("");
    }
  }
  return (
    <main className="procedure-shell">
      <motion.div
        initial={reduced ? false : { opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.45 }}
      >
        <div className="procedure-eyebrow">
          <span className="procedure-dot" /> WORKSPACE / PROCEDURES
        </div>
        <header className="procedure-heading">
          <div>
            <h1>Procedures</h1>
            <p>Thoughtful workflows, with every decision in view.</p>
          </div>
          <Link href="/dashboard/procedures/new">
            <Button>
              <Plus /> New procedure
            </Button>
          </Link>
        </header>
        {error && (
          <div role="alert" className="procedure-error">
            {error}
          </div>
        )}
        <div className="procedure-grid">
          <section className="procedure-panel">
            <div className="procedure-panel-head">
              <div>
                <div className="procedure-eyebrow">YOUR LIBRARY</div>
                <h2>All procedures</h2>
              </div>
              <BookOpen size={19} />
            </div>
            <Input
              aria-label="Search procedures"
              placeholder="Search by name or intent"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <div className="procedure-list">
              {items
                .filter((i) =>
                  `${i.name} ${i.trigger_intent}`
                    .toLowerCase()
                    .includes(search.toLowerCase()),
                )
                .map((i) => (
                  <Link
                    className="procedure-row"
                    key={i.id}
                    href={`/dashboard/procedures/${i.id}`}
                  >
                    <span className="procedure-icon">
                      <BookOpen size={16} />
                    </span>
                    <span className="procedure-grow">
                      <strong>{i.name}</strong>
                      <small>
                        {i.trigger_intent} · v{i.version_number} ·{" "}
                        {i.simulation_count} simulations
                      </small>
                    </span>
                    <span className="procedure-badge">{i.status}</span>
                    <ArrowRight size={16} />
                  </Link>
                ))}
              {items.length === 0 && (
                <p className="procedure-empty">
                  Your library is ready. Start from a template or describe a new
                  procedure.
                </p>
              )}
            </div>
          </section>
          <aside className="procedure-panel procedure-feature">
            <div className="procedure-panel-head">
              <div>
                <div className="procedure-eyebrow">A PLACE TO START</div>
                <h2>Starter templates</h2>
              </div>
              <Sparkles size={19} />
            </div>
            <p>
              Install a draft with example simulations, then make it your own.
            </p>
            <div className="procedure-template-list">
              {templates.map(([id, label]) => (
                <button disabled={!!busy} onClick={() => install(id)} key={id}>
                  <span>{label}</span>
                  <span>{busy === id ? "Installing…" : "+"}</span>
                </button>
              ))}
            </div>
          </aside>
        </div>
        <section className="procedure-panel procedure-recent">
          <div className="procedure-panel-head">
            <div>
              <div className="procedure-eyebrow">OBSERVABILITY</div>
              <h2>Recent runs</h2>
            </div>
            <Clock3 size={19} />
          </div>
          {runs.length ? (
            runs.map((r) => (
              <Link
                key={r.id}
                href={`/dashboard/procedures/runs/${r.id}`}
                className="procedure-row"
              >
                <span className="procedure-grow">
                  <strong>{r.name}</strong>
                  <small>
                    Issue {r.issue_id} · v{r.version_number} ·{" "}
                    {new Date(r.started_at).toLocaleString()}
                  </small>
                </span>
                <span className="procedure-badge">
                  {r.status.replaceAll("_", " ")}
                </span>
                <ArrowRight size={16} />
              </Link>
            ))
          ) : (
            <p className="procedure-empty">
              Run history will appear here when a procedure handles an issue.
            </p>
          )}
        </section>
      </motion.div>
    </main>
  );
}
