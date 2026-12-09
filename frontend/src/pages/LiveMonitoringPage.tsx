import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { MetricCard } from "../components/MetricCard";
import type { LatestReadingOut, ReadingOut } from "../types/api";
import { formatNum, formatShortTime, formatUtcTimestamp } from "../utils/format";

export type TimeWindowKey = "5m" | "15m" | "1h" | "24h" | "all";

interface LiveMonitoringPageProps {
  latest: LatestReadingOut | null;
  history: ReadingOut[];
  windowKey: TimeWindowKey;
  onChangeWindow: (w: TimeWindowKey) => void;
}

const WINDOWS: Array<{ key: TimeWindowKey; label: string }> = [
  { key: "5m", label: "5 Min" },
  { key: "15m", label: "15 Min" },
  { key: "1h", label: "1 Hour" },
  { key: "24h", label: "24 Hours" },
  { key: "all", label: "All" },
];

export function LiveMonitoringPage({
  latest,
  history,
  windowKey,
  onChangeWindow,
}: LiveMonitoringPageProps) {
  const reading = latest?.reading ?? null;
  const chartData = history
    .filter((r) => r.data_quality === "VALID")
    .map((r) => ({
      time: formatShortTime(r.timestamp),
      voltage: r.voltage,
      current: r.current,
      power: r.power,
    }));

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Live Telemetry Streams</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Latest sample: {reading ? formatUtcTimestamp(reading.timestamp) : "No readings yet"}
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {WINDOWS.map((w) => (
            <button
              key={w.key}
              type="button"
              onClick={() => onChangeWindow(w.key)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                windowKey === w.key
                  ? "bg-sky-600 text-white"
                  : "border border-slate-300 bg-white text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
              }`}
            >
              {w.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <MetricCard label="Voltage" value={formatNum(reading?.voltage, 2, " V")} accent="sky" />
        <MetricCard label="Current" value={formatNum(reading?.current, 3, " A")} accent="amber" />
        <MetricCard label="Power" value={formatNum(reading?.power, 2, " W")} accent="emerald" />
        <MetricCard
          label="PF / Frequency"
          value={`${formatNum(reading?.power_factor, 2)} / ${formatNum(reading?.frequency, 1, " Hz")}`}
        />
      </div>

      {chartData.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500 dark:border-slate-800 dark:text-slate-400">
          No valid telemetry points in the selected time window.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <ChartPanel title="Voltage (V)" data={chartData} dataKey="voltage" color="#38bdf8" />
          <ChartPanel title="Current (A)" data={chartData} dataKey="current" color="#f59e0b" />
          <ChartPanel title="Active Power (W)" data={chartData} dataKey="power" color="#10b981" />
        </div>
      )}
    </div>
  );
}

function ChartPanel({
  title,
  data,
  dataKey,
  color,
}: {
  title: string;
  data: Array<Record<string, unknown>>;
  dataKey: string;
  color: string;
}) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-3 text-sm font-semibold">{title}</div>
      <div className="h-56 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data}>
            <CartesianGrid strokeDasharray="3 3" stroke="#334155" opacity={0.25} />
            <XAxis dataKey="time" tick={{ fontSize: 10 }} minTickGap={20} />
            <YAxis tick={{ fontSize: 10 }} domain={["auto", "auto"]} width={48} />
            <Tooltip />
            <Line
              type="monotone"
              dataKey={dataKey}
              stroke={color}
              strokeWidth={2}
              dot={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
