"use client";

import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { StatCell, StatStrip } from "@/components/dashboard/primitives";
import { ErrorState } from "@/components/dashboard/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { PageHeader } from "@/components/dashboard/page-header";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function ShadowReportPage() {
  const report = useQuery({
    queryKey: ["shadow-report"],
    queryFn: apiClient.getShadowReport,
  });
  const data = report.data;
  return (
    <div className="space-y-6">
      <PageHeader title="Shadow Report" description="Order status readiness" />
      {report.isError && (
        <ErrorState
          message={report.error.message}
          onRetry={() => report.refetch()}
        />
      )}
      {report.isPending && <Skeleton className="h-48 rounded-xl" />}
      {data && (
        <StatStrip>
          <StatCell label="Shadow tickets" value={data.shadow_tickets} />
          <StatCell label="Compared" value={data.evaluated} />
          <StatCell label="Gate passed" value={data.gate_passed} />
          <StatCell label="Wrong comparisons" value={data.wrong_send} />
        </StatStrip>
      )}
      {data && (
        <Card>
          <CardHeader>
            <CardTitle>Order status</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            <p>
              Approved without edits: {data.approved_unedited} / {data.approved}
            </p>
            <p>Ready for suggest: {data.ready_for_suggest ? "Yes" : "No"}</p>
            <p>Ready for auto: {data.ready_for_auto ? "Yes" : "No"}</p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
