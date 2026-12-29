import { Lock, ShieldCheck, ShieldAlert, FileCheck2 } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export const metadata = { title: "Security | Triax", description: "Learn about workspace isolation and review controls in Triax." };

const ITEMS = [
  {
    title: "Tenant isolation",
    body: "Workspace data is scoped to a tenant. Automated tests exercise important isolation boundaries.",
    icon: Lock,
  },
  {
    title: "Deterministic send gate",
    body: "Code checks configured rules and evidence before a reply is eligible to send. Uncertain cases can be held for a person.",
    icon: ShieldCheck,
  },
  {
    title: "Single-use approvals",
    body: "Review decisions use database transitions and delivery claims. Unconfirmed outcomes need operator review.",
    icon: FileCheck2,
  },
  {
    title: "Encrypted credentials",
    body: "Connector credentials are encrypted at rest. Access and provider permissions depend on the connection and deployment.",
    icon: ShieldAlert,
  },
];

export default function SecurityPage() {
  return (
    <div className="mx-auto max-w-5xl px-6 pt-32 pb-20">
      <div className="mx-auto mb-12 max-w-2xl text-center">
        <h1 className="font-heading text-4xl tracking-tight sm:text-5xl">Security &amp; isolation</h1>
        <p className="mt-3 text-base text-muted-foreground">
          How Triax protects customer data and prevents unverified replies.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        {ITEMS.map((item) => {
          const Icon = item.icon;
          return (
            <Card key={item.title}>
              <CardHeader>
                <Icon className="mb-2 size-5 text-primary" aria-hidden="true" />
                <CardTitle className="text-lg">{item.title}</CardTitle>
              </CardHeader>
              <CardContent className="text-sm leading-relaxed text-muted-foreground">
                {item.body}
              </CardContent>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
