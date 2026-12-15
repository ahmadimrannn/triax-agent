export function formatRelativeTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const diffSec = Math.floor((Date.now() - date.getTime()) / 1000);
  if (diffSec < 60) return "just now";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDays = Math.floor(diffHr / 24);
  if (diffDays < 30) return `${diffDays}d ago`;
  return date.toLocaleDateString();
}

export function ageMinutes(iso: string | null | undefined): number {
  if (!iso) return 0;
  const ms = new Date(iso).getTime();
  if (Number.isNaN(ms)) return 0;
  return Math.max(0, Math.floor((Date.now() - ms) / 60000));
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatCurrency(amount: number | null | undefined, decimals = 4): string {
  const val = typeof amount === "number" && Number.isFinite(amount) ? amount : 0;
  return `$${val.toFixed(decimals)}`;
}

export function formatNumber(value: number | null | undefined): string {
  const val = typeof value === "number" && Number.isFinite(value) ? value : 0;
  return new Intl.NumberFormat().format(val);
}

export function humanizeHoldReason(reason: string): string {
  const r = reason.trim();
  if (!r) return "Held for human review";
  if (r.includes("always reviewed")) return "Category policy requires human review";
  if (r.includes("insufficient_evidence")) return "Not enough evidence in your knowledge base";
  if (r.includes("partial")) return "Only part of the question is covered by docs";
  if (r.includes("uncovered")) return "Some aspects of the ticket are not covered";
  if (r.includes("worst cited distance")) return "Retrieved docs were not close enough to auto-send";
  if (r.includes("no citations")) return "Draft had no verified document citations";
  if (r.includes("attachment")) return "Ticket includes an attachment for human inspection";
  return r;
}
