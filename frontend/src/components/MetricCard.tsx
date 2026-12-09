import type { ReactNode } from "react";

interface MetricCardProps {
  label: string;
  value: string;
  subtext?: string;
  icon?: ReactNode;
  accent?: "default" | "sky" | "amber" | "rose" | "emerald";
}

const ACCENT_MAP: Record<NonNullable<MetricCardProps["accent"]>, string> = {
  default: "border-slate-200 dark:border-slate-800",
  sky: "border-sky-500/30 dark:border-sky-500/30",
  amber: "border-amber-500/30 dark:border-amber-500/30",
  rose: "border-rose-500/40 dark:border-rose-500/40",
  emerald: "border-emerald-500/30 dark:border-emerald-500/30",
};

export function MetricCard({
  label,
  value,
  subtext,
  icon,
  accent = "default",
}: MetricCardProps) {
  return (
    <div
      className={`rounded-xl border bg-white p-4 shadow-sm dark:bg-slate-900/90 ${ACCENT_MAP[accent]}`}
    >
      <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
        <span>{label}</span>
        {icon}
      </div>
      <div className="mt-2 font-mono text-2xl font-semibold text-slate-900 dark:text-slate-50">
        {value}
      </div>
      {subtext && (
        <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">{subtext}</div>
      )}
    </div>
  );
}
