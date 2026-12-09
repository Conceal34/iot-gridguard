import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Info, PlugZap, ShieldAlert } from "lucide-react";
import type { AnomalyEventOut } from "../types/api";
import { formatNum, formatUtcTimestamp, severityBadgeClass } from "../utils/format";

interface ExplainableFaultCardProps {
  event: AnomalyEventOut;
  onConfirmLabel?: (eventId: number, label: string) => Promise<void>;
  compact?: boolean;
}

const PRESET_LABELS = [
  "normal_load_switch",
  "confirmed_under_voltage",
  "confirmed_over_voltage",
  "confirmed_sensor_disconnect",
  "false_positive",
];

export function ExplainableFaultCard({
  event,
  onConfirmLabel,
  compact = false,
}: ExplainableFaultCardProps) {
  const [selectedLabel, setSelectedLabel] = useState(event.confirmed_label || PRESET_LABELS[0]);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    setSelectedLabel(event.confirmed_label || PRESET_LABELS[0]);
    setSaveError(null);
  }, [event.id, event.confirmed_label]);

  const handleConfirm = async () => {
    if (!onConfirmLabel || !selectedLabel.trim()) return;
    setSaving(true);
    setSaveError(null);
    try {
      await onConfirmLabel(event.id, selectedLabel.trim());
    } catch (err) {
      setSaveError(
        err instanceof Error
          ? `${err.message} (check X-API-Key in Settings if auth is enabled)`
          : "Failed to save label"
      );
    } finally {
      setSaving(false);
    }
  };

  const labelOptions =
    event.confirmed_label && !PRESET_LABELS.includes(event.confirmed_label)
      ? [event.confirmed_label, ...PRESET_LABELS]
      : PRESET_LABELS;

  const reading = event.supporting_reading;
  const isLoadEvent =
    event.severity === "info" &&
    (event.event_category === "appliance_plugged_in" ||
      event.event_category === "appliance_unplugged" ||
      event.event_category === "load_type_changed");

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          {isLoadEvent ? (
            <PlugZap className="h-5 w-5 text-sky-500" />
          ) : (
            <ShieldAlert className="h-5 w-5 text-amber-500" />
          )}
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold text-slate-900 dark:text-slate-100">
                {event.event_category.replace(/_/g, " ")}
              </span>
              <span
                className={`rounded-full border px-2 py-0.5 text-xs font-medium uppercase ${severityBadgeClass(
                  event.severity
                )}`}
              >
                {event.severity}
              </span>
              <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-mono text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                {event.detection_method}
              </span>
            </div>
            <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              {event.device_id} • {formatUtcTimestamp(event.event_timestamp)}
              {event.anomaly_score !== null && ` • score ${event.anomaly_score.toFixed(4)}`}
              {event.model_version && ` • ${event.model_version}`}
            </div>
          </div>
        </div>

        {event.confirmed_label ? (
          <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-1 text-xs font-medium text-emerald-500">
            <CheckCircle2 className="h-3.5 w-3.5" />
            Confirmed: {event.confirmed_label}
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 rounded-full border border-slate-300 px-2.5 py-1 text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400">
            <Info className="h-3.5 w-3.5" />
            Model prediction (unconfirmed)
          </span>
        )}
      </div>

      {/* Why did this fault happen? */}
      <div
        className={`mt-3 rounded-lg border p-3 text-sm text-slate-800 dark:text-slate-200 ${
          isLoadEvent
            ? "border-sky-500/25 bg-sky-500/5"
            : "border-amber-500/20 bg-amber-500/5"
        }`}
      >
        <div
          className={`mb-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide ${
            isLoadEvent ? "text-sky-500" : "text-amber-500"
          }`}
        >
          {isLoadEvent ? <PlugZap className="h-3.5 w-3.5" /> : <AlertTriangle className="h-3.5 w-3.5" />}
          {isLoadEvent ? "Load State Change" : "Why this incident triggered"}
        </div>
        <p>{event.explanation}</p>
        {event.triggered_rules.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {event.triggered_rules.map((rule) => (
              <span
                key={rule}
                className="rounded border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-mono text-xs text-amber-600 dark:text-amber-300"
              >
                {rule}
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Supporting measurements at that incident */}
      {reading && (
        <div className="mt-3 grid grid-cols-3 gap-2 sm:grid-cols-6">
          <div className="rounded-lg bg-slate-50 p-2 dark:bg-slate-800/60">
            <div className="text-[10px] uppercase text-slate-500">Voltage</div>
            <div className="font-mono text-xs font-semibold">
              {formatNum(reading.voltage, 1, " V")}
            </div>
          </div>
          <div className="rounded-lg bg-slate-50 p-2 dark:bg-slate-800/60">
            <div className="text-[10px] uppercase text-slate-500">Current</div>
            <div className="font-mono text-xs font-semibold">
              {formatNum(reading.current, 3, " A")}
            </div>
          </div>
          <div className="rounded-lg bg-slate-50 p-2 dark:bg-slate-800/60">
            <div className="text-[10px] uppercase text-slate-500">Power</div>
            <div className="font-mono text-xs font-semibold">
              {formatNum(reading.power, 1, " W")}
            </div>
          </div>
          <div className="rounded-lg bg-slate-50 p-2 dark:bg-slate-800/60">
            <div className="text-[10px] uppercase text-slate-500">Freq</div>
            <div className="font-mono text-xs font-semibold">
              {formatNum(reading.frequency, 1, " Hz")}
            </div>
          </div>
          <div className="rounded-lg bg-slate-50 p-2 dark:bg-slate-800/60">
            <div className="text-[10px] uppercase text-slate-500">PF</div>
            <div className="font-mono text-xs font-semibold">
              {formatNum(reading.power_factor, 2)}
            </div>
          </div>
          <div className="rounded-lg bg-slate-50 p-2 dark:bg-slate-800/60">
            <div className="text-[10px] uppercase text-slate-500">Quality</div>
            <div className="font-mono text-xs font-semibold">{reading.data_quality}</div>
          </div>
        </div>
      )}

      {/* Standardized Feature Deviation Attribution */}
      {event.feature_contributions.length > 0 && (
        <div className="mt-3">
          <div className="mb-1.5 flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            <span>Top Feature Deviations vs. Baseline</span>
            {event.feature_contributions[0]?.regime && (
              <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] normal-case text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                regime: {event.feature_contributions[0].regime}
              </span>
            )}
          </div>
          <div className="space-y-1.5">
            {event.feature_contributions.slice(0, compact ? 3 : 5).map((fc) => {
              const barWidth = Math.min(100, Math.round((Math.abs(fc.z_score) / 6) * 100));
              const barColor =
                Math.abs(fc.z_score) >= 3
                  ? "bg-rose-500"
                  : Math.abs(fc.z_score) >= 1.5
                  ? "bg-amber-500"
                  : "bg-sky-500";
              const unitSuffix = fc.unit ? ` ${fc.unit}` : "";
              return (
                <div key={fc.feature} className="text-xs">
                  <div className="flex flex-wrap justify-between gap-1 font-mono text-slate-700 dark:text-slate-300">
                    <span title={fc.feature}>{fc.display_name || fc.feature}</span>
                    <span>
                      obs {fc.observed}{unitSuffix} vs base {fc.baseline_mean}{unitSuffix} (z=
                      {fc.z_score >= 0 ? "+" : ""}
                      {fc.z_score}
                      {fc.score_delta !== undefined && fc.score_delta !== null && fc.score_delta > 0
                        ? `, +${fc.score_delta.toFixed(4)} risk`
                        : ""}
                      )
                    </span>
                  </div>
                  <div className="mt-0.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                    <div className={`h-full rounded-full ${barColor}`} style={{ width: `${barWidth}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {onConfirmLabel && (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-200 pt-3 dark:border-slate-800">
          <select
            value={selectedLabel}
            onChange={(e) => setSelectedLabel(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
          >
            {labelOptions.map((lbl) => (
              <option key={lbl} value={lbl}>
                {lbl}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={saving}
            onClick={handleConfirm}
            className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {saving ? "Saving..." : "Confirm Label"}
          </button>
          {saveError && <span className="text-xs text-rose-500">{saveError}</span>}
        </div>
      )}
    </div>
  );
}
