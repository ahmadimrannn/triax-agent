"use client";

import Link from "next/link";
import { Users } from "lucide-react";
import { EmptyState } from "@/components/dashboard/empty-state";
import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useTeam } from "@/lib/api/queries";
import { formatDateTime } from "@/lib/format";

export default function TeamSettingsPage() {
  const team = useTeam();

  return (
    <div className="space-y-6">
      <PageHeader
        title="Team"
        description="Admins with access to this workspace."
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

      {team.isError && (
        <ErrorState
          message={team.error.message}
          onRetry={() => team.refetch()}
        />
      )}

      {team.isPending ? (
        <Skeleton className="h-56 rounded-xl" />
      ) : !team.data?.members?.length ? (
        <EmptyState
          icon={Users}
          title="No team members listed"
          description="Workspace admins will appear here."
        />
      ) : (
        <Card>
          <CardContent className="pt-4">
            <Table className="dashboard-compact-table">
              <caption className="sr-only">Workspace team members</caption>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Email</TableHead>
                  <TableHead>Role</TableHead>
                  <TableHead>Added</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {team.data.members.map((m) => (
                  <TableRow key={m.id}>
                    <TableCell data-label="Name" className="font-medium">
                      {m.name}
                    </TableCell>
                    <TableCell data-label="Email">{m.email}</TableCell>
                    <TableCell data-label="Role">
                      <Badge variant="secondary" className="capitalize">
                        {m.role}
                      </Badge>
                    </TableCell>
                    <TableCell
                      data-label="Added"
                      className="text-xs text-muted-foreground"
                    >
                      {formatDateTime(m.created_at)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
