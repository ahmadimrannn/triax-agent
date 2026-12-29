"use client";

import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { PageHeader } from "@/components/dashboard/page-header";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function ShadowReportPage() {
  const report = useQuery({queryKey: ["shadow-report"], queryFn: apiClient.getShadowReport});
  const data = report.data;
  return <div className="space-y-6"><PageHeader title="Shadow Report" description="Order status readiness" />
    {report.isError && <p role="alert">Could not load the shadow report.</p>}
    {data && <Card><CardHeader><CardTitle>Order status</CardTitle></CardHeader><CardContent className="space-y-2">
      <p>Shadow tickets: {data.shadow_tickets}</p><p>Compared: {data.evaluated}</p>
      <p>Gate passed: {data.gate_passed}</p>
      <p>Wrong sends: {data.wrong_send}</p><p>Approved without edits: {data.approved_unedited} / {data.approved}</p>
      <p>Ready for suggest: {data.ready_for_suggest ? "Yes" : "No"}</p><p>Ready for auto: {data.ready_for_auto ? "Yes" : "No"}</p>
    </CardContent></Card>}</div>;
}
