export function formatNum(val: number | null | undefined, digits = 2, suffix = ""): string {
  if (val === null || val === undefined || Number.isNaN(val)) {
    return "—";
  }
  return `${val.toFixed(digits)}${suffix}`;
}

export function formatUtcTimestamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export function formatShortTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export function severityBadgeClass(severity: string): string {
  switch (severity.toLowerCase()) {
    case "high":
      return "bg-rose-500/15 text-rose-400 border-rose-500/40";
    case "medium":
      return "bg-amber-500/15 text-amber-400 border-amber-500/40";
    case "low":
      return "bg-sky-500/15 text-sky-400 border-sky-500/40";
    default:
      return "bg-emerald-500/15 text-emerald-400 border-emerald-500/40";
  }
}
