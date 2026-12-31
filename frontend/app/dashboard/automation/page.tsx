"use client";

import { useState } from "react";
import {
  AlertTriangle,
  AudioLines,
  BellRing,
  CheckCircle2,
  Layers3,
  PackageCheck,
  Plus,
  Save,
  ShieldCheck,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { toast } from "sonner";
import {
  Bar,
  BarChart,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { AppSelect } from "@/components/ui/app-select";
import { Skeleton } from "@/components/ui/skeleton";
import { Slider } from "@/components/ui/slider";
import { useConfig, useUpdateConfig } from "@/lib/api/queries";
import type { EvalRun, TenantConfig } from "@/lib/api/types";

export default function AutomationPage() {
  const cfgQuery = useConfig();
  const updateMutation = useUpdateConfig();

  const [edits, setEdits] = useState<TenantConfig | null>(null);
  const [newCategory, setNewCategory] = useState("");
  const [section, setSection] = useState<
    "gate" | "categories" | "voice" | "escalation" | "order" | "retrieval"
  >("categories");
  const [vipText, setVipText] = useState<string | null>(null);
  const [keywordText, setKeywordText] = useState<string | null>(null);
  const [bannedText, setBannedText] = useState<string | null>(null);
  const [sampleText, setSampleText] = useState<string | null>(null);
  const [promotionConfirmation, setPromotionConfirmation] = useState("");
  const [orderConnectors, setOrderConnectors] = useState<string | null>(null);
  const [billingConnectors, setBillingConnectors] = useState<string | null>(
    null,
  );
  const [evalFeedback, setEvalFeedback] = useState<{
    passed: boolean;
    message: string;
    evalRun?: EvalRun;
  } | null>(null);

  const draft = edits ?? cfgQuery.data ?? null;
  const autonomyCounts = (["shadow", "suggest", "auto"] as const).map(
    (mode) => ({
      mode,
      count: (draft?.categories ?? []).filter(
        (category) =>
          (draft?.category_autonomy?.[category] ?? "shadow") === mode,
      ).length,
    }),
  );

  const chartColors = [
    "var(--rules-chart-shadow)",
    "var(--rules-chart-suggest)",
    "var(--rules-chart-auto)",
    "var(--rules-chart-blue)",
    "var(--rules-chart-rose)",
  ];
  const countList = (text: string | null, saved: string[] | undefined) =>
    text === null
      ? (saved ?? []).length
      : text
          .split(",")
          .map((value) => value.trim())
          .filter(Boolean).length;
  const orderCategories = Array.from(
    new Set(["order_status", ...(draft?.categories ?? [])]),
  );
  const orderCounts = (["shadow", "suggest", "auto"] as const).map((mode) => ({
    label: mode,
    value: orderCategories.filter(
      (category) => (draft?.category_autonomy?.[category] ?? "shadow") === mode,
    ).length,
  }));
  const ruleChart =
    section === "categories" || section === "order"
      ? {
          title: "Autonomy by category",
          description: "Configured modes for the current categories.",
          data:
            section === "order"
              ? orderCounts
              : autonomyCounts.map((item) => ({
                  label: item.mode,
                  value: item.count,
                })),
        }
      : section === "voice"
        ? {
            title: "Required lines by language",
            description: "Non-empty required lines for each enabled language.",
            data: (draft?.enabled_languages ?? []).map((lang) => ({
              label: lang,
              value: (
                draft?.language_styles?.[lang]?.required_lines ?? []
              ).filter((line) => line.trim()).length,
            })),
          }
        : section === "escalation"
          ? {
              title: "Escalation conditions",
              description: "Configured sender identities and keywords.",
              data: [
                {
                  label: "Senders",
                  value: countList(vipText, draft?.vip_senders),
                },
                {
                  label: "Keywords",
                  value: countList(keywordText, draft?.escalation_keywords),
                },
              ],
            }
          : {
              title: "Distance limits",
              description:
                "Maximum cited distance for auto-send and the retrieval distance limit.",
              data: [
                {
                  label: "Auto-send",
                  value: draft?.auto_send_max_distance ?? 0,
                },
                {
                  label: "Retrieval",
                  value: draft?.retrieval_max_distance ?? 0,
                },
              ],
            };

  const isDirty =
    vipText !== null ||
    keywordText !== null ||
    bannedText !== null ||
    sampleText !== null ||
    orderConnectors !== null ||
    billingConnectors !== null ||
    (Boolean(edits && cfgQuery.data) &&
      JSON.stringify(edits) !== JSON.stringify(cfgQuery.data));

  function toggleAlwaysReview(cat: string) {
    if (!draft) return;
    const exists = draft.never_auto_send_categories.includes(cat);
    const next = exists
      ? draft.never_auto_send_categories.filter((c) => c !== cat)
      : [...draft.never_auto_send_categories, cat];
    setEdits({ ...draft, never_auto_send_categories: next });
  }

  function addCategory() {
    if (!draft) return;
    const clean = newCategory.trim().toLowerCase().replace(/\s+/g, "_");
    if (!clean || draft.categories.includes(clean)) return;
    setEdits({ ...draft, categories: [...draft.categories, clean] });
    setNewCategory("");
  }

  function removeCategory(cat: string) {
    if (!draft) return;
    setEdits({
      ...draft,
      categories: draft.categories.filter((c) => c !== cat),
      never_auto_send_categories: draft.never_auto_send_categories.filter(
        (c) => c !== cat,
      ),
    });
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (!draft) return;
    setEvalFeedback(null);
    const incompleteLanguage = draft.enabled_languages.find((lang) => {
      const style = draft.language_styles[lang];
      return (
        style &&
        [
          style.greeting,
          style.greeting_no_name,
          style.sign_off,
          style.sign_off_no_name,
        ].some((value) => !value.trim())
      );
    });
    if (incompleteLanguage) {
      setSection("voice");
      setEvalFeedback({
        passed: false,
        message: `Complete the required ${incompleteLanguage} greeting and sign-off fields before saving.`,
      });
      return;
    }
    try {
      const list = (text: string) =>
        text
          .split(",")
          .map((value) => value.trim())
          .filter(Boolean);
      const res = await updateMutation.mutateAsync({
        cfg: {
          ...draft,
          intent_connector_map: {
            ...draft.intent_connector_map,
            ...(orderConnectors !== null
              ? { order_status: list(orderConnectors) }
              : {}),
            ...(billingConnectors !== null
              ? { billing: list(billingConnectors) }
              : {}),
          },
          ...(vipText !== null ? { vip_senders: list(vipText) } : {}),
          ...(keywordText !== null
            ? { escalation_keywords: list(keywordText) }
            : {}),
          ...(bannedText !== null ? { banned_words: list(bannedText) } : {}),
          ...(sampleText !== null
            ? {
                style_samples: sampleText
                  .split("\n")
                  .map((value) => value.trim())
                  .filter(Boolean),
              }
            : {}),
        },
        confirmation: promotionConfirmation,
      });
      setEdits(null);
      setVipText(null);
      setKeywordText(null);
      setBannedText(null);
      setSampleText(null);
      setOrderConnectors(null);
      setBillingConnectors(null);
      setEvalFeedback({
        passed: true,
        message: `Saved! Eval passed (${res.eval_run.candidate_correct} correct, ${res.eval_run.candidate_wrong} wrong).`,
        evalRun: res.eval_run,
      });
      toast.success("Automation rules updated.");
    } catch (err) {
      const msg =
        err instanceof Error
          ? err.message
          : "Config blocked by regression eval.";
      setEvalFeedback({ passed: false, message: msg });
      toast.error(msg);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Rules"
        description="Control when Triax auto-sends vs. holds for human review. Every change is tested against your eval set first."
        actions={
          isDirty ? (
            <Badge variant="secondary">Unsaved changes</Badge>
          ) : undefined
        }
      />

      {cfgQuery.isError && (
        <ErrorState
          message={cfgQuery.error.message}
          onRetry={() => cfgQuery.refetch()}
        />
      )}

      {evalFeedback && (
        <Alert
          variant={evalFeedback.passed ? "default" : "destructive"}
          className="bg-card"
        >
          {evalFeedback.passed ? (
            <CheckCircle2
              className="size-4 text-status-success"
              aria-hidden="true"
            />
          ) : (
            <AlertTriangle className="size-4" aria-hidden="true" />
          )}
          <AlertTitle>
            {evalFeedback.passed ? "Regression check passed" : "Update blocked"}
          </AlertTitle>
          <AlertDescription>{evalFeedback.message}</AlertDescription>
        </Alert>
      )}

      {cfgQuery.isPending || !draft ? (
        <Skeleton className="h-96 rounded-xl" />
      ) : (
        <div className="rules-layout">
          <nav
            className="rules-sidebar dashboard-section-nav"
            aria-label="Rule sections"
          >
            <div className="rules-sidebar-intro">
              <h2>Rules</h2>
              <p>Control how Triax understands and routes support requests.</p>
            </div>
            {(
              [
                { id: "gate", label: "Gate", icon: ShieldCheck },
                { id: "categories", label: "Categories", icon: Layers3 },
                { id: "voice", label: "Voice and language", icon: AudioLines },
                { id: "escalation", label: "Escalation", icon: BellRing },
                { id: "order", label: "Order status", icon: PackageCheck },
                { id: "retrieval", label: "Advanced", icon: SlidersHorizontal },
              ] as const
            ).map((item) => (
              <button
                type="button"
                key={item.id}
                aria-current={section === item.id ? "page" : undefined}
                onClick={() => setSection(item.id)}
              >
                <item.icon aria-hidden="true" />
                {item.label}
              </button>
            ))}
          </nav>
          <form
            id="rules-form"
            onSubmit={handleSave}
            className="rules-form space-y-6"
          >
            <Card id="rule-order" hidden={section !== "order"}>
              <CardHeader>
                <CardTitle>Order status and autonomy</CardTitle>
                <CardDescription>
                  Choose how Triax handles each category, then configure the
                  order-status sources.
                </CardDescription>
              </CardHeader>
              <CardContent className="rules-order-content">
                <section className="rules-order-section">
                  <div>
                    <h3>Category autonomy</h3>
                    <p>
                      Shadow observes, suggest requires review, and auto can
                      send when the safety checks pass.
                    </p>
                  </div>
                  <div className="rules-autonomy-grid">
                    {[
                      "order_status",
                      ...draft.categories.filter(
                        (category) => category !== "order_status",
                      ),
                    ].map((category) => (
                      <div className="rules-autonomy-field" key={category}>
                        <span
                          id={`autonomy-label-${category}`}
                          className="rules-autonomy-name"
                        >
                          {category.replaceAll("_", " ")}
                        </span>
                        <AppSelect
                          label={`${category.replaceAll("_", " ")} autonomy`}
                          value={
                            draft.category_autonomy?.[category] ?? "shadow"
                          }
                          options={[
                            { value: "shadow", label: "Shadow" },
                            { value: "suggest", label: "Suggest" },
                            { value: "auto", label: "Auto" },
                          ]}
                          onChange={(value) =>
                            setEdits({
                              ...draft,
                              category_autonomy: {
                                ...draft.category_autonomy,
                                [category]: value as
                                  "shadow" | "suggest" | "auto",
                              },
                            })
                          }
                        />
                      </div>
                    ))}
                  </div>
                </section>
                <section className="rules-order-section">
                  <div>
                    <h3>Order timing and sources</h3>
                    <p>
                      Set when an order is late and which connectors can supply
                      context.
                    </p>
                  </div>
                  <div className="rules-order-fields">
                    <label>
                      <span>Days after carrier estimate</span>
                      <Input
                        type="number"
                        min={0}
                        max={30}
                        value={draft.late_after_days ?? 3}
                        onChange={(e) =>
                          setEdits({
                            ...draft,
                            late_after_days: Number(e.target.value),
                          })
                        }
                      />
                    </label>
                    <label>
                      <span>
                        Order status connectors{" "}
                        <span className="text-muted-foreground">
                          (comma separated)
                        </span>
                      </span>
                      <Input
                        value={
                          orderConnectors ??
                          (draft.intent_connector_map?.order_status ?? []).join(
                            ", ",
                          )
                        }
                        onChange={(e) => setOrderConnectors(e.target.value)}
                      />
                    </label>
                    <label>
                      <span>
                        Billing connectors{" "}
                        <span className="text-muted-foreground">
                          (comma separated)
                        </span>
                      </span>
                      <Input
                        value={
                          billingConnectors ??
                          (draft.intent_connector_map?.billing ?? []).join(", ")
                        }
                        onChange={(e) => setBillingConnectors(e.target.value)}
                      />
                    </label>
                  </div>
                </section>
                <section className="rules-order-section">
                  <div>
                    <h3>Early promotion confirmation</h3>
                    <p>
                      Provide the required confirmation when promoting order
                      status early.
                    </p>
                  </div>
                  <label className="rules-order-confirmation">
                    <span className="sr-only">
                      Early promotion confirmation
                    </span>
                    <Input
                      value={promotionConfirmation}
                      onChange={(e) => setPromotionConfirmation(e.target.value)}
                      placeholder="PROMOTE order_status TO auto"
                    />
                  </label>
                </section>
              </CardContent>
            </Card>
            <Card id="rule-voice" hidden={section !== "voice"}>
              <CardHeader>
                <CardTitle>Language and brand voice</CardTitle>
                <CardDescription>
                  Each enabled language needs a greeting, sign-off and required
                  lines.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <Alert>
                  <AlertTriangle className="size-4" aria-hidden="true" />
                  <AlertTitle>Non-English replies require review</AlertTitle>
                  <AlertDescription>
                    Non-English auto-send is off by default. Enable it below
                    only after reviewing your language settings and phrase
                    lists.
                    <label className="mt-2 flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={draft.auto_send_non_english}
                        onChange={(e) =>
                          setEdits({
                            ...draft,
                            auto_send_non_english: e.target.checked,
                          })
                        }
                      />
                      Enable non-English auto-send
                    </label>
                  </AlertDescription>
                </Alert>
                <fieldset className="flex flex-wrap gap-4">
                  <legend>Enabled languages</legend>
                  {["en", "es", "hi", "ur", "roman_ur"].map((lang) => (
                    <label key={lang} className="flex items-center gap-1">
                      <input
                        type="checkbox"
                        checked={draft.enabled_languages.includes(lang)}
                        onChange={(e) => {
                          const enabled = e.target.checked
                            ? [...draft.enabled_languages, lang]
                            : draft.enabled_languages.filter((x) => x !== lang);
                          const styles = { ...draft.language_styles };
                          if (!styles[lang])
                            styles[lang] = {
                              greeting: "",
                              greeting_no_name: "",
                              sign_off: "",
                              sign_off_no_name: "",
                              required_lines: [],
                            };
                          setEdits({
                            ...draft,
                            enabled_languages: enabled,
                            language_styles: styles,
                          });
                        }}
                      />
                      {lang}
                    </label>
                  ))}
                </fieldset>
                <div className="rules-voice-selects">
                  <div>
                    <span>Knowledge base language</span>
                    <AppSelect
                      label="Knowledge base language"
                      value={draft.kb_language}
                      onChange={(value) =>
                        setEdits({ ...draft, kb_language: value })
                      }
                      options={["en", "es", "hi", "ur", "roman_ur"].map(
                        (value) => ({ value, label: value }),
                      )}
                    />
                  </div>
                  <div>
                    <span>Tone</span>
                    <AppSelect
                      label="Tone"
                      value={draft.tone || "professional"}
                      onChange={(value) => setEdits({ ...draft, tone: value })}
                      options={[
                        "friendly",
                        "professional",
                        "warm",
                        "direct",
                      ].map((value) => ({ value, label: value }))}
                    />
                  </div>
                  <div>
                    <span>Formality</span>
                    <AppSelect
                      label="Formality"
                      value={draft.formality}
                      onChange={(value) =>
                        setEdits({ ...draft, formality: value })
                      }
                      options={["casual", "neutral", "formal"].map((value) => ({
                        value,
                        label: value,
                      }))}
                    />
                  </div>
                </div>
                {draft.enabled_languages.map((lang) => {
                  const style = draft.language_styles[lang];
                  if (!style) return null;
                  return (
                    <fieldset
                      key={lang}
                      className="space-y-2 rounded border p-3"
                    >
                      <legend>{lang} style</legend>
                      {(
                        [
                          "greeting",
                          "greeting_no_name",
                          "sign_off",
                          "sign_off_no_name",
                        ] as const
                      ).map((field) => (
                        <label key={field} className="block">
                          {field.replaceAll("_", " ")}
                          <Input
                            required={section === "voice"}
                            value={style[field]}
                            onChange={(e) =>
                              setEdits({
                                ...draft,
                                language_styles: {
                                  ...draft.language_styles,
                                  [lang]: { ...style, [field]: e.target.value },
                                },
                              })
                            }
                          />
                        </label>
                      ))}
                      <label className="block">
                        Required lines, one per line
                        <textarea
                          className="w-full rounded border p-2"
                          value={style.required_lines.join("\n")}
                          onChange={(e) =>
                            setEdits({
                              ...draft,
                              language_styles: {
                                ...draft.language_styles,
                                [lang]: {
                                  ...style,
                                  required_lines: e.target.value.split("\n"),
                                },
                              },
                            })
                          }
                        />
                      </label>
                      {(
                        [
                          "greeting",
                          "out_of_scope",
                          "clarifying_question",
                          "rejected_issue_line",
                        ] as const
                      ).map((kind) => (
                        <label key={kind} className="block">
                          Optional {kind.replaceAll("_", " ")} reply override
                          <Input
                            value={
                              draft.language_template_overrides?.[lang]?.[
                                kind
                              ] ?? ""
                            }
                            onChange={(e) =>
                              setEdits({
                                ...draft,
                                language_template_overrides: {
                                  ...draft.language_template_overrides,
                                  [lang]: {
                                    ...draft.language_template_overrides?.[
                                      lang
                                    ],
                                    [kind]: e.target.value,
                                  },
                                },
                              })
                            }
                          />
                        </label>
                      ))}
                    </fieldset>
                  );
                })}
                <label className="block">
                  Maximum reply words
                  <Input
                    type="number"
                    min={1}
                    max={5000}
                    value={draft.max_reply_words}
                    onChange={(e) =>
                      setEdits({
                        ...draft,
                        max_reply_words: Number(e.target.value),
                      })
                    }
                  />
                </label>
                <label className="block">
                  Banned words or phrases, separated by commas
                  <Input
                    value={bannedText ?? draft.banned_words.join(", ")}
                    onChange={(e) => setBannedText(e.target.value)}
                  />
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={draft.emoji_allowed}
                    onChange={(e) =>
                      setEdits({ ...draft, emoji_allowed: e.target.checked })
                    }
                  />
                  Allow emoji
                </label>
                <label className="block">
                  Style samples, one per line (up to five)
                  <textarea
                    className="w-full rounded border p-2"
                    value={sampleText ?? draft.style_samples.join("\n")}
                    onChange={(e) => setSampleText(e.target.value)}
                  />
                </label>
              </CardContent>
            </Card>
            <Card id="rule-escalation" hidden={section !== "escalation"}>
              <CardHeader>
                <CardTitle>Inbound escalation</CardTitle>
                <CardDescription>
                  Matching tickets require human review.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <Field>
                  <FieldLabel htmlFor="inbound-vip">
                    VIP sender emails or channel IDs
                  </FieldLabel>
                  <Input
                    id="inbound-vip"
                    value={vipText ?? (draft.vip_senders ?? []).join(", ")}
                    onChange={(event) => setVipText(event.target.value)}
                  />
                  <FieldDescription>
                    Separate complete sender identities with commas.
                  </FieldDescription>
                </Field>
                <Field>
                  <FieldLabel htmlFor="inbound-keywords">
                    Escalation keywords
                  </FieldLabel>
                  <Input
                    id="inbound-keywords"
                    value={
                      keywordText ??
                      (draft.escalation_keywords ?? []).join(", ")
                    }
                    onChange={(event) => setKeywordText(event.target.value)}
                  />
                  <FieldDescription>
                    Separate words or phrases with commas.
                  </FieldDescription>
                </Field>
              </CardContent>
            </Card>
            <Card id="rule-gate" hidden={section !== "gate"}>
              <CardHeader>
                <CardTitle className="text-base">
                  Auto-send safety threshold
                </CardTitle>
                <CardDescription>
                  Maximum cosine distance allowed on cited chunks before holding
                  for review.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex items-center justify-between text-sm">
                  <span className="font-medium">Max cited distance</span>
                  <Input
                    aria-label="Maximum cited distance"
                    type="number"
                    min={0.1}
                    max={1}
                    step={0.05}
                    className="w-24"
                    value={draft.auto_send_max_distance}
                    onChange={(event) => {
                      const value = Number(event.target.value);
                      if (Number.isFinite(value))
                        setEdits({ ...draft, auto_send_max_distance: value });
                    }}
                  />
                </div>
                <Slider
                  value={[draft.auto_send_max_distance]}
                  min={0.1}
                  max={1.0}
                  step={0.05}
                  onValueChange={(v) =>
                    setEdits({
                      ...draft,
                      auto_send_max_distance: Array.isArray(v) ? v[0] : v,
                    })
                  }
                />
                <p className="text-xs text-muted-foreground">
                  Replies are held when a cited match is farther than{" "}
                  {draft.auto_send_max_distance.toFixed(2)}. Lower values hold
                  more replies.
                </p>
              </CardContent>
            </Card>

            <Card id="rule-categories" hidden={section !== "categories"}>
              <CardHeader>
                <CardTitle className="text-base">
                  Always review these categories
                </CardTitle>
                <CardDescription>
                  Selected categories will never auto-send, even with a perfect
                  citation score.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-5">
                <div className="rules-category-grid">
                  {draft.categories.map((cat) => (
                    <label key={cat} className="rules-category-option">
                      <input
                        type="checkbox"
                        checked={draft.never_auto_send_categories.includes(cat)}
                        onChange={() => toggleAlwaysReview(cat)}
                      />
                      <span className="capitalize">
                        {cat.replaceAll("_", " ")}
                      </span>
                    </label>
                  ))}
                </div>

                <div className="border-t pt-4">
                  <Field>
                    <FieldLabel htmlFor="new-cat">Category taxonomy</FieldLabel>
                    <FieldDescription>
                      Add or remove categories used by triage.
                    </FieldDescription>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {draft.categories.map((cat) => (
                        <Badge
                          key={cat}
                          variant="secondary"
                          className="gap-1 pr-1"
                        >
                          {cat}
                          <button
                            type="button"
                            onClick={() => removeCategory(cat)}
                            aria-label={`Remove ${cat}`}
                            className="rounded-md p-0.5 hover:bg-muted"
                          >
                            <X className="size-3" />
                          </button>
                        </Badge>
                      ))}
                    </div>
                    <div className="mt-2 flex max-w-xs gap-2">
                      <Input
                        id="new-cat"
                        value={newCategory}
                        onChange={(e) => setNewCategory(e.target.value)}
                        placeholder="Add category..."
                      />
                      <Button
                        type="button"
                        variant="outline"
                        onClick={addCategory}
                        className="gap-1"
                      >
                        <Plus className="size-4" aria-hidden="true" />
                        Add
                      </Button>
                    </div>
                  </Field>
                </div>
              </CardContent>
            </Card>

            <Card id="rule-retrieval" hidden={section !== "retrieval"}>
              <CardContent className="pt-2">
                <Accordion>
                  <AccordionItem value="advanced" className="border-0">
                    <AccordionTrigger className="text-sm font-medium">
                      Advanced retrieval settings
                    </AccordionTrigger>
                    <AccordionContent className="grid grid-cols-1 gap-6 pt-3 md:grid-cols-2">
                      <div className="space-y-2">
                        <div className="flex justify-between text-sm">
                          <span>Retrieval max distance</span>
                          <span className="font-mono tabular-nums">
                            {draft.retrieval_max_distance.toFixed(2)}
                          </span>
                        </div>
                        <Slider
                          value={[draft.retrieval_max_distance]}
                          min={0.2}
                          max={1.0}
                          step={0.05}
                          onValueChange={(v) =>
                            setEdits({
                              ...draft,
                              retrieval_max_distance: Array.isArray(v)
                                ? v[0]
                                : v,
                            })
                          }
                        />
                      </div>
                      <div className="space-y-2">
                        <div className="flex justify-between text-sm">
                          <span>Retrieval top-K chunks</span>
                          <span className="font-mono tabular-nums">
                            {draft.retrieval_top_k}
                          </span>
                        </div>
                        <Slider
                          value={[draft.retrieval_top_k]}
                          min={1}
                          max={15}
                          step={1}
                          onValueChange={(v) =>
                            setEdits({
                              ...draft,
                              retrieval_top_k: Array.isArray(v) ? v[0] : v,
                            })
                          }
                        />
                      </div>
                    </AccordionContent>
                  </AccordionItem>
                </Accordion>
              </CardContent>
            </Card>

            <div className="rules-save-bar">
              <span>
                {isDirty
                  ? "You have unsaved changes"
                  : "Changes are checked against your eval set before saving."}
              </span>
              <div>
                {isDirty && (
                  <Button
                    variant="outline"
                    type="button"
                    onClick={() => {
                      setEdits(null);
                      setVipText(null);
                      setKeywordText(null);
                      setBannedText(null);
                      setSampleText(null);
                      setOrderConnectors(null);
                      setBillingConnectors(null);
                      setPromotionConfirmation("");
                    }}
                  >
                    Discard
                  </Button>
                )}{" "}
                <Button
                  type="submit"
                  disabled={updateMutation.isPending}
                  className="gap-2"
                >
                  <Save className="size-4" aria-hidden="true" />
                  {updateMutation.isPending ? "Checking..." : "Save changes"}
                </Button>
              </div>
            </div>
          </form>
          <aside className="rules-context dashboard-panel">
            <p className="rules-context-eyebrow">
              {isDirty ? "DRAFT SETTINGS" : "CURRENT SETTINGS"}
            </p>
            <h2>{ruleChart.title}</h2>
            <p>{ruleChart.description}</p>
            {ruleChart.data.length ? (
              <>
                <div
                  className="rules-context-chart"
                  style={{ height: 190, minWidth: 0, marginTop: 18 }}
                  role="img"
                  aria-label={`${ruleChart.title}: ${ruleChart.data.map((item) => `${item.label} ${item.value}`).join(", ")}`}
                >
                  <ResponsiveContainer
                    width="100%"
                    height="100%"
                    initialDimension={{ width: 240, height: 190 }}
                  >
                    <BarChart
                      data={ruleChart.data}
                      margin={{ top: 12, right: 4, left: -24, bottom: 0 }}
                    >
                      <XAxis
                        dataKey="label"
                        tickLine={false}
                        axisLine={false}
                        fontSize={11}
                      />
                      <YAxis
                        allowDecimals={
                          section === "gate" || section === "retrieval"
                        }
                        domain={
                          section === "gate" || section === "retrieval"
                            ? [0, 1]
                            : [0, "auto"]
                        }
                        tickLine={false}
                        axisLine={false}
                        fontSize={11}
                      />
                      <Tooltip />
                      <Bar
                        dataKey="value"
                        name="Value"
                        radius={[5, 5, 0, 0]}
                        isAnimationActive={false}
                      >
                        {ruleChart.data.map((item, index) => (
                          <Cell
                            key={item.label}
                            fill={chartColors[index % chartColors.length]}
                          />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                <ul className="rules-chart-legend">
                  {ruleChart.data.map((item, index) => (
                    <li key={item.label}>
                      <span
                        className="rules-chart-dot"
                        style={{
                          backgroundColor:
                            chartColors[index % chartColors.length],
                        }}
                        aria-hidden="true"
                      />
                      <span>{item.label.replaceAll("_", " ")}</span>
                      <span>{item.value}</span>
                    </li>
                  ))}
                </ul>
              </>
            ) : (
              <p>No enabled languages to display.</p>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
