import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { MetricCard } from "../components/MetricCard";
import type { AnalyticsSummaryOut, ReadingOut } from "../types/api";
import { formatNum, formatShortTime } from "../utils/format";

interface AnalyticsPageProps {
  summary: AnalyticsSummaryOut | null;
  history: ReadingOut[];
}

export function AnalyticsPage({ summary, history }: AnalyticsPageProps) {
  const validHistory = history
    .filter((r) => r.data_quality === "VALID")
    .map((r) => ({
      time: formatShortTime(r.timestamp),
      voltage: r.voltage,
      power: r.power,
      correctedPower: r.corrected_power,
    }));

  const statsRows = summary
    ? [
        { name: "Voltage (V)", stats: summary.voltage },
        { name: "Current (A)", stats: summary.current },
        { name: "Power (W)", stats: summary.power },
        { name: "Frequency (Hz)", stats: summary.frequency },
        { name: "Power Factor", stats: summary.power_factor },
      ]
    : [];

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <MetricCard
          label="Total Readings"
          value={summary ? String(summary.total_readings) : "0"}
          subtext={`Valid: ${summary?.valid_readings ?? 0}`}
        />
        <MetricCard
          label="Latest Energy"
          value={formatNum(summary?.energy_latest_kwh, 3, " kWh")}
          accent="emerald"
        />
        <MetricCard
          label="Anomaly Events"
          value={summary ? String(summary.anomaly_events_count) : "0"}
          accent="amber"
        />
        <MetricCard
          label="Sensor Errors"
          value={summary ? String(summary.sensor_error_readings) : "0"}
          accent="rose"
        />
      </div>

      {validHistory.length > 0 ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <h3 className="mb-3 text-sm font-semibold">Voltage Trend (V)</h3>
            <div className="h-60">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={validHistory}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#334155" opacity={0.25} />
                  <XAxis dataKey="time" tick={{ fontSize: 10 }} minTickGap={20} />
                  <YAxis tick={{ fontSize: 10 }} domain={["auto", "auto"]} width={48} />
                  <Tooltip />
                  <Area
                    type="monotone"
                    dataKey="voltage"
                    stroke="#38bdf8"
                    fill="#38bdf8"
                    fillOpacity={0.18}
                    isAnimationActive={false}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
            <h3 className="mb-3 text-sm font-semibold">Power vs. 230V Corrected Power (W)</h3>
            <div className="h-60">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={validHistory}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#334155" opacity={0.25} />
                  <XAxis dataKey="time" tick={{ fontSize: 10 }} minTickGap={20} />
                  <YAxis tick={{ fontSize: 10 }} domain={["auto", "auto"]} width={48} />
                  <Tooltip />
                  <Area
                    type="monotone"
                    dataKey="power"
                    stroke="#10b981"
                    fill="#10b981"
                    fillOpacity={0.2}
                    isAnimationActive={false}
                  />
                  <Area
                    type="monotone"
                    dataKey="correctedPower"
                    stroke="#a855f7"
                    fill="#a855f7"
                    fillOpacity={0.1}
                    isAnimationActive={false}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500 dark:border-slate-800">
          No historical valid data available yet for trend charts.
        </div>
      )}

      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-200 text-slate-500 dark:border-slate-800 dark:text-slate-400">
            <tr>
              <th className="px-4 py-3">Metric</th>
              <th className="px-4 py-3">Count</th>
              <th className="px-4 py-3">Mean</th>
              <th className="px-4 py-3">Std Dev</th>
              <th className="px-4 py-3">Min</th>
              <th className="px-4 py-3">Max</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 font-mono dark:divide-slate-800">
            {statsRows.map((row) => (
              <tr key={row.name}>
                <td className="px-4 py-2.5 font-sans font-medium">{row.name}</td>
                <td className="px-4 py-2.5">{row.stats.count}</td>
                <td className="px-4 py-2.5">{formatNum(row.stats.mean, 3)}</td>
                <td className="px-4 py-2.5">{formatNum(row.stats.std, 3)}</td>
                <td className="px-4 py-2.5">{formatNum(row.stats.min, 3)}</td>
                <td className="px-4 py-2.5">{formatNum(row.stats.max, 3)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
