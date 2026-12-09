import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ExplainableFaultCard } from "../components/ExplainableFaultCard";
import type { AnomalyEventOut } from "../types/api";
import { formatShortTime } from "../utils/format";

interface AnomaliesPageProps {
  anomalies: AnomalyEventOut[];
  onConfirmLabel: (eventId: number, label: string) => Promise<void>;
  compact?: boolean;
}

export function AnomaliesPage({
  anomalies,
  onConfirmLabel,
  compact = false,
}: AnomaliesPageProps) {
  const [severityFilter, setSeverityFilter] = useState<string>("all");

  const filtered =
    severityFilter === "all"
      ? anomalies
      : anomalies.filter((a) => a.severity.toLowerCase() === severityFilter);

  const timelineData = filtered
    .slice(0, 30)
    .reverse()
    .map((a) => ({
      time: formatShortTime(a.event_timestamp),
      score: a.anomaly_score ?? 0,
      category: a.event_category,
    }));

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Fault &amp; Anomaly Incident History</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Every incident includes supporting measurements, rule triggers, and baseline feature deviations.
          </p>
        </div>

        <div className="flex gap-1.5">
          {["all", "high", "medium", "low"].map((sev) => (
            <button
              key={sev}
              type="button"
              onClick={() => setSeverityFilter(sev)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium uppercase ${
                severityFilter === sev
                  ? "bg-sky-600 text-white"
                  : "border border-slate-300 bg-white text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
              }`}
            >
              {sev}
            </button>
          ))}
        </div>
      </div>

      {!compact && timelineData.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="mb-3 text-sm font-semibold">Anomaly Score Timeline</div>
          <div className="h-48">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={timelineData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#334155" opacity={0.25} />
                <XAxis dataKey="time" tick={{ fontSize: 10 }} />
                <YAxis tick={{ fontSize: 10 }} width={44} />
                <Tooltip />
                <Bar dataKey="score" fill="#f59e0b" radius={[4, 4, 0, 0]} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {filtered.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500 dark:border-slate-800 dark:text-slate-400">
          No anomaly or fault events match the current filter.
        </div>
      ) : (
        <div className="space-y-3">
          {filtered.map((event) => (
            <ExplainableFaultCard
              key={event.id}
              event={event}
              onConfirmLabel={onConfirmLabel}
              compact={compact}
            />
          ))}
        </div>
      )}
    </div>
  );
}
