"use client";

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useReducedMotion } from "./use-reduced-motion";

export function HoldReasonChart({ reasons }: { reasons: { label: string; count: number }[] }) {
  const reducedMotion = useReducedMotion();
  if (!reasons.length) return null;
  return <div className="mb-5 h-40 w-full" role="img" aria-label="Counts of hold reasons for replies currently waiting. Exact values follow the chart.">
    <ResponsiveContainer width="100%" height="100%"><BarChart data={reasons} layout="vertical" margin={{ top: 0, right: 8, bottom: 0, left: 0 }}>
      <CartesianGrid horizontal={false} stroke="var(--border)" />
      <XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} fontSize={12} />
      <YAxis type="category" dataKey="label" hide />
      <Tooltip cursor={{ fill: "var(--muted)" }} formatter={value => [typeof value === "number" ? new Intl.NumberFormat().format(value) : "Unknown", "Waiting replies"]} />
      <Bar dataKey="count" name="Waiting replies" fill="var(--chart-1)" radius={[0, 4, 4, 0]} isAnimationActive={!reducedMotion} animationDuration={500} />
    </BarChart></ResponsiveContainer>
  </div>;
}
