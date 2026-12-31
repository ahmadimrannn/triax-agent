"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import {
  request,
  Trace,
  type Run,
} from "@/components/dashboard/procedures/shared";
import "../../procedures.css";
export default function RunDetail() {
  const { id } = useParams<{ id: string }>();
  const [run, setRun] = useState<Run | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    request<Run>(`/runs/${id}`)
      .then(setRun)
      .catch((e) => setError(e.message));
  }, [id]);
  return (
    <main className="procedure-shell">
      <Link className="procedure-back" href="/dashboard/procedures">
        ← Procedures
      </Link>
      {error && (
        <div role="alert" className="procedure-error">
          {error}
        </div>
      )}
      {run && (
        <>
          <div className="procedure-eyebrow">
            RUN DETAIL / V{run.version_number}
          </div>
          <header className="procedure-heading">
            <div>
              <h1>{run.name}</h1>
              <p>
                Issue {run.issue_id} · Started{" "}
                {new Date(run.started_at).toLocaleString()}
              </p>
            </div>
            <span className="procedure-badge">
              {run.status.replaceAll("_", " ")}
            </span>
          </header>
          <section className="procedure-panel">
            <div className="procedure-panel-head">
              <div>
                <div className="procedure-eyebrow">EXECUTION HISTORY</div>
                <h2>Step trace</h2>
              </div>
            </div>
            <Trace items={run.trace ?? []} />
          </section>
        </>
      )}
    </main>
  );
}
