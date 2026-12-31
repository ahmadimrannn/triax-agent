"use client";

import { useState } from "react";
import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts";
import { Calendar as CalendarIcon } from "lucide-react";
import { ErrorState } from "@/components/dashboard/error-state";
import { StatCell, StatStrip } from "@/components/dashboard/primitives";
import { useReducedMotion } from "@/components/dashboard/use-reduced-motion";
import { PageHeader } from "@/components/dashboard/page-header";
import { Button } from "@/components/ui/button";
import { Calendar } from "@/components/ui/calendar";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
} from "@/components/ui/chart";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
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
  const reducedMotion = useReducedMotion();
  const [showInput, setShowInput] = useState(true);
  const [showOutput, setShowOutput] = useState(true);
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
              <PopoverTrigger
                render={
                  <Button variant="outline" size="sm" className="gap-1.5" />
                }
              >
                <CalendarIcon className="size-4" aria-hidden="true" />
                {startDate ? toIsoDate(startDate) : "Start date"}
              </PopoverTrigger>
              <PopoverContent className="w-auto p-0" align="end">
                <Calendar
                  mode="single"
                  selected={startDate}
                  onSelect={setStartDate}
                />
              </PopoverContent>
            </Popover>

            <Popover>
              <PopoverTrigger
                render={
                  <Button variant="outline" size="sm" className="gap-1.5" />
                }
              >
                <CalendarIcon className="size-4" aria-hidden="true" />
                {endDate ? toIsoDate(endDate) : "End date"}
              </PopoverTrigger>
              <PopoverContent className="w-auto p-0" align="end">
                <Calendar
                  mode="single"
                  selected={endDate}
                  onSelect={setEndDate}
                />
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

      {usage.isError && (
        <ErrorState
          message={usage.error.message}
          onRetry={() => usage.refetch()}
        />
      )}

      <StatStrip>
        <StatCell
          label="Ticket volume"
          value={
            usage.isPending ? (
              <Skeleton className="h-10 w-20" />
            ) : usage.data ? (
              formatNumber(usage.data.ticket_volume)
            ) : (
              "Unknown"
            )
          }
        />
        <StatCell
          label="Auto-send rate"
          value={
            usage.isPending ? (
              <Skeleton className="h-10 w-20" />
            ) : usage.data ? (
              `${usage.data.auto_send_rate_pct}%`
            ) : (
              "Unknown"
            )
          }
          detail={
            usage.data
              ? `${usage.data.auto_sent_count} auto-sent, ${usage.data.human_review_count} held`
              : undefined
          }
        />
        <StatCell
          label="Total tokens"
          value={
            usage.isPending ? (
              <Skeleton className="h-10 w-20" />
            ) : usage.data ? (
              formatNumber(usage.data.total_tokens)
            ) : (
              "Unknown"
            )
          }
          detail={
            usage.data
              ? `${formatNumber(usage.data.input_tokens)} input, ${formatNumber(usage.data.output_tokens)} output`
              : undefined
          }
        />
        <StatCell
          label="Estimated cost"
          value={
            usage.isPending ? (
              <Skeleton className="h-10 w-20" />
            ) : usage.data ? (
              formatCurrency(usage.data.estimated_cost_usd)
            ) : (
              "Unknown"
            )
          }
        />
      </StatStrip>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Tokens by model</CardTitle>
            <CardDescription>
              Input vs. output token usage per model.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {usage.isPending ? (
              <Skeleton className="h-64 w-full" />
            ) : usage.isError ? (
              <p className="py-12 text-center text-sm text-muted-foreground">
                Token usage is unavailable.
              </p>
            ) : chartData.length === 0 ? (
              <p className="py-12 text-center text-sm text-muted-foreground">
                No token usage recorded in this period.
              </p>
            ) : (
              <div>
                <div className="chart-legend" aria-label="Visible token series">
                  <button
                    type="button"
                    aria-pressed={showInput}
                    onClick={() => {
                      if (showOutput || !showInput) setShowInput(!showInput);
                    }}
                  >
                    <span className="chart-legend-input" aria-hidden="true" />
                    Input tokens
                  </button>
                  <button
                    type="button"
                    aria-pressed={showOutput}
                    onClick={() => {
                      if (showInput || !showOutput) setShowOutput(!showOutput);
                    }}
                  >
                    <span className="chart-legend-output" aria-hidden="true" />
                    Output tokens
                  </button>
                </div>
                <ChartContainer
                  config={{
                    input: { label: "Input tokens", color: "var(--chart-1)" },
                    output: { label: "Output tokens", color: "var(--chart-2)" },
                  }}
                  className="h-64 w-full"
                >
                  <BarChart data={chartData}>
                    <CartesianGrid vertical={false} />
                    <XAxis
                      dataKey="model"
                      tickLine={false}
                      axisLine={false}
                      fontSize={12}
                    />
                    <YAxis tickLine={false} axisLine={false} fontSize={12} />
                    <ChartTooltip content={<ChartTooltipContent />} />
                    <Bar
                      dataKey="input"
                      hide={!showInput}
                      fill="var(--color-input)"
                      radius={[4, 4, 0, 0]}
                      isAnimationActive={!reducedMotion}
                      animationDuration={500}
                    />
                    <Bar
                      dataKey="output"
                      hide={!showOutput}
                      fill="var(--color-output)"
                      radius={[4, 4, 0, 0]}
                      isAnimationActive={!reducedMotion}
                      animationDuration={500}
                    />
                  </BarChart>
                </ChartContainer>
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Model breakdown</CardTitle>
            <CardDescription>
              Exact token counts for billing reconciliation.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Table className="dashboard-compact-table">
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
                    <TableCell data-label="Model" className="font-mono text-xs">
                      {row.model}
                    </TableCell>
                    <TableCell
                      data-label="Input"
                      className="text-right tabular-nums"
                    >
                      {formatNumber(row.input_tokens)}
                    </TableCell>
                    <TableCell
                      data-label="Output"
                      className="text-right tabular-nums"
                    >
                      {formatNumber(row.output_tokens)}
                    </TableCell>
                    <TableCell
                      data-label="Total"
                      className="text-right font-medium tabular-nums"
                    >
                      {formatNumber(row.total_tokens)}
                    </TableCell>
                  </TableRow>
                ))}
                {(!usage.data?.by_model ||
                  usage.data.by_model.length === 0) && (
                  <TableRow>
                    <TableCell
                      colSpan={4}
                      className="py-8 text-center text-muted-foreground"
                    >
                      {usage.isError
                        ? "Token usage is unavailable."
                        : "No token usage recorded in this period."}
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
