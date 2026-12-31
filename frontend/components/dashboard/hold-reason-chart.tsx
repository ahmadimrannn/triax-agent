"use client";

import { useId } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useReducedMotion } from "./use-reduced-motion";

export function HoldReasonChart({
  reasons,
}: {
  reasons: { label: string; count: number }[];
}) {
  const reducedMotion = useReducedMotion();
  const patternId = `hold-${useId().replaceAll(":", "")}`;
  if (!reasons.length) return null;
  return (
    <div
      className="mb-5 h-40 w-full"
      role="img"
      aria-label="Counts of hold reasons for replies currently waiting. Exact values follow the chart."
    >
      <ResponsiveContainer width="100%" height="100%">
        <BarChart
          data={reasons}
          layout="vertical"
          margin={{ top: 0, right: 8, bottom: 0, left: 0 }}
        >
          <defs>
            <pattern
              id={patternId}
              width="6"
              height="6"
              patternUnits="userSpaceOnUse"
              patternTransform="rotate(45)"
            >
              <rect width="6" height="6" fill="var(--chart-3)" />
              <line
                x1="0"
                y1="0"
                x2="0"
                y2="6"
                stroke="var(--chart-1)"
                strokeWidth="1"
              />
            </pattern>
          </defs>
          <CartesianGrid horizontal={false} stroke="var(--border)" />
          <XAxis
            type="number"
            allowDecimals={false}
            tickLine={false}
            axisLine={false}
            fontSize={12}
          />
          <YAxis type="category" dataKey="label" hide />
          <Tooltip
            cursor={{ fill: "var(--muted)" }}
            contentStyle={{
              backgroundColor: "var(--popover)",
              borderColor: "var(--border)",
              borderRadius: 8,
              color: "var(--popover-foreground)",
            }}
            labelStyle={{ color: "var(--popover-foreground)" }}
            itemStyle={{ color: "var(--popover-foreground)" }}
            formatter={(value) => [
              typeof value === "number"
                ? new Intl.NumberFormat().format(value)
                : "Unknown",
              "Waiting replies",
            ]}
          />
          <Bar
            dataKey="count"
            name="Waiting replies"
            fill={`url(#${patternId})`}
            radius={[0, 4, 4, 0]}
            isAnimationActive={!reducedMotion}
            animationDuration={500}
          />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
