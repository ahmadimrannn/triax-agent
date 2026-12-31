"use client";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { motion, useReducedMotion } from "motion/react";
import {
  ArrowLeft,
  CheckCircle2,
  Play,
  Plus,
  Save,
  Sparkles,
  Trash2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  request,
  Trace,
  type Detail,
  type Obj,
  type Simulation,
  type Version,
} from "./shared";

const initial: Obj = {
  name: "New procedure",
  trigger_intent: "",
  trigger_keywords: [],
  allowed_categories: [],
  start_step_id: "verify_identity",
  steps: [
    {
      id: "verify_identity",
      type: "read",
      connector: "identity",
      operation: "verify",
      inputs: {},
      save_to_var: "identity",
      allowed_fields: ["verified"],
      required_fields: ["verified"],
      derived_fields: {},
      next: "handoff",
      on_not_found: "handoff",
      on_error: "handoff",
      on_missing: "handoff",
    },
    {
      id: "handoff",
      type: "handoff",
      reason_code: "needs_review",
      note_template: "",
    },
  ],
};
const defaults: Record<string, Obj> = {
  ask: {
    question_text: "",
    expected_format: "free_text",
    save_to_var: "answer",
    max_attempts: 2,
    next: "",
    on_fail: "",
  },
  read: {
    connector: "identity",
    operation: "verify",
    inputs: {},
    save_to_var: "result",
    allowed_fields: [],
    required_fields: [],
    derived_fields: {},
    next: "",
    on_not_found: "",
    on_error: "",
    on_missing: "",
  },
  decide: {
    branches: [
      {
        condition: {
          op: "eq",
          left: { var: "identity.verified" },
          right: { const: true },
        },
        next: "",
      },
    ],
    default_next: "",
  },
  act: {
    action_type: "",
    inputs: {},
    on_approved: "",
    on_rejected: "",
    on_needs_check: "",
    on_blocked: "",
  },
  reply: { mode: "template", text: "" },
  handoff: { reason_code: "needs_review", note_template: "" },
};
const labels: Record<string, string> = {
  id: "Step ID",
  question_text: "Question",
  expected_format: "Expected answer format",
  save_to_var: "Save to variable",
  max_attempts: "Maximum attempts",
  next: "Next step",
  on_fail: "After failed attempts",
  connector: "Connector",
  operation: "Read operation",
  inputs: "Input mappings (JSON)",
  allowed_fields: "Allowed fields",
  required_fields: "Required fields",
  derived_fields: "Derived fields (JSON)",
  on_not_found: "When not found",
  on_error: "On error",
  on_missing: "When fields are missing",
  default_next: "Otherwise go to",
  action_type: "Action type",
  on_approved: "After verified success",
  on_rejected: "After rejection",
  on_needs_check: "When outcome needs checking",
  on_blocked: "When blocked",
  mode: "Reply mode",
  text: "Reply text",
  reason_code: "Handoff reason",
  note_template: "Handoff note",
};
const fields: Record<string, string[]> = {
  ask: [
    "question_text",
    "expected_format",
    "save_to_var",
    "max_attempts",
    "next",
    "on_fail",
  ],
  read: [
    "connector",
    "operation",
    "inputs",
    "save_to_var",
    "allowed_fields",
    "required_fields",
    "derived_fields",
    "next",
    "on_not_found",
    "on_error",
    "on_missing",
  ],
  decide: ["default_next"],
  act: [
    "action_type",
    "inputs",
    "on_approved",
    "on_rejected",
    "on_needs_check",
    "on_blocked",
  ],
  reply: ["mode", "text"],
  handoff: ["reason_code", "note_template"],
};
const json = (v: unknown) => JSON.stringify(v, null, 2);
function JsonField({
  label,
  value,
  onChange,
  disabled = false,
}: {
  label: string;
  value: unknown;
  onChange: (v: Obj) => void;
  disabled?: boolean;
}) {
  const [text, setText] = useState(json(value));
  const [error, setError] = useState("");
  const editing = useRef(false);
  useEffect(() => {
    if (!editing.current) {
      setText(json(value));
      setError("");
    }
  }, [value]);
  return (
    <label className="procedure-field">
      <span>{label}</span>
      <Textarea
        disabled={disabled}
        className="procedure-code"
        data-invalid-json={!!error}
        onFocus={() => {
          editing.current = true;
        }}
        onBlur={() => {
          editing.current = false;
        }}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          try {
            const parsed = JSON.parse(e.target.value);
            if (!parsed || typeof parsed !== "object" || Array.isArray(parsed))
              throw Error();
            setError("");
            onChange(parsed);
          } catch {
            setError("Enter a valid JSON object.");
          }
        }}
      />
      {error && (
        <small role="alert" className="procedure-error-text">
          {error}
        </small>
      )}
    </label>
  );
}
function Field({
  label,
  value,
  onChange,
  disabled = false,
}: {
  label: string;
  value: string;
  onChange: (s: string) => void;
  disabled?: boolean;
}) {
  return (
    <label className="procedure-field">
      <span>{label}</span>
      <Input
        disabled={disabled}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </label>
  );
}
function ListField({
  label,
  value,
  onChange,
  disabled = false,
}: {
  label: string;
  value: string[];
  onChange: (v: string[]) => void;
  disabled?: boolean;
}) {
  const [text, setText] = useState(value.join(", "));
  const editing = useRef(false);
  useEffect(() => {
    if (!editing.current) setText(value.join(", "));
  }, [value]);
  return (
    <label className="procedure-field">
      <span>{label}</span>
      <Input
        disabled={disabled}
        value={text}
        onFocus={() => {
          editing.current = true;
        }}
        onBlur={() => {
          editing.current = false;
          setText(value.join(", "));
        }}
        onChange={(e) => {
          setText(e.target.value);
          onChange(
            e.target.value
              .split(",")
              .map((x) => x.trim())
              .filter(Boolean),
          );
        }}
      />
    </label>
  );
}
function StepEditor({
  step,
  index,
  disabled,
  change,
  remove,
}: {
  step: Obj;
  index: number;
  disabled: boolean;
  change: (step: Obj) => void;
  remove: () => void;
}) {
  const set = (key: string, value: unknown) =>
    change({ ...step, [key]: value });
  return (
    <article className="procedure-step">
      <div className="procedure-step-title">
        <span className="procedure-step-number">
          {String(index + 1).padStart(2, "0")}
        </span>
        <div>
          <strong>{step.id || "Untitled step"}</strong>
          <small>{step.type}</small>
        </div>
        <Button
          variant="ghost"
          size="icon"
          disabled={disabled}
          aria-label={`Remove ${step.id}`}
          onClick={remove}
        >
          <Trash2 size={16} />
        </Button>
      </div>
      <div className="procedure-fields">
        <Field
          label="Step ID"
          value={step.id}
          disabled={disabled}
          onChange={(v) => set("id", v)}
        />
        {(fields[step.type] ?? []).map((key) => {
          if (key === "inputs" || key === "derived_fields")
            return (
              <JsonField
                key={key}
                label={labels[key]}
                value={step[key] ?? {}}
                disabled={disabled}
                onChange={(v) => set(key, v)}
              />
            );
          if (key === "expected_format" || key === "mode")
            return (
              <label key={key} className="procedure-field">
                <span>{labels[key]}</span>
                <select
                  disabled={disabled}
                  value={step[key]}
                  onChange={(e) => set(key, e.target.value)}
                >
                  {(key === "mode"
                    ? ["template", "draft"]
                    : ["free_text", "order_number", "email", "yes_no"]
                  ).map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </label>
            );
          if (Array.isArray(step[key]))
            return (
              <ListField
                key={key}
                label={labels[key]}
                value={step[key]}
                disabled={disabled}
                onChange={(v) => set(key, v)}
              />
            );
          return (
            <Field
              key={key}
              label={labels[key]}
              value={String(step[key] ?? "")}
              disabled={disabled}
              onChange={(v) => set(key, key === "max_attempts" ? Number(v) : v)}
            />
          );
        })}
      </div>
      {step.type === "decide" && (
        <div className="procedure-branches">
          <div className="procedure-panel-head">
            <strong>Decision branches</strong>
            <Button
              size="sm"
              variant="outline"
              disabled={disabled}
              onClick={() =>
                set("branches", [
                  ...step.branches,
                  {
                    condition: {
                      op: "eq",
                      left: { var: "" },
                      right: { const: true },
                    },
                    next: "",
                  },
                ])
              }
            >
              <Plus /> Branch
            </Button>
          </div>
          {step.branches.map((branch: Obj, i: number) => (
            <div key={i} className="procedure-branch">
              <div className="procedure-panel-head">
                <strong>Branch {i + 1}</strong>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={disabled}
                  onClick={() =>
                    set(
                      "branches",
                      step.branches.filter((_: Obj, n: number) => n !== i),
                    )
                  }
                >
                  Remove
                </Button>
              </div>
              <JsonField
                label="Condition tree (JSON)"
                value={branch.condition}
                disabled={disabled}
                onChange={(v) =>
                  set(
                    "branches",
                    step.branches.map((b: Obj, n: number) =>
                      n === i ? { ...b, condition: v } : b,
                    ),
                  )
                }
              />
              <Field
                label="Go to step"
                value={branch.next}
                disabled={disabled}
                onChange={(v) =>
                  set(
                    "branches",
                    step.branches.map((b: Obj, n: number) =>
                      n === i ? { ...b, next: v } : b,
                    ),
                  )
                }
              />
            </div>
          ))}
        </div>
      )}
    </article>
  );
}
export function ProcedureEditor({ id }: { id: string }) {
  const router = useRouter(),
    reduced = useReducedMotion();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [version, setVersion] = useState<Version | null>(null);
  const [definition, setDefinition] = useState<Obj>(initial);
  const [dirty, setDirty] = useState(id === "new");
  const [validation, setValidation] = useState<Obj | null>(null);
  const [preview, setPreview] = useState<Obj | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [description, setDescription] = useState("");
  const [fixture, setFixture] = useState<Obj>({
    answers: [],
    action_outcomes: [],
  });
  const [reads, setReads] = useState<Obj>({});
  const [trace, setTrace] = useState<Obj[]>([]);
  const [result, setResult] = useState<Obj | null>(null);
  const [sim, setSim] = useState<Partial<Simulation>>({
    name: "New simulation",
    customer_fixture_json: { answers: [], action_outcomes: [] },
    tool_results_fixture_json: {},
    expected_json: {
      branch_path: [],
      final_step_type: "handoff",
      proposed_actions: [],
      executed_actions: [],
    },
  });
  const [simResult, setSimResult] = useState<Obj | null>(null);
  const [newType, setNewType] = useState("ask");
  const load = useCallback(async () => {
    if (id === "new") return;
    const data = await request<Detail>(`/${id}`);
    setDetail(data);
    const v = data.versions[0];
    setVersion(v);
    setDefinition(v.definition_json);
    setDirty(false);
    setValidation(null);
    setPreview(null);
  }, [id]);
  useEffect(() => {
    Promise.resolve()
      .then(load)
      .catch((e) => setError(e.message));
  }, [load]);
  function edit(d: Obj) {
    setDefinition(d);
    setDirty(true);
    setValidation(null);
    setPreview(null);
  }
  async function action(name: string, fn: () => Promise<void>) {
    setBusy(name);
    setError("");
    try {
      if (document.querySelector('[data-invalid-json="true"]'))
        throw Error("Correct the invalid JSON before continuing.");
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
    } finally {
      setBusy("");
    }
  }
  const path = version ? `/${id}/versions/${version.version_number}` : "";
  const locked = !!version && version.status !== "draft";
  async function validate() {
    const data = await request<Obj>("/validate", {
      method: "POST",
      body: json({ definition }),
    });
    setValidation(data);
    return data;
  }
  async function save() {
    if (id === "new") {
      const data = await request<{ procedure_id: string }>("", {
        method: "POST",
        body: json({ definition }),
      });
      router.replace(`/dashboard/procedures/${data.procedure_id}`);
      return;
    }
    await request(path, { method: "PUT", body: json({ definition }) });
    await load();
  }
  async function runTrace() {
    setTrace([]);
    setResult(null);
    const response = await fetch("/api/backend/procedures/dry-run/stream", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: json({
        definition,
        customer_fixture: fixture,
        tool_results_fixture: reads,
      }),
    });
    if (!response.ok) {
      const body = await response.json();
      throw Error(
        typeof body.detail === "string" ? body.detail : json(body.detail),
      );
    }
    if (!response.body) throw Error("Streaming is unavailable");
    const reader = response.body.getReader(),
      decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        if (!line) continue;
        const event = JSON.parse(line);
        if (event.type === "step") setTrace((t) => [...t, event.step]);
        else if (event.type === "result") setResult(event);
        else if (event.type === "error") throw Error(event.detail);
      }
      if (done) break;
    }
  }
  return (
    <main className="procedure-shell">
      <motion.div
        initial={reduced ? false : { opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4 }}
      >
        <Link className="procedure-back" href="/dashboard/procedures">
          <ArrowLeft size={14} /> Procedures
        </Link>
        <div className="procedure-eyebrow">
          PROCEDURE STUDIO /{" "}
          {version ? `VERSION ${version.version_number}` : "NEW DRAFT"}
        </div>
        <header className="procedure-heading">
          <div>
            <h1>{definition.name || "Untitled procedure"}</h1>
            <p>
              Design the path, inspect the decisions, then publish with
              confidence.
            </p>
          </div>
          <div className="procedure-actions">
            {version && (
              <span className="procedure-badge">{version.status}</span>
            )}
            {locked ? (
              <Button
                disabled={!!busy}
                onClick={() =>
                  action("version", async () => {
                    await request(`/${id}/versions`, { method: "POST" });
                    await load();
                  })
                }
              >
                Create draft version
              </Button>
            ) : (
              <Button
                disabled={!!busy || !dirty}
                onClick={() => action("save", save)}
              >
                <Save /> Save draft
              </Button>
            )}
          </div>
        </header>
        {error && (
          <div role="alert" className="procedure-error">
            <strong>Could not complete request</strong>
            <pre>{error}</pre>
          </div>
        )}
        <Tabs defaultValue="editor">
          <TabsList variant="line">
            <TabsTrigger value="editor">Editor</TabsTrigger>
            <TabsTrigger value="simulations">Simulations</TabsTrigger>
            <TabsTrigger value="test">Test run</TabsTrigger>
          </TabsList>
          <TabsContent value="editor">
            <div className="procedure-editor-grid">
              <div className="procedure-stack">
                <section className="procedure-panel">
                  <div className="procedure-eyebrow">01 / ROUTING</div>
                  <h2>When this procedure applies</h2>
                  <p>
                    The intent, keywords and category must all match before a
                    run starts.
                  </p>
                  {detail && detail.versions.length > 1 && (
                    <p>
                      Routing metadata is fixed for procedures with version
                      history. Create a new procedure to change it.
                    </p>
                  )}
                  <div className="procedure-fields">
                    {[
                      ["name", "Name"],
                      ["trigger_intent", "Trigger intent"],
                      ["trigger_keywords", "Keywords, separated by commas"],
                      [
                        "allowed_categories",
                        "Allowed categories, separated by commas",
                      ],
                      ["start_step_id", "Start step ID"],
                    ].map(([key, label]) =>
                      Array.isArray(definition[key]) ? (
                        <ListField
                          key={key}
                          label={label}
                          value={definition[key]}
                          disabled={
                            locked || (!!detail && detail.versions.length > 1)
                          }
                          onChange={(v) => edit({ ...definition, [key]: v })}
                        />
                      ) : (
                        <Field
                          key={key}
                          label={label}
                          value={String(definition[key] ?? "")}
                          disabled={
                            locked ||
                            (!!detail &&
                              detail.versions.length > 1 &&
                              key !== "start_step_id")
                          }
                          onChange={(v) => edit({ ...definition, [key]: v })}
                        />
                      ),
                    )}
                  </div>
                </section>
                <section className="procedure-panel">
                  <div className="procedure-panel-head">
                    <div>
                      <div className="procedure-eyebrow">02 / FLOW</div>
                      <h2>Steps</h2>
                    </div>
                  </div>
                  <p>Use step IDs to connect each outcome to its next step.</p>
                  <div className="procedure-stack">
                    {definition.steps.map((step: Obj, i: number) => (
                      <StepEditor
                        key={i}
                        step={step}
                        index={i}
                        disabled={locked}
                        change={(s) =>
                          edit({
                            ...definition,
                            steps: definition.steps.map(
                              (old: Obj, n: number) => (n === i ? s : old),
                            ),
                          })
                        }
                        remove={() =>
                          edit({
                            ...definition,
                            steps: definition.steps.filter(
                              (_: Obj, n: number) => n !== i,
                            ),
                          })
                        }
                      />
                    ))}
                  </div>
                  <div className="procedure-add">
                    <select
                      value={newType}
                      disabled={locked}
                      onChange={(e) => setNewType(e.target.value)}
                    >
                      {Object.keys(defaults).map((t) => (
                        <option key={t}>{t}</option>
                      ))}
                    </select>
                    <Button
                      variant="outline"
                      disabled={locked}
                      onClick={() =>
                        edit({
                          ...definition,
                          steps: [
                            ...definition.steps,
                            {
                              id: `step_${definition.steps.length + 1}`,
                              type: newType,
                              ...structuredClone(defaults[newType]),
                            },
                          ],
                        })
                      }
                    >
                      <Plus /> Add step
                    </Button>
                  </div>
                </section>
              </div>
              <aside className="procedure-stack">
                <section className="procedure-panel procedure-feature">
                  <div className="procedure-eyebrow">DRAFT ASSISTANT</div>
                  <h2>Describe it in words</h2>
                  <p>
                    Generate a draft to review. The compiler never publishes it.
                  </p>
                  <Textarea
                    disabled={locked}
                    placeholder="Describe the customer situation and the steps to take..."
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                  />
                  <Button
                    variant="outline"
                    disabled={
                      locked ||
                      !description.trim() ||
                      !definition.trigger_intent ||
                      !!busy
                    }
                    onClick={() =>
                      action("compile", async () => {
                        const data = await request<Obj>("/compile", {
                          method: "POST",
                          body: json({
                            description,
                            trigger_intent: definition.trigger_intent,
                          }),
                        });
                        edit(data.draft);
                        setValidation({
                          ...data.validation,
                          read_back: data.read_back,
                        });
                      })
                    }
                  >
                    <Sparkles /> Fill draft
                  </Button>
                </section>
                <section className="procedure-panel">
                  <div className="procedure-panel-head">
                    <div>
                      <div className="procedure-eyebrow">REVIEW</div>
                      <h2>Validation</h2>
                    </div>
                    <CheckCircle2 size={18} />
                  </div>
                  <Button
                    variant="outline"
                    disabled={!!busy}
                    onClick={() =>
                      action("validate", async () => {
                        await validate();
                      })
                    }
                  >
                    Check draft
                  </Button>
                  {validation && (
                    <>
                      <p>
                        {validation.valid
                          ? "Ready to simulate"
                          : "Changes are needed"}
                      </p>
                      {validation.errors?.map((x: string, i: number) => (
                        <p className="procedure-error-text" key={i}>
                          {x}
                        </p>
                      ))}
                      {validation.warnings?.map((x: string, i: number) => (
                        <p key={i}>{x}</p>
                      ))}
                    </>
                  )}
                </section>
                <section className="procedure-panel">
                  <div className="procedure-eyebrow">READ BACK</div>
                  <h2>In plain words</h2>
                  {validation?.read_back?.length ? (
                    <ol className="procedure-readback">
                      {validation.read_back.map((line: string, i: number) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ol>
                  ) : (
                    <p>
                      Check the draft to see its code-generated description.
                    </p>
                  )}
                </section>
                <section className="procedure-panel">
                  <div className="procedure-eyebrow">RELEASE</div>
                  <h2>Publish readiness</h2>
                  <p>
                    Publishing rechecks every simulation and branch against the
                    saved draft.
                  </p>
                  <Button
                    variant="outline"
                    disabled={locked || dirty || !version || !!busy}
                    onClick={() =>
                      action("preview", async () => {
                        setPreview(
                          await request<Obj>(`${path}/publish-preview`, {
                            method: "POST",
                          }),
                        );
                      })
                    }
                  >
                    Check readiness
                  </Button>
                  {(locked || dirty || !version) && (
                    <p>
                      {locked
                        ? "Create a draft version to publish."
                        : "Save the draft before checking readiness."}
                    </p>
                  )}
                  {preview && (
                    <>
                      <p>
                        {preview.allowed
                          ? "All checks passed."
                          : "Publishing is blocked:"}
                      </p>
                      {preview.reasons.map((r: string) => (
                        <p className="procedure-error-text" key={r}>
                          {r}
                        </p>
                      ))}
                      {preview.uncovered_branches?.map((r: string) => (
                        <p key={r}>Uncovered: {r}</p>
                      ))}
                    </>
                  )}
                  <Button
                    disabled={locked || dirty || !preview?.allowed || !!busy}
                    onClick={() =>
                      action("publish", async () => {
                        await request(`${path}/publish`, { method: "POST" });
                        await load();
                      })
                    }
                  >
                    Publish procedure
                  </Button>
                </section>
              </aside>
            </div>
          </TabsContent>
          <TabsContent value="simulations">
            <div className="procedure-editor-grid">
              <section className="procedure-panel">
                <div className="procedure-eyebrow">SIMULATION LIBRARY</div>
                <h2>Saved scenarios</h2>
                <p>Simulations use fixture data and never call a provider.</p>
                {!version && <p>Save the draft to add simulations.</p>}
                {version?.simulations.map((s) => (
                  <div className="procedure-row" key={s.id}>
                    <span className="procedure-grow">
                      <strong>{s.name}</strong>
                    </span>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => {
                        setSim(s);
                        setSimResult(null);
                      }}
                    >
                      Edit
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={dirty || !!busy}
                      onClick={() =>
                        action("run simulation", async () =>
                          setSimResult(
                            await request<Obj>(
                              `${path}/simulations/${s.id}/run`,
                              { method: "POST" },
                            ),
                          ),
                        )
                      }
                    >
                      <Play /> Run
                    </Button>
                  </div>
                ))}
                {simResult && (
                  <div className="procedure-result">
                    <strong>{simResult.passed ? "Passed" : "Failed"}</strong>
                    <pre>{json(simResult.diff)}</pre>
                    <Trace items={simResult.trace} />
                  </div>
                )}
              </section>
              <section className="procedure-panel">
                <div className="procedure-panel-head">
                  <div>
                    <div className="procedure-eyebrow">SCENARIO</div>
                    <h2>{sim.id ? "Edit simulation" : "New simulation"}</h2>
                  </div>
                  <Button
                    variant="ghost"
                    disabled={locked}
                    onClick={() =>
                      setSim({
                        name: "New simulation",
                        customer_fixture_json: {
                          answers: [],
                          action_outcomes: [],
                        },
                        tool_results_fixture_json: {},
                        expected_json: {
                          branch_path: [],
                          final_step_type: "handoff",
                          proposed_actions: [],
                          executed_actions: [],
                        },
                      })
                    }
                  >
                    New
                  </Button>
                </div>
                {dirty && (
                  <p>Save the procedure draft before changing simulations.</p>
                )}
                <div className="procedure-stack">
                  <Field
                    label="Name"
                    value={sim.name ?? ""}
                    disabled={locked}
                    onChange={(v) => setSim({ ...sim, name: v })}
                  />
                  <JsonField
                    label="Sample customer, answers and action outcomes (JSON)"
                    value={sim.customer_fixture_json}
                    disabled={locked}
                    onChange={(v) =>
                      setSim({ ...sim, customer_fixture_json: v })
                    }
                  />
                  <JsonField
                    label="Tool results by connector.operation (JSON)"
                    value={sim.tool_results_fixture_json}
                    disabled={locked}
                    onChange={(v) =>
                      setSim({ ...sim, tool_results_fixture_json: v })
                    }
                  />
                  <JsonField
                    label="Expected result (JSON)"
                    value={sim.expected_json}
                    disabled={locked}
                    onChange={(v) => setSim({ ...sim, expected_json: v })}
                  />
                  <Button
                    disabled={
                      locked || dirty || !version || !!busy || !sim.name
                    }
                    onClick={() =>
                      action("save simulation", async () => {
                        const body = {
                          name: sim.name,
                          customer_fixture_json: sim.customer_fixture_json,
                          tool_results_fixture_json:
                            sim.tool_results_fixture_json,
                          expected_json: sim.expected_json,
                        };
                        await request(
                          `${path}/simulations${sim.id ? `/${sim.id}` : ""}`,
                          { method: sim.id ? "PUT" : "POST", body: json(body) },
                        );
                        await load();
                        setSim({ ...sim, id: undefined });
                      })
                    }
                  >
                    Save simulation
                  </Button>
                </div>
              </section>
            </div>
          </TabsContent>
          <TabsContent value="test">
            <div className="procedure-editor-grid">
              <section className="procedure-panel">
                <div className="procedure-eyebrow">SANDBOX</div>
                <h2>Test a run</h2>
                <p>
                  Run this draft locally with sample customer answers and tool
                  results. No external writes are made.
                </p>
                <div className="procedure-stack">
                  <JsonField
                    label="Sample customer, answers and action outcomes (JSON)"
                    value={fixture}
                    onChange={setFixture}
                  />
                  <JsonField
                    label="Tool results by connector.operation (JSON)"
                    value={reads}
                    onChange={setReads}
                  />
                  <Button
                    disabled={!!busy}
                    onClick={() => action("test run", runTrace)}
                  >
                    <Play /> Run with trace
                  </Button>
                </div>
              </section>
              <section className="procedure-panel">
                <div className="procedure-eyebrow">LIVE TRACE</div>
                <h2>What happened</h2>
                <Trace items={trace} />
                {result && (
                  <div className="procedure-result">
                    <strong>Run result</strong>
                    <pre>
                      {json({ actual: result.actual, errors: result.errors })}
                    </pre>
                  </div>
                )}
              </section>
            </div>
          </TabsContent>
        </Tabs>
      </motion.div>
    </main>
  );
}
