import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { PlatformMark } from "@/components/ui/platform-mark";

export const metadata = { title: "Integrations | Triax", description: "Connect customer support channels and data sources with Triax." };

const providers = [
  { id: "gmail", name: "Gmail", category: "Channel", detail: "Receive support email and send threaded replies." },
  { id: "slack", name: "Slack", category: "Channel", detail: "Connect support channels and review workflows." },
  { id: "shopify", name: "Shopify", category: "Commerce", detail: "Make available order information accessible to your team." },
  { id: "stripe", name: "Stripe", category: "Billing data", detail: "Use available payment information as customer context." },
  { id: "hubspot", name: "HubSpot", category: "CRM", detail: "Bring supported CRM context into customer support." },
  { id: "ship24", name: "Ship24", category: "Tracking", detail: "Connect shipment tracking information." },
  { id: "rest", name: "REST", category: "Custom data", detail: "Configure a supported read-only API connection." },
  { id: "sql", name: "SQL", category: "Custom data", detail: "Configure a supported database connection." },
];
export default function IntegrationsPage() {
  return <div className="mx-auto max-w-6xl px-5 py-20 sm:px-8 sm:py-28"><p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">Integrations</p><h1 className="mt-5 max-w-3xl font-serif text-5xl leading-tight tracking-tight sm:text-6xl">Better answers start with better context.</h1><p className="mt-6 max-w-2xl text-lg leading-8 text-muted-foreground">Bring your support channels and available customer data together. Setup, permissions and availability vary by provider.</p><div className="mt-14 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{providers.map(p => <article key={p.id} className="rounded-xl border bg-card p-6 transition-colors hover:bg-muted/35"><div className="flex items-start justify-between"><span className="flex size-11 items-center justify-center rounded-lg border bg-background"><PlatformMark provider={p.id} size={p.id === "ship24" ? 14 : 22} /></span><span className="rounded-full bg-secondary px-3 py-1 text-xs text-muted-foreground">{p.category}</span></div><h2 className="mt-6 font-semibold">{p.name}</h2><p className="mt-2 text-sm leading-6 text-muted-foreground">{p.detail}</p></article>)}</div><p className="mt-6 text-sm text-muted-foreground">Some connections require provider approval or additional configuration. Ship24 live verification is pending.</p><Button variant="outline" className="mt-8 h-11 gap-2 px-4" render={<Link href="/sign-up" />}>Explore a workspace <ArrowRight className="size-4" /></Button></div>;
}
