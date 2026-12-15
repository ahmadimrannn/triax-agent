"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ArrowRight, CheckCircle2, ShieldAlert } from "lucide-react";
import { AnimatedShinyText } from "@/components/ui/animated-shiny-text";
import { Badge } from "@/components/ui/badge";
import { BorderBeam } from "@/components/ui/border-beam";
import { Button } from "@/components/ui/button";

const DotGrid = dynamic(() => import("@/components/DotGrid"), { ssr: false });

export function HeroSection() {
  const heroRef = useRef<HTMLElement | null>(null);
  const [showBg, setShowBg] = useState(false);

  useEffect(() => {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) return;

    const el = heroRef.current;
    if (!el) return;

    const observer = new IntersectionObserver(
      ([entry]) => setShowBg(entry.isIntersecting),
      { threshold: 0.05 }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return (
    <section
      ref={heroRef}
      className="relative overflow-hidden border-b bg-background pt-28 pb-20"
    >
      {showBg && (
        <div className="pointer-events-none absolute inset-0 opacity-35" aria-hidden="true">
          <DotGrid
            dotSize={3}
            gap={28}
            baseColor="#cbd5e1"
            activeColor="#06B6D4"
            proximity={100}
          />
        </div>
      )}

      <div className="relative z-10 mx-auto max-w-5xl px-6 text-center">
        <div className="mb-6 inline-flex items-center rounded-full border bg-card px-4 py-1.5 shadow-xs">
          <AnimatedShinyText className="text-xs font-medium text-primary">
            Confidence-gated AI customer support
          </AnimatedShinyText>
        </div>

        <h1 className="mx-auto max-w-3xl font-heading text-4xl tracking-tight text-foreground sm:text-6xl">
          Accurate replies when confident. Human review when not.
        </h1>

        <p className="mx-auto mt-5 max-w-xl text-base text-muted-foreground sm:text-lg">
          Triax reads incoming tickets, cites your own documentation for every claim, and holds anything uncertain for your team before a customer ever sees it.
        </p>

        <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
          <Button size="lg" render={<Link href="/sign-up" />} className="gap-2">
            Start a pilot
            <ArrowRight className="size-4" aria-hidden="true" />
          </Button>
          <Button size="lg" variant="outline" render={<Link href="/#how-it-works" />}>
            See how it works
          </Button>
        </div>

        {/* Product frame preview with a single BorderBeam */}
        <div className="relative mx-auto mt-14 max-w-4xl overflow-hidden rounded-2xl border bg-card p-4 text-left shadow-sm sm:p-6">
          <BorderBeam size={240} duration={12} colorFrom="#4F46E5" colorTo="#06B6D4" />
          <div className="mb-4 flex items-center justify-between border-b pb-3 text-xs text-muted-foreground">
            <span className="font-medium text-foreground">Review Queue · Live Policy Gate</span>
            <span>Gmail · Slack · Webhook</span>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <div className="space-y-2 rounded-xl border bg-muted/30 p-3">
              <div className="flex items-center justify-between text-xs">
                <Badge variant="destructive">Critical</Badge>
                <span className="text-muted-foreground">4m ago</span>
              </div>
              <p className="text-xs font-medium text-foreground">
                &ldquo;We were charged twice on our March invoice and need a refund.&rdquo;
              </p>
              <p className="text-[11px] text-status-warning">Held: Billing always reviewed</p>
            </div>

            <div className="space-y-2 rounded-xl border bg-background p-3 md:col-span-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-muted-foreground">Proposed reply</span>
                <Badge className="gap-1 border-status-success/30 bg-status-success/15 text-status-success">
                  <CheckCircle2 className="size-3" aria-hidden="true" />
                  Grounded · 2 citations
                </Badge>
              </div>
              <p className="text-sm leading-relaxed text-foreground">
                I see the duplicate charge on your March invoice. Per our refund policy [1], duplicate charges are refunded in full within 3–5 business days once confirmed by billing [2].
              </p>
              <div className="flex items-center justify-between pt-2 text-xs text-muted-foreground">
                <span className="inline-flex items-center gap-1 text-status-warning">
                  <ShieldAlert className="size-3.5" aria-hidden="true" />
                  Waiting for human approval before sending
                </span>
                <span className="font-mono">A = Approve · R = Reject</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
