"use client";

import { useState } from "react";
import { ArrowLeft, ArrowRight, Check, FileText, ShieldCheck, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";

const steps = [
  { label: "Customer message", title: "A question arrives", detail: "Alex asks about an order and a possible delivery change." },
  { label: "Context", title: "A source is available", detail: "The example includes shipping information for the order." },
  { label: "Review", title: "A person takes a look", detail: "The delivery change is held for review before any reply." },
  { label: "Complete", title: "Example complete", detail: "No message was sent. This walkthrough uses synthetic data." },
];

export function TicketReplay() {
  const [step, setStep] = useState(0);
  return <div id="example" className="mx-auto mt-16 max-w-5xl scroll-mt-8 overflow-hidden rounded-xl border bg-card shadow-[0_20px_70px_-40px_rgba(0,0,0,0.35)] sm:mt-20">
    <div className="flex flex-wrap items-center justify-between gap-3 border-b bg-muted/35 px-5 py-4 text-xs"><span className="font-semibold">A closer look <span className="ml-2 font-normal text-muted-foreground">· interactive example</span></span><span className="flex items-center gap-2 text-muted-foreground"><span className="size-2 rounded-full bg-amber-500" /> {steps[step].label}</span></div>
    <div className="grid md:grid-cols-[1fr_1.3fr_0.8fr]">
      <div className="border-b p-6 md:border-b-0 md:border-r"><p className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">01 / Customer</p><div className="mt-5 flex items-center gap-3"><span className="flex size-9 items-center justify-center rounded-full bg-sky-100 text-sm font-semibold text-sky-800 dark:bg-sky-950 dark:text-sky-200">A</span><div><p className="text-sm font-medium">Alex Morgan</p><p className="text-xs text-muted-foreground">Customer message</p></div></div><p className="mt-5 text-sm leading-6">“Hi! Has my order shipped? Can I change the delivery date?”</p></div>
      <div className="border-b p-6 md:border-b-0 md:border-r"><p className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">02 / Suggested reply</p><div className="mt-5 flex items-center gap-2 text-xs font-medium text-emerald-700 dark:text-emerald-300"><Sparkles className="size-4" /> Draft with context</div><p className="mt-4 text-base leading-7">Hi Alex, your order has shipped and is on its way. <span className="font-mono text-xs text-sky-700 dark:text-sky-300">[1]</span></p><p className="mt-3 text-base leading-7">I’ll check whether the delivery date can be changed and follow up with you.</p><div className="mt-6 flex items-center gap-2 text-xs text-muted-foreground"><Check className="size-3" /> Illustrative draft</div></div>
      <div className="bg-muted/20 p-6"><p className="font-mono text-[11px] uppercase tracking-widest text-muted-foreground">03 / Evidence</p><div className="mt-5 flex gap-3"><FileText className="mt-0.5 size-4 text-sky-700 dark:text-sky-300" /><div><p className="text-sm font-medium">Shipping information</p><p className="mt-1 text-xs leading-5 text-muted-foreground">Orders marked shipped have been handed to the carrier.</p></div></div><div className="mt-6 flex gap-3 border-t pt-5"><ShieldCheck className="mt-0.5 size-4 text-amber-700 dark:text-amber-300" /><div><p className="text-sm font-medium">Review needed</p><p className="mt-1 text-xs leading-5 text-muted-foreground">The delivery change needs a person’s attention.</p></div></div></div>
    </div>
    <div className="flex flex-wrap items-center justify-between gap-4 border-t bg-muted/20 px-5 py-4"><div aria-live="polite"><p className="text-sm font-medium">{steps[step].title}</p><p className="mt-1 text-xs text-muted-foreground">{steps[step].detail}</p></div><div className="flex items-center gap-2"><span className="mr-2 font-mono text-xs text-muted-foreground">{step + 1} / {steps.length}</span><Button size="sm" variant="outline" disabled={step === 0} onClick={() => setStep(step - 1)} aria-label="Previous step"><ArrowLeft className="size-4" /></Button><Button size="sm" onClick={() => setStep(step === steps.length - 1 ? 0 : step + 1)}>{step === steps.length - 1 ? "Replay" : step === 2 ? "Simulate approval" : "Next"} <ArrowRight className="size-4" /></Button></div></div>
  </div>;
}
