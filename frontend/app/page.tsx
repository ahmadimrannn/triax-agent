"use client";

import Link from "next/link";
import { ArrowRight, Books, ChartLineUp, GitBranch, ShieldCheck, Sparkle } from "@phosphor-icons/react";
import DotGrid from "@/components/DotGrid";
import { AnimatedShinyText } from "@/components/ui/animated-shiny-text";
import { BentoGrid, BentoGridItem } from "@/components/ui/bento-grid";
import { BorderBeam } from "@/components/ui/border-beam";
import { ShimmerButton } from "@/components/ui/shimmer-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

const FEATURES = [
  {
    title: "Multi-intent triage",
    description: "Splits compound tickets into independent issues before retrieval.",
    icon: <GitBranch size={22} weight="duotone" className="text-sky-600" />,
    className: "md:col-span-2 bg-white/90 border-slate-200",
  },
  {
    title: "Confidence gate",
    description: "Auto-sends only when citations and retrieval distance pass policy.",
    icon: <ShieldCheck size={22} weight="duotone" className="text-emerald-600" />,
    className: "md:col-span-1 bg-white/90 border-slate-200",
  },
  {
    title: "Isolated knowledge base",
    description: "Tenant-scoped pgvector retrieval with atomic re-embedding.",
    icon: <Books size={22} weight="duotone" className="text-indigo-600" />,
    className: "md:col-span-1 bg-white/90 border-slate-200",
  },
  {
    title: "Eval-gated config",
    description: "Every threshold or doc change runs a regression check before going live.",
    icon: <ChartLineUp size={22} weight="duotone" className="text-amber-600" />,
    className: "md:col-span-2 bg-white/90 border-slate-200",
  },
];

export default function LandingPage() {
  return (
    <div className="relative min-h-screen bg-gradient-to-b from-sky-50/70 via-white to-amber-50/40 overflow-hidden">
      <div className="pointer-events-none fixed inset-0 opacity-45">
        <DotGrid
          dotSize={3}
          gap={26}
          baseColor="#cbd5e1"
          activeColor="#0284c7"
          proximity={110}
        />
      </div>

      <header className="relative z-10 max-w-6xl mx-auto px-6 py-5 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Sparkle size={22} weight="duotone" className="text-sky-600" />
          <span className="font-heading text-2xl text-slate-900">Triax</span>
        </div>
        <div className="flex items-center gap-3">
          <Link href="/sign-in">
            <Button variant="ghost" className="text-slate-700">Sign in</Button>
          </Link>
          <Link href="/dashboard">
            <Button className="bg-sky-600 hover:bg-sky-700 text-white">Open Dashboard</Button>
          </Link>
        </div>
      </header>

      <section className="relative z-10 max-w-4xl mx-auto px-6 pt-16 pb-14 text-center">
        <div className="inline-flex items-center rounded-full border border-sky-200 bg-white/90 px-4 py-1.5 mb-6 shadow-xs">
          <AnimatedShinyText className="text-xs text-sky-700">
            Confidence-gated AI customer support
          </AnimatedShinyText>
        </div>

        <h1 className="font-heading text-4xl sm:text-6xl text-slate-900 tracking-tight leading-[1.1] mb-5">
          Accurate replies when confident. Human review when not.
        </h1>

        <p className="text-base sm:text-lg text-slate-600 max-w-xl mx-auto mb-8">
          Triax researches your tenant docs, cites every claim, and holds uncertain drafts before they reach a customer.
        </p>

        <div className="flex flex-wrap items-center justify-center gap-4">
          <Link href="/sign-in">
            <ShimmerButton
              background="#0284c7"
              shimmerColor="#e0f2fe"
              className="px-6 py-3 text-sm font-medium text-white gap-2"
            >
              <span>Launch Console</span>
              <ArrowRight size={16} />
            </ShimmerButton>
          </Link>
          <Link href="/dashboard">
            <Button variant="outline" size="lg" className="bg-white/90 border-slate-200 text-slate-700">
              View Review Queue
            </Button>
          </Link>
        </div>
      </section>

      <section className="relative z-10 max-w-5xl mx-auto px-6 pb-20">
        <div className="relative rounded-2xl border border-slate-200/80 bg-white/75 backdrop-blur-sm p-6 shadow-sm">
          <BorderBeam size={220} duration={10} colorFrom="#0ea5e9" colorTo="#f59e0b" />
          <div className="flex items-center justify-between mb-4">
            <Badge variant="secondary" className="bg-sky-50 text-sky-700 border-sky-200">
              V2 Architecture
            </Badge>
            <span className="text-xs text-slate-500">Gmail · Slack · Webhook</span>
          </div>
          <BentoGrid className="max-w-none md:auto-rows-[11rem]">
            {FEATURES.map((f) => (
              <BentoGridItem
                key={f.title}
                title={<span className="font-heading text-xl text-slate-900">{f.title}</span>}
                description={<span className="text-slate-600 text-sm">{f.description}</span>}
                icon={f.icon}
                className={f.className}
              />
            ))}
          </BentoGrid>
        </div>
      </section>
    </div>
  );
}
