"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useMe } from "@/lib/api/queries";
import { authClient } from "@/lib/auth/client";

export default function AccountSettingsPage() {
  const router = useRouter();
  const me = useMe();

  async function handleSignOut() {
    await authClient.signOut();
    router.push("/sign-in");
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Account"
        description="Your signed-in profile and session."
        actions={
          <Button
            variant="outline"
            size="sm"
            render={<Link href="/dashboard/settings" />}
            className="gap-1.5"
          >
            Settings
          </Button>
        }
      />

      {me.isError && (
        <ErrorState message={me.error.message} onRetry={() => me.refetch()} />
      )}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            Profile
          </CardTitle>
          <CardDescription>Managed by Neon Auth.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4 text-sm">
          <div className="flex items-center justify-between border-b pb-3">
            <span className="text-muted-foreground">Name</span>
            <span className="font-medium">{me.data?.name || "-"}</span>
          </div>
          <div className="flex items-center justify-between border-b pb-3">
            <span className="text-muted-foreground">Email</span>
            <span className="font-medium">{me.data?.email || "-"}</span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-muted-foreground">Role</span>
            <span className="capitalize">{me.data?.role || "Unknown"}</span>
          </div>
          <div className="pt-2">
            <Button
              variant="destructive"
              onClick={handleSignOut}
              className="gap-2"
            >
              Sign out
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
