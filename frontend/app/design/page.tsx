import { notFound } from "next/navigation";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { GroundingBadge, TicketStatusBadge, UrgencyBadge } from "@/components/dashboard/status-badge";

export default function DesignGallery() {
  if (process.env.NODE_ENV === "production") notFound();
  return <main id="main-content" className="mx-auto max-w-6xl space-y-8 p-6">
    <header><p className="text-sm text-muted-foreground">Internal design system</p><h1 className="mt-2 font-serif text-4xl">Details make the difference.</h1><p className="mt-3 text-sm text-muted-foreground">Shared components shown with synthetic content.</p></header>
    <div className="grid gap-4 lg:grid-cols-2">{["light", "dark"].map(theme =>
      <section key={theme} className={theme}>
        <div className="space-y-6 rounded-lg border bg-background p-6 text-foreground">
          <h2 className="text-lg font-semibold capitalize">{theme}</h2>
          <div className="space-y-3"><h3 className="text-sm font-medium">Actions</h3><div className="flex flex-wrap gap-2"><Button>Confirm approval</Button><Button variant="outline">Edit</Button><Button variant="destructive">Reject</Button><Button disabled>Unavailable</Button></div></div>
          <div className="space-y-3"><h3 className="text-sm font-medium">Status</h3><div className="flex flex-wrap gap-2"><TicketStatusBadge status="pending" /><TicketStatusBadge status="sent" /><TicketStatusBadge status="rejected" /><UrgencyBadge urgency="high" /><GroundingBadge status="grounded" /><GroundingBadge status="partial" /><Badge variant="outline">Gmail</Badge></div></div>
          <div className="space-y-3"><label htmlFor={theme} className="text-sm font-medium">Search tickets</label><Input id={theme} placeholder="Subject or customer" /></div>
          <Card><CardHeader><CardTitle>Evidence, at a glance</CardTitle></CardHeader><CardContent className="text-sm leading-6 text-muted-foreground">A source helps the reviewer understand why a draft is ready or why it needs attention.</CardContent></Card>
        </div>
      </section>)}</div>
    <a className="text-sm underline underline-offset-4" href="/design/review-preview">Open review workspace preview</a>
  </main>;
}
