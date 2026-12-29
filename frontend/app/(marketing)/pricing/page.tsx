import Link from "next/link";
import { ArrowRight, Check } from "lucide-react";
import { Button } from "@/components/ui/button";

export const metadata = { title: "Early access | Triax", description: "Explore early access to Triax." };

export default function PricingPage() {
  return <div className="mx-auto max-w-5xl px-5 py-20 sm:px-8 sm:py-28"><p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">Early access</p><h1 className="mt-5 max-w-2xl font-serif text-5xl tracking-tight sm:text-6xl">Start with the right support workflow.</h1><p className="mt-6 max-w-xl text-lg leading-8 text-muted-foreground">Triax is in early access. Explore the product and its available connections in your workspace.</p>
    <div className="mt-12 grid overflow-hidden rounded-xl border bg-card md:grid-cols-2"><div className="p-8 sm:p-10"><p className="text-sm font-medium text-sky-700 dark:text-sky-300">Early access</p><h2 className="mt-4 text-2xl font-semibold">A workspace for thoughtful support</h2><p className="mt-4 text-sm leading-6 text-muted-foreground">Create an account to explore the available features. Commercial pricing and subscription billing are not yet published.</p><Button className="mt-8 h-11 gap-2 px-5" render={<Link href="/sign-up" />}>Get started <ArrowRight className="size-4" /></Button></div><div className="border-t bg-muted/30 p-8 sm:p-10 md:border-l md:border-t-0"><h3 className="text-sm font-semibold">Explore the essentials</h3><ul className="mt-6 space-y-4">{["Review queue with issue-level decisions", "Knowledge sources and citations", "Channel and data connections", "Rules and evaluation tools"].map(item => <li key={item} className="flex gap-3 text-sm"><Check className="size-4 shrink-0 text-emerald-700 dark:text-emerald-300" />{item}</li>)}</ul></div></div>
  </div>;
}
