"use client";

import Link from "next/link";
import { Copy, Plug, ShieldCheck, User, Users } from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/dashboard/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useMe } from "@/lib/api/queries";

export default function SettingsPage() {
  const me = useMe();

  function copyId() {
    if (!me.data?.tenant_id) return;
    navigator.clipboard.writeText(me.data.tenant_id);
    toast.success("Tenant ID copied.");
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Settings"
        description="Workspace details, team access, and your personal account."
        actions={
          <div className="flex gap-2">
            <Button variant="outline" size="sm" render={<Link href="/dashboard/settings/integrations" />} className="gap-1.5">
              <Plug className="size-4" aria-hidden="true" />Integrations
            </Button>
            <Button variant="outline" size="sm" render={<Link href="/dashboard/settings/team" />} className="gap-1.5">
              <Users className="size-4" aria-hidden="true" />
              Team
            </Button>
            <Button variant="outline" size="sm" render={<Link href="/dashboard/settings/account" />} className="gap-1.5">
              <User className="size-4" aria-hidden="true" />
              Account
            </Button>
          </div>
        }
      />

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <ShieldCheck className="size-4 text-primary" aria-hidden="true" />
            Workspace
          </CardTitle>
          <CardDescription>Tenant identity used to isolate documents, tickets, and evals.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4 text-sm">
          {me.isPending ? (
            <Skeleton className="h-20 w-full" />
          ) : (
            <>
              <div className="flex items-center justify-between border-b pb-3">
                <span className="text-muted-foreground">Workspace name</span>
                <span className="font-medium">{me.data?.tenant_name || "—"}</span>
              </div>
              <div className="flex items-center justify-between gap-4">
                <span className="text-muted-foreground">Tenant ID</span>
                <div className="flex items-center gap-2">
                  <code className="rounded bg-muted px-2 py-1 font-mono text-xs">
                    {me.data?.tenant_id || "—"}
                  </code>
                  <Button variant="ghost" size="icon-sm" onClick={copyId} aria-label="Copy tenant ID">
                    <Copy className="size-3.5" />
                  </Button>
                </div>
              </div>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
