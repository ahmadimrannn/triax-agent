"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";
import { Button } from "@/components/ui/button";
import { formatRelativeTime } from "@/lib/format";

export function AgeLabel({ date }: { date: string | null | undefined }) {
  return (
    <time
      dateTime={date || undefined}
      title={date ? new Date(date).toLocaleString() : undefined}
    >
      {formatRelativeTime(date)}
    </time>
  );
}
export function CopyButton({
  value,
  label = "Copy",
}: {
  value: string;
  label?: string;
}) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    [],
  );
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      title={copied ? "Copied" : label}
      aria-label={copied ? "Copied" : label}
      onClick={copy}
    >
      {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
    </Button>
  );
}
export function Callout({ children }: { children: ReactNode }) {
  return <div className="dashboard-callout">{children}</div>;
}
export function StatStrip({ children }: { children: ReactNode }) {
  return <section className="dashboard-stat-strip">{children}</section>;
}
export function StatCell({
  label,
  value,
  detail,
}: {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
}) {
  return (
    <div className="dashboard-stat">
      <p>{label}</p>
      <div className="dashboard-stat-value">{value}</div>
      {detail && <small>{detail}</small>}
    </div>
  );
}
export function BulkBar({
  count,
  children,
  onClear,
}: {
  count: number;
  children: ReactNode;
  onClear: () => void;
}) {
  if (!count) return null;
  return (
    <div className="dashboard-bulk-bar" role="status">
      <span>{count.toLocaleString()} selected</span>
      {children}
      <button type="button" onClick={onClear}>
        Clear
      </button>
    </div>
  );
}

export function NumberTicker({
  value,
  suffix = "",
  prefix = "",
  fractionDigits,
}: {
  value: number;
  suffix?: string;
  prefix?: string;
  fractionDigits?: number;
}) {
  const [shown, setShown] = useState(0);
  const [done, setDone] = useState(false);
  const initial = useRef(value);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      const frame = requestAnimationFrame(() => setDone(true));
      return () => cancelAnimationFrame(frame);
    }
    let frame = 0;
    let start: number | undefined;
    const step = (now: number) => {
      start ??= now;
      const progress = Math.min((now - start) / 600, 1);
      setShown(initial.current * (1 - Math.pow(1 - progress, 3)));
      if (progress < 1) frame = requestAnimationFrame(step);
      else setDone(true);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, []);
  const precision = fractionDigits ?? (Number.isInteger(value) ? 0 : 2);
  return (
    <span className="tabular-nums">
      {prefix}
      {new Intl.NumberFormat(undefined, {
        minimumFractionDigits: fractionDigits ?? 0,
        maximumFractionDigits: precision,
      }).format(done ? value : shown)}
      {suffix}
    </span>
  );
}

export function FilterBar({
  value,
  onChange,
  placeholder = "Search",
  children,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  children?: ReactNode;
}) {
  return (
    <div className="dashboard-filter-bar">
      <label className="sr-only" htmlFor="dashboard-filter-search">
        {placeholder}
      </label>
      <input
        id="dashboard-filter-search"
        className="w-full rounded-md border bg-background px-3 py-2 text-sm"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
      />
      {children}
    </div>
  );
}
export function DeltaText({
  value,
  period,
}: {
  value: number;
  period: string;
}) {
  return (
    <span className="text-xs text-muted-foreground tabular-nums">
      {value > 0 ? "+" : ""}
      {new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(
        value,
      )}
      % vs previous {period}
    </span>
  );
}
export function Inspector({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <aside className="dashboard-panel" aria-label={title}>
      <h2 className="mb-4 text-base">{title}</h2>
      {children}
    </aside>
  );
}
export function Sparkline({
  values,
  label,
}: {
  values: number[];
  label: string;
}) {
  if (values.length < 2) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const points = values.map((value, index) => ({
    x: (index * 100) / (values.length - 1),
    y: 26 - ((value - min) / range) * 22,
    value,
  }));
  return (
    <svg
      className="dashboard-sparkline"
      viewBox="0 0 100 30"
      role="img"
      aria-label={`${label}: ${values.join(", ")}`}
    >
      <polyline
        fill="none"
        stroke="currentColor"
        strokeWidth="1"
        points={points.map((point) => `${point.x},${point.y}`).join(" ")}
      />
      {points.map((point, index) => (
        <circle key={index} cx={point.x} cy={point.y} r="2" fill="currentColor">
          <title>{new Intl.NumberFormat().format(point.value)}</title>
        </circle>
      ))}
    </svg>
  );
}
