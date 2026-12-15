"use client";

import { useRef } from "react";
import { CheckCircle2, Mail, MessageSquare, ShieldAlert, ShieldCheck, Webhook } from "lucide-react";
import { AnimatedBeam } from "@/components/ui/animated-beam";

export function ChannelsBeam() {
  const containerRef = useRef<HTMLDivElement>(null);
  const gmailRef = useRef<HTMLDivElement>(null);
  const slackRef = useRef<HTMLDivElement>(null);
  const webhookRef = useRef<HTMLDivElement>(null);
  const hubRef = useRef<HTMLDivElement>(null);
  const autoRef = useRef<HTMLDivElement>(null);
  const reviewRef = useRef<HTMLDivElement>(null);

  return (
    <div
      ref={containerRef}
      className="relative mx-auto flex h-72 w-full max-w-3xl items-center justify-between overflow-hidden rounded-2xl border bg-card px-6 py-8 sm:px-12"
    >
      <div className="z-10 flex flex-col gap-5">
        <div ref={gmailRef} className="flex items-center gap-2 rounded-lg border bg-background px-3 py-2 text-xs font-medium shadow-xs">
          <Mail className="size-4 text-primary" aria-hidden="true" />
          Gmail
        </div>
        <div ref={slackRef} className="flex items-center gap-2 rounded-lg border bg-background px-3 py-2 text-xs font-medium shadow-xs">
          <MessageSquare className="size-4 text-primary" aria-hidden="true" />
          Slack
        </div>
        <div ref={webhookRef} className="flex items-center gap-2 rounded-lg border bg-background px-3 py-2 text-xs font-medium shadow-xs">
          <Webhook className="size-4 text-primary" aria-hidden="true" />
          Webhook
        </div>
      </div>

      <div
        ref={hubRef}
        className="z-10 flex size-16 flex-col items-center justify-center rounded-2xl border-2 border-primary bg-primary text-primary-foreground shadow-sm"
      >
        <ShieldCheck className="size-6" aria-hidden="true" />
        <span className="mt-0.5 text-[10px] font-semibold">Triax</span>
      </div>

      <div className="z-10 flex flex-col gap-8">
        <div ref={autoRef} className="flex items-center gap-2 rounded-lg border border-status-success/40 bg-background px-3 py-2 text-xs font-medium shadow-xs">
          <CheckCircle2 className="size-4 text-status-success" aria-hidden="true" />
          Auto-send
        </div>
        <div ref={reviewRef} className="flex items-center gap-2 rounded-lg border border-status-warning/40 bg-background px-3 py-2 text-xs font-medium shadow-xs">
          <ShieldAlert className="size-4 text-status-warning" aria-hidden="true" />
          Human review
        </div>
      </div>

      <AnimatedBeam containerRef={containerRef} fromRef={gmailRef} toRef={hubRef} gradientStartColor="#4F46E5" gradientStopColor="#06B6D4" />
      <AnimatedBeam containerRef={containerRef} fromRef={slackRef} toRef={hubRef} gradientStartColor="#4F46E5" gradientStopColor="#06B6D4" />
      <AnimatedBeam containerRef={containerRef} fromRef={webhookRef} toRef={hubRef} gradientStartColor="#4F46E5" gradientStopColor="#06B6D4" />
      <AnimatedBeam containerRef={containerRef} fromRef={hubRef} toRef={autoRef} gradientStartColor="#06B6D4" gradientStopColor="#16A34A" />
      <AnimatedBeam containerRef={containerRef} fromRef={hubRef} toRef={reviewRef} gradientStartColor="#06B6D4" gradientStopColor="#D97706" />
    </div>
  );
}
