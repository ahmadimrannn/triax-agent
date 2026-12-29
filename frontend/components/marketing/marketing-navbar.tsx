import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ThemeToggle } from "./theme-toggle";

export function MarketingNavbar() {
  return <header className="relative z-20 border-b bg-background/95">
    <nav aria-label="Main navigation" className="mx-auto flex min-h-16 max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-5 py-3 sm:px-8">
      <Link href="/" className="font-sans text-xl font-semibold tracking-tight">triax<span className="text-sky-600">.</span></Link>
      <div className="order-last flex w-full items-center gap-5 overflow-x-auto py-1 text-sm text-muted-foreground sm:order-none sm:w-auto sm:gap-7">
        <Link className="whitespace-nowrap hover:text-foreground" href="/product">Product</Link><Link className="whitespace-nowrap hover:text-foreground" href="/integrations">Integrations</Link><Link className="whitespace-nowrap hover:text-foreground" href="/security">Security</Link><Link className="whitespace-nowrap hover:text-foreground" href="/pricing">Pricing</Link>
      </div>
      <div className="flex items-center gap-1 sm:gap-2"><ThemeToggle /><Button variant="ghost" size="sm" render={<Link href="/sign-in" />}>Sign in</Button><Button size="sm" className="gap-1.5" render={<Link href="/sign-up" />}>Get started <ArrowUpRight className="size-3.5" /></Button></div>
    </nav>
  </header>;
}
