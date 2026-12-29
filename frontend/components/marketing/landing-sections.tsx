import Link from "next/link";
import { ArrowRight, BookOpen, CheckCircle2, CircleHelp, FileSearch, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { PlatformMark } from "@/components/ui/platform-mark";
import BlurText from "./blur-text-react-bits";
import { ProductTour } from "./product-tour";

const platforms = ["gmail", "slack", "shopify", "stripe", "hubspot"];
const steps = [
  { number: "01", title: "Understand the request", body: "Separate questions into issues so each part gets the attention it needs.", icon: CircleHelp },
  { number: "02", title: "Find the right context", body: "Bring relevant knowledge and available customer data into the conversation.", icon: FileSearch },
  { number: "03", title: "Draft with sources", body: "Give your team a draft alongside the material used to prepare it.", icon: BookOpen },
  { number: "04", title: "Check before sending", body: "A deterministic gate checks the draft and holds uncertain replies for review.", icon: ShieldCheck },
];

export function LandingSections() {
  return <>
    <section className="border-b"><div className="mx-auto max-w-6xl px-5 py-12 sm:px-8"><p className="text-center text-xs font-medium uppercase tracking-[0.16em] text-muted-foreground">Connect the tools you already use</p><div className="mt-8 flex flex-wrap items-center justify-center gap-x-10 gap-y-6">{platforms.map(name => <div key={name} className="flex items-center gap-2.5 text-sm font-semibold capitalize"><PlatformMark provider={name} size={22} />{name === "hubspot" ? "HubSpot" : name === "gmail" ? "Gmail" : name === "shopify" ? "Shopify" : name === "stripe" ? "Stripe" : "Slack"}</div>)}</div><p className="mt-5 text-center text-xs text-muted-foreground">Availability and setup requirements vary by integration.</p></div></section>
    <section id="how-it-works" className="mx-auto max-w-6xl scroll-mt-20 px-5 py-20 sm:px-8 sm:py-28">
      <div className="grid gap-6 md:grid-cols-2"><p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">The workflow / 01—04</p><div><h2 className="font-serif text-4xl leading-tight tracking-tight sm:text-5xl">From a question to a considered answer.</h2><p className="mt-5 max-w-lg text-base leading-7 text-muted-foreground">Every request is different. Give your team the context to decide what happens next.</p></div></div>
      <div className="mt-14 grid border-t sm:grid-cols-2 lg:grid-cols-4">{steps.map(({number,title,body,icon:Icon}) => <div key={number} className="border-b px-1 py-7 sm:pr-6 lg:border-b-0 lg:border-r lg:px-6 lg:first:pl-0"><div className="flex items-center justify-between"><span className="font-mono text-xs text-muted-foreground">{number}</span><Icon className="size-5 text-sky-700 dark:text-sky-300" /></div><h3 className="mt-8 text-base font-semibold">{title}</h3><p className="mt-3 text-sm leading-6 text-muted-foreground">{body}</p></div>)}</div>
    </section>
    <section id="features" className="scroll-mt-20 border-y bg-muted/35"><div className="mx-auto grid max-w-6xl gap-12 px-5 py-20 sm:px-8 sm:py-28 lg:grid-cols-2 lg:items-center">
      <div><p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">Built for the moments that matter</p><h2 className="mt-5 font-serif text-4xl leading-tight tracking-tight sm:text-5xl">A clear view of what needs you.</h2><p className="mt-5 max-w-lg leading-7 text-muted-foreground">See the conversation, suggested answer and supporting sources together. Review each issue and keep the customer’s context close.</p><Button variant="outline" className="mt-7 h-11 gap-2 px-4" render={<Link href="/product" />}>Explore the workflow <ArrowRight className="size-4" /></Button></div>
      <ProductTour />
    </div></section>
    <section className="mx-auto grid max-w-6xl gap-12 px-5 py-20 sm:px-8 sm:py-28 md:grid-cols-2"><div><p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">The gate</p><h2 className="mt-5 font-serif text-4xl leading-tight tracking-tight sm:text-5xl">Confidence comes from knowing when to pause.</h2></div><div className="space-y-5 pt-1"><p className="text-base leading-7 text-muted-foreground">The gate checks defined rules before a reply can be sent. When the information is incomplete or a policy requires review, the issue stays visible for your team.</p>{["Check the source behind a claim", "Review incomplete or uncertain context", "Keep a person in control of held replies"].map(text => <p key={text} className="flex items-start gap-3 border-b pb-4 text-sm"><CheckCircle2 className="size-4 shrink-0 text-emerald-700 dark:text-emerald-300" />{text}</p>)}<Link href="/security" className="inline-flex items-center gap-2 text-sm font-medium underline underline-offset-4">Explore security <ArrowRight className="size-4" /></Link></div></section>
    <section className="border-t bg-muted/30"><div className="mx-auto grid max-w-6xl gap-10 px-5 py-20 sm:px-8 md:grid-cols-2"><div><p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">Questions</p><h2 className="mt-5 font-serif text-4xl tracking-tight">The details, made clear.</h2></div><div className="border-t">{[
      ["Does a person review every reply?", "Review requirements depend on your workspace rules and available evidence. The review queue shows issues that need a person."],
      ["What happens when context is missing?", "A reply can be held when the required evidence or customer context is unavailable. The reviewer can inspect the issue and decide how to proceed."],
      ["Which tools can I connect?", "The integration directory lists available channel and data connections. Setup and provider permissions vary."],
      ["Can I try the example safely?", "Yes. The homepage walkthrough uses synthetic data and does not contact the model, a connector or a customer."],
    ].map(([question, answer]) => <details key={question} className="group border-b py-5"><summary className="flex cursor-pointer list-none items-center justify-between gap-4 text-sm font-medium">{question}<span aria-hidden="true" className="text-xl font-normal text-muted-foreground group-open:rotate-45">+</span></summary><p className="mt-4 text-sm leading-6 text-muted-foreground">{answer}</p></details>)}</div></div></section>
    <section className="border-t bg-foreground text-background"><div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-8 px-5 py-16 sm:px-8 sm:py-20 md:flex-row md:items-end"><div><p className="font-mono text-xs uppercase tracking-widest opacity-60">A calmer way to support</p><h2 className="mt-4 font-serif text-4xl tracking-tight sm:text-5xl">Make room for better answers.</h2><div className="mt-4 text-sm opacity-70"><BlurText text="Thoughtful support starts here." delay={0} stepDuration={0.1} blur={2} distance={2} trigger="view" /></div></div><Button variant="secondary" className="h-11 gap-2 px-5" render={<Link href="/sign-up" />}>Get started <ArrowRight className="size-4" /></Button></div></section>
  </>;
}
