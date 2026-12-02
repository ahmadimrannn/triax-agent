"use client";

import { useEffect, useState } from "react";
import { CalendarBlank } from "@phosphor-icons/react";
import { DashboardShell } from "@/components/dashboard-shell";
import { NumberTicker } from "@/components/ui/number-ticker";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api } from "@/lib/api";

export default function UsagePage() {
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [report, setReport] = useState<any | null>(null);

  async function loadUsage(s?: string, e?: string) {
    const data = await api.getUsage(s || undefined, e || undefined);
    setReport(data);
  }

  useEffect(() => {
    loadUsage().catch(() => {});
  }, []);

  return (
    <DashboardShell>
      <div className="space-y-6">
        <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
          <div>
            <h1 className="font-heading text-3xl text-slate-900">Usage & Billing</h1>
            <p className="text-sm text-slate-500">Per-tenant ticket volume, token cost, and automation split.</p>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              loadUsage(startDate, endDate);
            }}
            className="flex flex-wrap items-end gap-2"
          >
            <div>
              <Label className="text-xs">Start</Label>
              <Input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} className="w-36 bg-white" />
            </div>
            <div>
              <Label className="text-xs">End</Label>
              <Input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} className="w-36 bg-white" />
            </div>
            <Button type="submit" variant="outline" className="bg-white gap-1.5">
              <CalendarBlank size={16} />
              Filter
            </Button>
          </form>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <Card className="bg-white border-slate-200">
            <CardHeader className="pb-1">
              <CardTitle className="text-xs text-slate-500 font-sans">Ticket Volume</CardTitle>
            </CardHeader>
            <CardContent className="text-3xl font-heading text-slate-900">
              <NumberTicker value={report?.ticket_volume ?? 0} />
            </CardContent>
          </Card>

          <Card className="bg-white border-slate-200">
            <CardHeader className="pb-1">
              <CardTitle className="text-xs text-slate-500 font-sans">Auto-Sent vs Review</CardTitle>
            </CardHeader>
            <CardContent className="text-3xl font-heading text-slate-900">
              {report?.auto_sent_count ?? 0} / {report?.human_review_count ?? 0}
              <span className="text-sm text-sky-600 ml-2 font-sans">({report?.auto_send_rate_pct ?? 0}%)</span>
            </CardContent>
          </Card>

          <Card className="bg-white border-slate-200">
            <CardHeader className="pb-1">
              <CardTitle className="text-xs text-slate-500 font-sans">Total Tokens</CardTitle>
            </CardHeader>
            <CardContent className="text-3xl font-heading text-slate-900">
              <NumberTicker value={report?.total_tokens ?? 0} />
            </CardContent>
          </Card>

          <Card className="bg-white border-slate-200">
            <CardHeader className="pb-1">
              <CardTitle className="text-xs text-slate-500 font-sans">Estimated Cost (USD)</CardTitle>
            </CardHeader>
            <CardContent className="text-3xl font-heading text-slate-900">
              ${(report?.estimated_cost_usd ?? 0).toFixed(4)}
            </CardContent>
          </Card>
        </div>

        <Card className="bg-white border-slate-200">
          <CardHeader>
            <CardTitle className="font-heading text-lg">Token Breakdown by Model</CardTitle>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Model</TableHead>
                  <TableHead>Input Tokens</TableHead>
                  <TableHead>Output Tokens</TableHead>
                  <TableHead>Total Tokens</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(report?.by_model || []).map((row: any) => (
                  <TableRow key={row.model}>
                    <TableCell className="font-mono text-xs">{row.model}</TableCell>
                    <TableCell>{row.input_tokens}</TableCell>
                    <TableCell>{row.output_tokens}</TableCell>
                    <TableCell>{row.total_tokens}</TableCell>
                  </TableRow>
                ))}
                {(!report?.by_model || report.by_model.length === 0) && (
                  <TableRow>
                    <TableCell colSpan={4} className="text-center text-slate-500 py-6">
                      No token usage recorded in this period.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </div>
    </DashboardShell>
  );
}
