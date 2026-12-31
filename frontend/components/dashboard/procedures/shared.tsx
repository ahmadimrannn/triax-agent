"use client";
// Procedure definitions and fixture payloads have dynamic JSON keys.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Obj = Record<string, any>;
export type ProcedureListItem = {
  id: string;
  name: string;
  trigger_intent: string;
  version_number: number;
  status: string;
  simulation_count: number;
};
export type Run = {
  id: string;
  ticket_id: string;
  issue_id: string;
  status: string;
  started_at: string;
  version_number: number;
  name: string;
  trace?: Obj[];
};
export type Simulation = {
  id: string;
  name: string;
  customer_fixture_json: Obj;
  tool_results_fixture_json: Obj;
  expected_json: Obj;
};
export type Version = {
  id: string;
  version_number: number;
  status: string;
  definition_json: Obj;
  simulations: Simulation[];
};
export type Detail = { id: string; name: string; versions: Version[] };
export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/backend/procedures${path}`, {
    ...init,
    headers: { "content-type": "application/json", ...init?.headers },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = body.detail ?? body.reasons ?? body;
    throw new Error(
      typeof detail === "string" ? detail : JSON.stringify(detail, null, 2),
    );
  }
  return body as T;
}
export function Trace({ items }: { items: Obj[] }) {
  return items.length ? (
    <ol className="procedure-trace">
      {items.map((step, i) => (
        <li key={i}>
          <span className="procedure-trace-dot" />
          <div>
            <strong>{step.step_id}</strong>
            <span className="procedure-badge">{step.step_type}</span>
            <p>
              {step.outcome ?? "completed"}
              {step.branch_taken != null
                ? ` · branch ${step.branch_taken}`
                : ""}
            </p>
            <details>
              <summary>Step details</summary>
              <pre>{JSON.stringify(step, null, 2)}</pre>
            </details>
          </div>
        </li>
      ))}
    </ol>
  ) : (
    <p className="procedure-empty">No steps to show yet.</p>
  );
}
