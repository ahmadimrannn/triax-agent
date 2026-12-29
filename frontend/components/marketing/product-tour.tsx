"use client";

import { useState } from "react";
import { BookOpen, CheckCircle2, Inbox, LineChart, ShieldAlert, SlidersHorizontal } from "lucide-react";

const tabs = [
  { label: "Review", icon: Inbox, eyebrow: "A focused review", title: "See what needs a person.", text: "Read the customer’s request, inspect the evidence and decide each issue in context.", status: "Needs review", detail: "Delivery date change" },
  { label: "Knowledge", icon: BookOpen, eyebrow: "Sources within reach", title: "Keep answers grounded.", text: "Bring workspace documents into the workflow and inspect the passages behind a draft.", status: "Source available", detail: "Shipping information" },
  { label: "Rules", icon: SlidersHorizontal, eyebrow: "Clear boundaries", title: "Choose where to pause.", text: "Configure available automation rules and use evaluation tools before changing your settings.", status: "Review required", detail: "Policy decision" },
  { label: "Usage", icon: LineChart, eyebrow: "A useful overview", title: "Understand the work.", text: "Explore the usage information available for your workspace and selected period.", status: "Workspace activity", detail: "Usage overview" },
];

export function ProductTour() {
  const [active, setActive] = useState(0);
  return <div>
    <div role="tablist" aria-label="Explore product features" className="flex flex-wrap gap-2 border-b pb-4">
      {tabs.map((tab, index) => <button key={tab.label} type="button" role="tab" id={`tour-tab-${index}`} aria-selected={active === index} aria-controls={`tour-panel-${index}`} tabIndex={active === index ? 0 : -1} className={`rounded-md px-3 py-2 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring ${active === index ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground"}`} onClick={() => setActive(index)} onKeyDown={(event) => {
        if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
        event.preventDefault();
        const next = (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
        setActive(next);
        document.getElementById(`tour-tab-${next}`)?.focus();
      }}>{tab.label}</button>)}
    </div>
    {tabs.map((item, index) => <div key={item.label} role="tabpanel" hidden={active !== index} id={`tour-panel-${index}`} aria-labelledby={`tour-tab-${index}`} className="mt-5 rounded-xl border bg-card p-6 shadow-sm sm:p-8">
      <div className="flex items-center justify-between border-b pb-5"><div><p className="text-xs text-muted-foreground">{item.eyebrow}</p><p className="mt-1 font-semibold">{item.title}</p></div><item.icon className="size-5 text-sky-700 dark:text-sky-300" /></div>
      <p className="mt-6 text-sm leading-6 text-muted-foreground">{item.text}</p>
      <div className="mt-6 rounded-lg border bg-background p-4"><p className="text-xs font-medium text-muted-foreground">ILLUSTRATIVE EXAMPLE</p><p className="mt-3 text-sm font-medium">{item.detail}</p><p className={`mt-3 inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${index === 0 || index === 2 ? "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300" : "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"}`}>{index === 0 || index === 2 ? <ShieldAlert className="size-3" /> : <CheckCircle2 className="size-3" />}{item.status}</p></div>
    </div>)}
  </div>;
}
