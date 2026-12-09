import { useState } from "react";
import { FlaskConical } from "lucide-react";
import { apiClient } from "../api/client";
import type { InferenceSummaryOut, MLPredictOut, MLStatusOut } from "../types/api";
import { formatUtcTimestamp } from "../utils/format";

interface MLInsightsPageProps {
  mlStatus: MLStatusOut | null;
  predictions: InferenceSummaryOut[];
}

export function MLInsightsPage({ mlStatus, predictions }: MLInsightsPageProps) {
  const [voltage, setVoltage] = useState("230");
  const [current, setCurrent] = useState("0.2");
  const [power, setPower] = useState("30");
  const [frequency, setFrequency] = useState("50");
  const [pf, setPf] = useState("0.67");
  const [probeResult, setProbeResult] = useState<MLPredictOut | null>(null);
  const [probeError, setProbeError] = useState<string | null>(null);

  const handleProbe = async (e: React.FormEvent) => {
    e.preventDefault();
    setProbeError(null);
    try {
      const parseOpt = (raw: string): number | null =>
        raw.trim() === "" ? null : Number(raw);
      const res = await apiClient.predictProbe({
        voltage: parseOpt(voltage),
        current: parseOpt(current),
        power: parseOpt(power),
        frequency: parseOpt(frequency),
        power_factor: parseOpt(pf),
      });
      setProbeResult(res);
    } catch (err) {
      setProbeError(err instanceof Error ? err.message : "Prediction failed");
    }
  };

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="text-xs uppercase text-slate-500">Model A: Rule Detector</div>
          <div className="mt-1 font-mono text-base font-semibold">
            {mlStatus?.rule_detector.version || "rule-v1.0"}
          </div>
          <div className="mt-1 text-xs text-emerald-500">
            {mlStatus?.rule_detector.available ? "Active (Always On)" : "Unavailable"}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="text-xs uppercase text-slate-500">Model B: Isolation Forest</div>
          <div className="mt-1 font-mono text-base font-semibold">
            {mlStatus?.isolation_forest.version || "Not trained"}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs">
            <span
              className={
                mlStatus?.isolation_forest.available ? "text-emerald-500" : "text-slate-400"
              }
            >
              {mlStatus?.isolation_forest.available ? "Available" : "Unavailable"}
            </span>
            {mlStatus?.isolation_forest.experimental && (
              <span className="rounded bg-amber-500/15 px-2 py-0.5 text-amber-500">
                Experimental ({mlStatus.isolation_forest.training_samples ?? 0} samples)
              </span>
            )}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="text-xs uppercase text-slate-500">Model C: Random Forest</div>
          <div className="mt-1 font-mono text-base font-semibold">
            {mlStatus?.random_forest.version || "Awaiting labeled data"}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {mlStatus?.random_forest.available ? "Trained" : "Requires >= 2 labeled classes"}
          </div>
        </div>
      </div>

      {/* Interactive Inference Probe */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold">
          <FlaskConical className="h-4 w-4 text-sky-500" />
          Test Inference Endpoint (POST /api/v1/ml/predict)
        </div>
        <form onSubmit={handleProbe} className="grid grid-cols-2 gap-3 sm:grid-cols-6">
          {[
            { label: "Voltage (V)", val: voltage, set: setVoltage },
            { label: "Current (A)", val: current, set: setCurrent },
            { label: "Power (W)", val: power, set: setPower },
            { label: "Freq (Hz)", val: frequency, set: setFrequency },
            { label: "PF", val: pf, set: setPf },
          ].map((f) => (
            <label key={f.label} className="text-xs text-slate-500">
              {f.label}
              <input
                type="number"
                step="any"
                value={f.val}
                onChange={(e) => f.set(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              />
            </label>
          ))}
          <div className="flex items-end">
            <button
              type="submit"
              className="w-full rounded-lg bg-sky-600 px-3 py-2 text-xs font-medium text-white hover:bg-sky-500"
            >
              Run Predict
            </button>
          </div>
        </form>
        {probeError && <p className="mt-2 text-xs text-rose-500">{probeError}</p>}
        {probeResult && (
          <div className="mt-3 rounded-lg bg-slate-50 p-3 text-xs dark:bg-slate-800/70">
            <div className="font-semibold">
              Result: {probeResult.event_category} ({probeResult.detection_method}) •{" "}
              {probeResult.is_anomaly ? "ANOMALY" : "NORMAL"}
              {probeResult.anomaly_score !== null && ` • score=${probeResult.anomaly_score.toFixed(4)}`}
            </div>
            <div className="mt-1 text-slate-600 dark:text-slate-300">{probeResult.explanation}</div>
          </div>
        )}
      </div>

      {/* Recent Inference Predictions */}
      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <div className="border-b border-slate-200 px-4 py-3 text-sm font-semibold dark:border-slate-800">
          Recent Model Predictions
        </div>
        {predictions.length === 0 ? (
          <div className="p-6 text-center text-xs text-slate-500">No predictions recorded yet.</div>
        ) : (
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
              <tr>
                <th className="px-4 py-2">Evaluated At</th>
                <th className="px-4 py-2">Device</th>
                <th className="px-4 py-2">Prediction</th>
                <th className="px-4 py-2">Method</th>
                <th className="px-4 py-2">Score</th>
                <th className="px-4 py-2">Model</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 font-mono dark:divide-slate-800">
              {predictions.map((p) => (
                <tr key={p.reading_id}>
                  <td className="px-4 py-2 font-sans">{formatUtcTimestamp(p.evaluated_at)}</td>
                  <td className="px-4 py-2">{p.device_id}</td>
                  <td className="px-4 py-2">
                    {p.event_category} {p.experimental ? "(exp)" : ""}
                  </td>
                  <td className="px-4 py-2">{p.detection_method}</td>
                  <td className="px-4 py-2">
                    {p.anomaly_score !== null ? p.anomaly_score.toFixed(4) : "—"}
                  </td>
                  <td className="px-4 py-2">{p.model_version}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
