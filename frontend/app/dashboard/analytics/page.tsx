"use client";

import { useState } from "react";
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts";
import { Calendar as CalendarIcon, CheckCircle2, Coins, Cpu, Ticket } from "lucide-react";
import { ErrorState } from "@/components/dashboard/error-state";
import { KpiCard } from "@/components/dashboard/kpi-card";
import { PageHeader } from "@/components/dashboard/page-header";
import { Button } from "@/components/ui/button";
import { Calendar } from "@/components/ui/calendar";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ChartContainer, ChartTooltip, ChartTooltipContent } from "@/components/ui/chart";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useUsage } from "@/lib/api/queries";
import { formatCurrency, formatNumber } from "@/lib/format";

function toIsoDate(d: Date | undefined): string | undefined {
  if (!d) return undefined;
  return d.toISOString().slice(0, 10);
}

export default function AnalyticsPage() {
  const [startDate, setStartDate] = useState<Date | undefined>(undefined);
  const [endDate, setEndDate] = useState<Date | undefined>(undefined);

  const usage = useUsage(toIsoDate(startDate), toIsoDate(endDate));

  const chartData = (usage.data?.by_model ?? []).map((row) => ({
    model: row.model,
    input: row.input_tokens,
    output: row.output_tokens,
  }));

  return (
    <div className="space-y-6">
      <PageHeader
        title="Analytics"
        description="Ticket volume, automation split, token consumption, and estimated LLM spend."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Popover>
              <PopoverTrigger render={<Button variant="outline" size="sm" className="gap-1.5" />}>
                <CalendarIcon className="size-4" aria-hidden="true" />
                {startDate ? toIsoDate(startDate) : "Start date"}
              </PopoverTrigger>
              <PopoverContent className="w-auto p-0" align="end">
                <Calendar mode="single" selected={startDate} onSelect={setStartDate} />
              </PopoverContent>
            </Popover>

            <Popover>
              <PopoverTrigger render={<Button variant="outline" size="sm" className="gap-1.5" />}>
                <CalendarIcon className="size-4" aria-hidden="true" />
                {endDate ? toIsoDate(endDate) : "End date"}
              </PopoverTrigger>
              <PopoverContent className="w-auto p-0" align="end">
                <Calendar mode="single" selected={endDate} onSelect={setEndDate} />
              </PopoverContent>
            </Popover>

            {(startDate || endDate) && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setStartDate(undefined);
                  setEndDate(undefined);
                }}
              >
                Clear
              </Button>
            )}
          </div>
        }
      />

      {usage.isError && <ErrorState message={usage.error.message} onRetry={() => usage.refetch()} />}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Ticket volume"
          value={usage.data?.ticket_volume ?? "—"}
          numeric
          icon={Ticket}
          loading={usage.isPending}
        />
        <KpiCard
          label="Auto-send rate"
          value={usage.data ? `${usage.data.auto_send_rate_pct}%` : "—"}
          icon={CheckCircle2}
          loading={usage.isPending}
          helper={usage.data ? `${usage.data.auto_sent_count} auto / ${usage.data.human_review_count} held` : "Data unavailable"}
        />
        <KpiCard
          label="Total tokens"
          value={usage.data?.total_tokens ?? "—"}
          numeric
          icon={Cpu}
          loading={usage.isPending}
          helper={usage.data ? `${formatNumber(usage.data.input_tokens)} in · ${formatNumber(usage.data.output_tokens)} out` : "Data unavailable"}
        />
        <KpiCard
          label="Estimated cost"
          value={usage.data ? formatCurrency(usage.data.estimated_cost_usd) : "—"}
          icon={Coins}
          loading={usage.isPending}
        />
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Tokens by model</CardTitle>
            <CardDescription>Input vs. output token usage per model.</CardDescription>
          </CardHeader>
          <CardContent>
            {usage.isPending ? (
              <Skeleton className="h-64 w-full" />
            ) : usage.isError && !usage.data ? (
              <p className="py-12 text-center text-sm text-muted-foreground">Usage data is unavailable.</p>
            ) : chartData.length === 0 ? (
              <p className="py-12 text-center text-sm text-muted-foreground">
                No token usage recorded in this period.
              </p>
            ) : (
              <ChartContainer
                config={{
                  input: { label: "Input tokens", color: "var(--chart-1)" },
                  output: { label: "Output tokens", color: "var(--chart-2)" },
                }}
                className="h-64 w-full"
              >
                <BarChart data={chartData}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="model" tickLine={false} axisLine={false} fontSize={12} />
                  <YAxis tickLine={false} axisLine={false} fontSize={12} />
                  <ChartTooltip content={<ChartTooltipContent />} />
                  <Bar dataKey="input" fill="var(--color-input)" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="output" fill="var(--color-output)" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ChartContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Model breakdown</CardTitle>
            <CardDescription>Exact token counts for billing reconciliation.</CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <caption className="sr-only">Token breakdown by model</caption>
              <TableHeader>
                <TableRow>
                  <TableHead>Model</TableHead>
                  <TableHead className="text-right">Input</TableHead>
                  <TableHead className="text-right">Output</TableHead>
                  <TableHead className="text-right">Total</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(usage.data?.by_model ?? []).map((row) => (
                  <TableRow key={row.model}>
                    <TableCell className="font-mono text-xs">{row.model}</TableCell>
                    <TableCell className="text-right tabular-nums">
                      {formatNumber(row.input_tokens)}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">
                      {formatNumber(row.output_tokens)}
                    </TableCell>
                    <TableCell className="text-right font-medium tabular-nums">
                      {formatNumber(row.total_tokens)}
                    </TableCell>
                  </TableRow>
                ))}
                {usage.data && usage.data.by_model.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={4} className="py-8 text-center text-muted-foreground">
                      No token usage recorded in this period.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
