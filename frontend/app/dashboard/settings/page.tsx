"use client";

import { PageHeader } from "@/components/dashboard/page-header";
import { CopyButton } from "@/components/dashboard/primitives";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useMe } from "@/lib/api/queries";

export default function SettingsPage() {
  const me = useMe();

  return (
    <div className="space-y-6">
      <PageHeader
        title="Settings"
        description="Workspace details, team access, and your personal account."
      />

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            Workspace
          </CardTitle>
          <CardDescription>
            Tenant identity used to isolate documents, tickets, and evals.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4 text-sm">
          {me.isPending ? (
            <Skeleton className="h-20 w-full" />
          ) : (
            <>
              <div className="flex items-center justify-between border-b pb-3">
                <span className="text-muted-foreground">Workspace name</span>
                <span className="font-medium">
                  {me.data?.tenant_name || "-"}
                </span>
              </div>
              <div className="flex items-center justify-between gap-4">
                <span className="text-muted-foreground">Tenant ID</span>
                <div className="flex items-center gap-2">
                  <code className="rounded bg-muted px-2 py-1 font-mono text-xs">
                    {me.data?.tenant_id || "-"}
                  </code>
                  {me.data?.tenant_id && (
                    <CopyButton
                      value={me.data.tenant_id}
                      label="Copy workspace ID"
                    />
                  )}
                </div>
              </div>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
