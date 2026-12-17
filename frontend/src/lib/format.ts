import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export const cn = (...v: ClassValue[]) => twMerge(clsx(v));

export function timeAgo(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso).getTime();
  if (Number.isNaN(d)) return "—";
  const s = Math.round((Date.now() - d) / 1000);
  if (s < 0) return "just now";
  if (s < 60) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.round(m / 60);
  if (h < 48) return `${h}h ago`;
  const days = Math.round(h / 24);
  if (days < 60) return `${days}d ago`;
  const mo = Math.round(days / 30);
  if (mo < 24) return `${mo}mo ago`;
  return `${Math.round(mo / 12)}y ago`;
}

export function fmtDate(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

export function fmtDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? "—"
    : d.toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function num(n?: number | null): string {
  if (n === null || n === undefined) return "—";
  return n.toLocaleString();
}

export function compact(n?: number | null): string {
  if (n === null || n === undefined) return "—";
  return Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(n);
}

export function size(kb?: number | null): string {
  if (kb === null || kb === undefined) return "—";
  if (kb < 1024) return `${kb} KB`;
  if (kb < 1024 * 1024) return `${(kb / 1024).toFixed(1)} MB`;
  return `${(kb / 1024 / 1024).toFixed(2)} GB`;
}

export const label = (s?: string | null) => (s ? s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase()) : "—");

export const CATEGORY_LABELS: Record<string, string> = {
  code_quality: "Code quality",
  security: "Security",
  documentation: "Documentation",
  dependencies: "Dependencies",
  testing: "Testing",
  maintenance: "Maintenance",
  architecture: "Architecture",
  activity: "Activity",
  performance: "Performance",
  production_readiness: "Production readiness",
  configuration: "Configuration",
  maintainability: "Maintainability",
};

/** Finding categories, in display order. */
export const FINDING_CATEGORIES = [
  "security", "code_quality", "architecture", "performance", "dependencies", "documentation", "testing",
  "configuration", "production_readiness", "maintainability",
] as const;
