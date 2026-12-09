import {
  Activity,
  AlertTriangle,
  Bell,
  CheckCircle2,
  Cpu,
  Gauge,
  Radio,
  Zap,
} from "lucide-react";
import { ExplainableFaultCard } from "../components/ExplainableFaultCard";
import { MetricCard } from "../components/MetricCard";
import type {
  AnomalyEventOut,
  DeviceSummaryOut,
  HealthOut,
  LatestReadingOut,
} from "../types/api";
import { formatNum, formatUtcTimestamp } from "../utils/format";

interface OverviewPageProps {
  latest: LatestReadingOut | null;
  devices: DeviceSummaryOut[];
  anomalies: AnomalyEventOut[];
  health: HealthOut | null;
  notificationsEnabled: boolean;
  onEnableNotifications: () => void;
  onConfirmLabel: (eventId: number, label: string) => Promise<void>;
  onOpenHistory: () => void;
  mobileFocused?: boolean;
}

export function OverviewPage({
  latest,
  devices,
  anomalies,
  health,
  notificationsEnabled,
  onEnableNotifications,
  onConfirmLabel,
  onOpenHistory,
  mobileFocused = false,
}: OverviewPageProps) {
  const reading = latest?.reading ?? null;
  const inf = latest?.inference ?? null;
  const primaryDevice =
    (reading ? devices.find((d) => d.device_id === reading.device_id) : undefined) ??
    devices[0] ??
    null;
  const latestAnomaly = anomalies[0] ?? null;

  const isFaultNow = Boolean(inf?.is_anomaly || inf?.sensor_fault);
  const matchingFaultEvent =
    isFaultNow && latestAnomaly && reading && latestAnomaly.reading_id === reading.id
      ? latestAnomaly
      : null;

  return (
    <div className="space-y-5">
      {/* Fault Detected Right Now Banner */}
      <div
        className={`rounded-2xl border p-4 shadow-sm ${
          isFaultNow
            ? "border-rose-500/50 bg-rose-500/10"
            : reading
            ? "border-emerald-500/40 bg-emerald-500/10"
            : "border-slate-300 bg-slate-100 dark:border-slate-800 dark:bg-slate-900"
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            {isFaultNow ? (
              <AlertTriangle className="h-7 w-7 text-rose-500" />
            ) : (
              <CheckCircle2 className="h-7 w-7 text-emerald-500" />
            )}
            <div>
              <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                Fault Status Right Now
              </div>
              <div className="text-lg font-bold text-slate-900 dark:text-slate-50">
                {!reading
                  ? "Waiting for first sensor reading..."
                  : isFaultNow
                  ? `FAULT DETECTED: ${(inf?.event_category || "anomaly").replace(/_/g, " ")}`
                  : "Normal Operation — No Active Fault"}
              </div>
              {inf && (
                <p className="mt-0.5 text-xs text-slate-600 dark:text-slate-300">
                  {inf.explanation}
                </p>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onEnableNotifications}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium ${
                notificationsEnabled
                  ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-500"
                  : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
              }`}
            >
              <Bell className="h-3.5 w-3.5" />
              {notificationsEnabled ? "Fault Alerts Active" : "Enable Fault Alerts"}
            </button>
            {mobileFocused && (
              <button
                type="button"
                onClick={onOpenHistory}
                className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white dark:bg-sky-600"
              >
                Fault History ({anomalies.length})
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Live Electrical Monitoring Values */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <MetricCard
          label="Voltage"
          value={formatNum(reading?.voltage, 2, " V")}
          subtext={reading ? formatUtcTimestamp(reading.timestamp) : "No data"}
          icon={<Zap className="h-4 w-4 text-sky-500" />}
          accent="sky"
        />
        <MetricCard
          label="Current"
          value={formatNum(reading?.current, 3, " A")}
          subtext={reading ? `Quality: ${reading.data_quality}` : "—"}
          icon={<Activity className="h-4 w-4 text-amber-500" />}
          accent="amber"
        />
        <MetricCard
          label="Power"
          value={formatNum(reading?.power, 2, " W")}
          subtext={
            reading?.corrected_power !== null && reading?.corrected_power !== undefined
              ? `230V norm: ${reading.corrected_power.toFixed(1)} W`
              : "Active power"
          }
          icon={<Gauge className="h-4 w-4 text-emerald-500" />}
          accent="emerald"
        />
        <MetricCard
          label="Energy"
          value={formatNum(reading?.energy, 3, " kWh")}
          subtext="Cumulative meter"
        />
        <MetricCard
          label="Frequency"
          value={formatNum(reading?.frequency, 1, " Hz")}
          subtext={`PF: ${formatNum(reading?.power_factor, 2)}`}
        />
        <MetricCard
          label="Device & Health"
          value={primaryDevice ? primaryDevice.connectivity_status.toUpperCase() : "NO DEVICE"}
          subtext={
            health
              ? `API ${health.status} • Sensor ${primaryDevice?.sensor_status ?? "—"}`
              : "Backend unreachable"
          }
          icon={<Radio className="h-4 w-4 text-sky-400" />}
        />
      </div>

      {/* Explainable Layer for Active or Latest Incident */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-slate-600 dark:text-slate-300">
            <Cpu className="h-4 w-4 text-sky-500" />
            {matchingFaultEvent
              ? "Active Incident Explainability (Why Fault Occurred)"
              : "Latest Recorded Incident Explainability"}
          </h2>
          {anomalies.length > 0 && (
            <button
              type="button"
              onClick={onOpenHistory}
              className="text-xs font-medium text-sky-500 hover:underline"
            >
              View all {anomalies.length} incidents →
            </button>
          )}
        </div>

        {matchingFaultEvent || latestAnomaly ? (
          <ExplainableFaultCard
            event={(matchingFaultEvent || latestAnomaly)!}
            onConfirmLabel={onConfirmLabel}
            compact={mobileFocused}
          />
        ) : (
          <div className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500 dark:border-slate-800 dark:text-slate-400">
            No anomaly or sensor fault incidents recorded yet.
          </div>
        )}
      </div>
    </div>
  );
}
