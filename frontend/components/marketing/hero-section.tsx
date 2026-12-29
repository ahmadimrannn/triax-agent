import Link from "next/link";
import { ArrowDown, ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TicketReplay } from "./ticket-replay";

export function HeroSection() {
  return <section className="relative overflow-hidden border-b">
    <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-0 h-80 bg-gradient-to-b from-sky-100/45 via-violet-50/20 to-transparent dark:from-sky-950/25 dark:via-violet-950/10" />
    <div className="relative mx-auto max-w-6xl px-5 pb-16 pt-20 sm:px-8 sm:pb-24 sm:pt-28">
      <div className="mx-auto max-w-4xl text-center">
        <div className="inline-flex items-center gap-2 rounded-full border bg-card px-3 py-1.5 text-xs font-medium text-muted-foreground"><span className="size-2 rounded-full bg-emerald-500" /> Thoughtful support, at scale</div>
        <h1 className="mt-7 font-serif text-5xl leading-[1.02] tracking-[-0.045em] sm:text-7xl lg:text-[5.4rem]">Every reply deserves <span className="text-muted-foreground">a little more certainty.</span></h1>
        <p className="mx-auto mt-6 max-w-2xl text-base leading-7 text-muted-foreground sm:text-lg">Triax brings your knowledge, customer context and review workflow together, so your team can answer with confidence.</p>
        <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
          <Button size="lg" className="h-11 gap-2 px-5" render={<Link href="/sign-up" />}>Get started <ArrowRight className="size-4" /></Button>
          <Button variant="outline" size="lg" className="h-11 gap-2 px-5" render={<Link href="#example" />}>Explore an example <ArrowDown className="size-4" /></Button>
        </div>
      </div>
      <TicketReplay />
    </div>
  </section>;
}
