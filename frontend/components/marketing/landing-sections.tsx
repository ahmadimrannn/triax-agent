import Link from "next/link";
import {
  ArrowRight,
  BookOpen,
  Check,
  CheckCircle2,
  FileCheck2,
  GitBranch,
  Lock,
  ShieldAlert,
  ShieldCheck,
  Sliders,
} from "lucide-react";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { BentoGrid, BentoGridItem } from "@/components/ui/bento-grid";
import { BlurFade } from "@/components/ui/blur-fade";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { StickyScroll } from "@/components/ui/sticky-scroll-reveal";
import { ChannelsBeam } from "./channels-beam";

const PROBLEMS = [
  {
    title: "Your queue grows faster than your team",
    body: "Repeat questions about limits, logins, and setup bury the urgent billing and security tickets that actually need a human.",
  },
  {
    title: "Standard AI chatbots guess when they don’t know",
    body: "One hallucinated refund promise or wrong policy link destroys customer trust. Most teams turn auto-reply off after a week.",
  },
  {
    title: "No audit trail when something goes wrong",
    body: "You need to see which document backed every sentence, who approved it, and what changed before any rule goes live.",
  },
];

const HOW_IT_WORKS = [
  {
    title: "1. Read & separate compound tickets",
    description:
      "When a customer asks two unrelated questions in one email, Triax splits them so each issue gets its own search and draft.",
    content: (
      <div className="flex h-full w-full flex-col justify-center gap-2 rounded-xl bg-brand-secondary p-6 text-brand-secondary-foreground">
        <div className="text-xs font-mono opacity-75">Issue 1 · Integration</div>
        <div className="text-sm font-medium">Webhooks returning 429 on bursts</div>
        <div className="mt-2 text-xs font-mono opacity-75">Issue 2 · Billing (Always reviewed)</div>
        <div className="text-sm font-medium">Duplicate charge on March invoice</div>
      </div>
    ),
  },
  {
    title: "2. Find answers only in your docs",
    description:
      "Every workspace has its own isolated knowledge base. Triax retrieves the closest passages from your uploaded guides and policies.",
    content: (
      <div className="flex h-full w-full flex-col justify-center gap-2 rounded-xl bg-primary p-6 text-primary-foreground">
        <div className="text-xs font-mono opacity-80">Knowledge Base · 3 passages matched</div>
        <div className="text-sm font-medium">Rate Limits &amp; Quotas (distance 0.18)</div>
        <div className="text-xs opacity-85">
          Per-minute burst limits apply independently of monthly unit allowances...
        </div>
      </div>
    ),
  },
  {
    title: "3. Draft with exact citations",
    description:
      "Every factual claim must cite a retrieved passage. If a citation doesn’t match, the draft is never auto-sent.",
    content: (
      <div className="flex h-full w-full flex-col justify-center gap-2 rounded-xl border bg-card p-6 text-foreground">
        <div className="text-xs font-medium text-status-success">Grounded · 2 verified citations</div>
        <div className="text-sm">
          Monthly quotas and per-minute burst limits are enforced separately [1][2].
        </div>
      </div>
    ),
  },
  {
    title: "4. Send when safe, hold when not",
    description:
      "A deterministic policy gate checks category rules, citation validity, and match distance. Anything uncertain waits in your Review Queue.",
    content: (
      <div className="flex h-full w-full flex-col justify-center gap-2 rounded-xl bg-brand-secondary p-6 text-brand-secondary-foreground">
        <div className="text-xs font-mono text-brand-accent">Deterministic Policy Gate</div>
        <div className="text-sm font-medium">Auto-send: passes every rule</div>
        <div className="text-sm opacity-80">Human review: held with plain-English reason</div>
      </div>
    ),
  },
];

const FEATURES = [
  {
    title: "Multi-issue triage",
    description: "Splits bundled questions so weak evidence on one issue never hides behind another.",
    icon: <GitBranch className="size-5 text-primary" aria-hidden="true" />,
    className: "md:col-span-2",
  },
  {
    title: "Deterministic confidence gate",
    description: "An LLM never authorizes a send alone. Code enforces distance, citations, and category rules.",
    icon: <ShieldCheck className="size-5 text-primary" aria-hidden="true" />,
    className: "md:col-span-1",
  },
  {
    title: "Isolated per workspace",
    description: "Your documents, tickets, and approvals stay strictly scoped to your tenant.",
    icon: <Lock className="size-5 text-primary" aria-hidden="true" />,
    className: "md:col-span-1",
  },
  {
    title: "Regression-tested settings",
    description: "Every threshold or document update runs an automated check before going live.",
    icon: <Sliders className="size-5 text-primary" aria-hidden="true" />,
    className: "md:col-span-2",
  },
];

const SAFETY_PILLARS = [
  {
    title: "Citations on every claim",
    body: "Every draft references the exact passage it came from so reviewers can verify in seconds.",
    icon: FileCheck2,
  },
  {
    title: "Always-review categories",
    body: "Billing, security, or any category you choose always stops for human sign-off.",
    icon: ShieldAlert,
  },
  {
    title: "Single-use approvals",
    body: "Approving a held draft is atomic in Postgres — double-clicks never send duplicate emails.",
    icon: CheckCircle2,
  },
  {
    title: "Clean knowledge updates",
    body: "Replacing a doc atomically purges old chunks so outdated policies never linger.",
    icon: BookOpen,
  },
];

const FAQS = [
  {
    q: "Will Triax ever send a guess to a customer?",
    a: "No. If retrieved docs are too far away, citations fail validation, or the category is marked always-review, the deterministic gate holds the draft for your team.",
  },
  {
    q: "How long does setup take for a pilot?",
    a: "Upload your help articles (.txt, .pdf, or .docx), connect Slack or Gmail, and start reviewing drafts in the same afternoon.",
  },
  {
    q: "Is our data mixed with other companies?",
    a: "Never. Every database query, vector search, approval token, and usage log is scoped by your tenant ID and verified by automated isolation tests.",
  },
  {
    q: "Can we change which categories require human review?",
    a: "Yes. In Automation Rules you can toggle any category as always-reviewed and adjust the distance threshold, gated by a regression check.",
  },
  {
    q: "What channels are supported?",
    a: "Gmail (threaded email replies), Slack (support channels + Block Kit review cards), and HMAC-signed Webhooks.",
  },
];

export function LandingSections() {
  return (
    <>
      {/* 3. Problem */}
      <section className="mx-auto max-w-6xl px-6 py-20">
        <BlurFade inView>
          <div className="mx-auto max-w-2xl text-center">
            <h2 className="font-heading text-3xl tracking-tight text-foreground sm:text-4xl">
              Why support teams turn off generic AI bots
            </h2>
            <p className="mt-3 text-sm text-muted-foreground sm:text-base">
              Speed without guardrails creates cleanup work. Triax is built for teams that refuse to trade accuracy for automation.
            </p>
          </div>
        </BlurFade>

        <div className="mt-10 grid grid-cols-1 gap-6 md:grid-cols-3">
          {PROBLEMS.map((item, idx) => (
            <BlurFade key={item.title} delay={idx * 0.08} inView>
              <Card className="h-full">
                <CardHeader>
                  <CardTitle className="text-base">{item.title}</CardTitle>
                </CardHeader>
                <CardContent className="text-sm leading-relaxed text-muted-foreground">
                  {item.body}
                </CardContent>
              </Card>
            </BlurFade>
          ))}
        </div>
      </section>

      {/* 4. How it works */}
      <section id="how-it-works" className="border-y bg-muted/30 py-20">
        <div className="mx-auto max-w-6xl px-6">
          <div className="mx-auto mb-10 max-w-2xl text-center">
            <h2 className="font-heading text-3xl tracking-tight text-foreground sm:text-4xl">
              How every ticket moves through Triax
            </h2>
            <p className="mt-3 text-sm text-muted-foreground sm:text-base">
              Four clear steps from inbound message to verified reply.
            </p>
          </div>
          <StickyScroll content={HOW_IT_WORKS} />
        </div>
      </section>

      {/* 5. Features */}
      <section id="features" className="mx-auto max-w-6xl px-6 py-20">
        <div className="mx-auto mb-10 max-w-2xl text-center">
          <h2 className="font-heading text-3xl tracking-tight text-foreground sm:text-4xl">
            Built for accuracy and auditability
          </h2>
        </div>

        <BentoGrid className="max-w-none md:auto-rows-[12rem]">
          {FEATURES.map((f) => (
            <BentoGridItem
              key={f.title}
              title={<span className="text-base font-semibold text-foreground">{f.title}</span>}
              description={<span className="text-sm text-muted-foreground">{f.description}</span>}
              icon={f.icon}
              className={f.className}
            />
          ))}
        </BentoGrid>
      </section>

      {/* 6. Safety & trust */}
      <section className="border-y bg-muted/30 py-20">
        <div className="mx-auto max-w-6xl px-6">
          <div className="mx-auto mb-10 max-w-2xl text-center">
            <h2 className="font-heading text-3xl tracking-tight text-foreground sm:text-4xl">
              Never sends a guess
            </h2>
            <p className="mt-3 text-sm text-muted-foreground sm:text-base">
              Guardrails enforced in code, not just polite prompts.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
            {SAFETY_PILLARS.map((p) => {
              const Icon = p.icon;
              return (
                <Card key={p.title}>
                  <CardHeader>
                    <Icon className="mb-2 size-5 text-primary" aria-hidden="true" />
                    <CardTitle className="text-base">{p.title}</CardTitle>
                  </CardHeader>
                  <CardContent className="text-xs leading-relaxed text-muted-foreground">
                    {p.body}
                  </CardContent>
                </Card>
              );
            })}
          </div>
        </div>
      </section>

      {/* 7. Channels */}
      <section className="mx-auto max-w-6xl px-6 py-20">
        <div className="mx-auto mb-10 max-w-2xl text-center">
          <h2 className="font-heading text-3xl tracking-tight text-foreground sm:text-4xl">
            Works where your customers already write
          </h2>
          <p className="mt-3 text-sm text-muted-foreground sm:text-base">
            Every channel goes through the same policy gate and review queue.
          </p>
        </div>
        <ChannelsBeam />
      </section>

      {/* 8. Pricing */}
      <section id="pricing" className="border-y bg-muted/30 py-20">
        <div className="mx-auto max-w-5xl px-6">
          <div className="mx-auto mb-10 max-w-2xl text-center">
            <h2 className="font-heading text-3xl tracking-tight text-foreground sm:text-4xl">
              Simple pilot pricing
            </h2>
            <p className="mt-3 text-sm text-muted-foreground sm:text-base">
              Start with a guided pilot on your own docs before rolling out auto-send.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Pilot</CardTitle>
                <CardDescription>Validate accuracy on your real tickets.</CardDescription>
                <div className="pt-2 text-3xl font-semibold text-foreground">Contact us</div>
              </CardHeader>
              <CardContent className="space-y-4">
                <ul className="space-y-2 text-sm text-muted-foreground">
                  <li className="flex items-center gap-2"><Check className="size-4 text-primary" /> Dedicated isolated workspace</li>
                  <li className="flex items-center gap-2"><Check className="size-4 text-primary" /> Knowledge base ingestion &amp; Review Queue</li>
                  <li className="flex items-center gap-2"><Check className="size-4 text-primary" /> Gmail, Slack, or Webhook channel</li>
                </ul>
                <Button className="w-full" render={<Link href="/sign-up" />}>
                  Start a pilot
                </Button>
              </CardContent>
            </Card>

            <Card className="border-primary/40">
              <CardHeader>
                <CardTitle>Team</CardTitle>
                <CardDescription>For support teams running live auto-send.</CardDescription>
                <div className="pt-2 text-3xl font-semibold text-foreground">Custom</div>
              </CardHeader>
              <CardContent className="space-y-4">
                <ul className="space-y-2 text-sm text-muted-foreground">
                  <li className="flex items-center gap-2"><Check className="size-4 text-primary" /> Everything in Pilot</li>
                  <li className="flex items-center gap-2"><Check className="size-4 text-primary" /> Custom category rules &amp; eval gating</li>
                  <li className="flex items-center gap-2"><Check className="size-4 text-primary" /> Token &amp; cost reporting per period</li>
                </ul>
                <Button variant="outline" className="w-full" render={<Link href="/sign-up" />}>
                  Talk to us
                </Button>
              </CardContent>
            </Card>
          </div>
        </div>
      </section>

      {/* 9. FAQ */}
      <section className="mx-auto max-w-3xl px-6 py-20">
        <h2 className="mb-8 text-center font-heading text-3xl tracking-tight text-foreground sm:text-4xl">
          Frequently asked questions
        </h2>
        <Accordion className="w-full">
          {FAQS.map((item, idx) => (
            <AccordionItem key={idx} value={`faq-${idx}`}>
              <AccordionTrigger className="text-left text-sm font-medium">
                {item.q}
              </AccordionTrigger>
              <AccordionContent className="text-sm leading-relaxed text-muted-foreground">
                {item.a}
              </AccordionContent>
            </AccordionItem>
          ))}
        </Accordion>
      </section>

      {/* 10. Final CTA */}
      <section className="mx-auto max-w-4xl px-6 pb-20">
        <Card className="bg-brand-secondary text-brand-secondary-foreground">
          <CardContent className="flex flex-col items-center justify-between gap-6 p-8 text-center sm:flex-row sm:text-left">
            <div>
              <h2 className="font-heading text-2xl sm:text-3xl">
                Ready to test Triax on your own docs?
              </h2>
              <p className="mt-1 text-sm opacity-80">
                Create a workspace and run your first ticket through the gate in minutes.
              </p>
            </div>
            <Button size="lg" render={<Link href="/sign-up" />} className="shrink-0 gap-2">
              Start a pilot
              <ArrowRight className="size-4" aria-hidden="true" />
            </Button>
          </CardContent>
        </Card>
      </section>
    </>
  );
}
