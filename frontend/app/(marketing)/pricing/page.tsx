import Link from "next/link";
import { Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export default function PricingPage() {
  return (
    <div className="mx-auto max-w-5xl px-6 pt-32 pb-20">
      <div className="mx-auto mb-12 max-w-2xl text-center">
        <h1 className="font-heading text-4xl tracking-tight sm:text-5xl">Simple pilot pricing</h1>
        <p className="mt-3 text-base text-muted-foreground">
          Validate Triax on your real documentation and tickets before enabling auto-send.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Pilot</CardTitle>
            <CardDescription>Prove accuracy on your own support queue.</CardDescription>
            <div className="pt-2 text-3xl font-semibold">Contact us</div>
          </CardHeader>
          <CardContent className="space-y-4">
            <ul className="space-y-2 text-sm text-muted-foreground">
              <li className="flex items-center gap-2"><Check className="size-4 text-primary" /> Dedicated isolated workspace</li>
              <li className="flex items-center gap-2"><Check className="size-4 text-primary" /> Knowledge base &amp; Review Queue</li>
              <li className="flex items-center gap-2"><Check className="size-4 text-primary" /> Gmail, Slack, or Webhook channel</li>
            </ul>
            <Button className="w-full" render={<Link href="/sign-up" />}>
              Start a pilot
            </Button>
          </CardContent>
        </Card>

        <Card className="border-primary/40">
          <CardHeader>
            <CardTitle>Team</CardTitle>
            <CardDescription>For teams running live auto-send in production.</CardDescription>
            <div className="pt-2 text-3xl font-semibold">Custom</div>
          </CardHeader>
          <CardContent className="space-y-4">
            <ul className="space-y-2 text-sm text-muted-foreground">
              <li className="flex items-center gap-2"><Check className="size-4 text-primary" /> Everything in Pilot</li>
              <li className="flex items-center gap-2"><Check className="size-4 text-primary" /> Custom category rules &amp; eval gating</li>
              <li className="flex items-center gap-2"><Check className="size-4 text-primary" /> Token &amp; cost reporting per period</li>
            </ul>
            <Button variant="outline" className="w-full" render={<Link href="/sign-up" />}>
              Talk to us
            </Button>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
