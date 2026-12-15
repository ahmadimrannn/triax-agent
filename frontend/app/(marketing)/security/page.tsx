import { Lock, ShieldCheck, ShieldAlert, FileCheck2 } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const ITEMS = [
  {
    title: "Tenant isolation",
    body: "Every ticket, document chunk, proposal, and usage row is scoped by tenant_id and guarded by automated SQL and integration tests.",
    icon: Lock,
  },
  {
    title: "Deterministic send gate",
    body: "An LLM never authorizes a customer reply alone. Code checks category rules, citation validity, and draft integrity hashes.",
    icon: ShieldCheck,
  },
  {
    title: "Single-use approvals",
    body: "Human approvals use atomic database transitions so double-clicks or webhook retries never send duplicate messages.",
    icon: FileCheck2,
  },
  {
    title: "Encrypted credentials",
    body: "Channel OAuth tokens and secrets are encrypted at rest with Fernet and never returned to the browser.",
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
