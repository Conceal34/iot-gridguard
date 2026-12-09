import { Cpu, Radio } from "lucide-react";
import type { DeviceSummaryOut } from "../types/api";
import { formatUtcTimestamp } from "../utils/format";

interface DevicesPageProps {
  devices: DeviceSummaryOut[];
}

export function DevicesPage({ devices }: DevicesPageProps) {
  if (devices.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500 dark:border-slate-800 dark:text-slate-400">
        No ESP32 nodes have reported telemetry yet.
      </div>
    );
  }

  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
      {devices.map((dev) => {
        const online = dev.connectivity_status === "online";
        const sensorOk = dev.sensor_status === "ok";
        return (
          <div
            key={dev.device_id}
            className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <Cpu className="h-5 w-5 text-sky-500" />
                <div>
                  <div className="font-semibold">{dev.name}</div>
                  <div className="font-mono text-xs text-slate-500">{dev.device_id}</div>
                </div>
              </div>
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                  online
                    ? "bg-emerald-500/15 text-emerald-500"
                    : "bg-rose-500/15 text-rose-500"
                }`}
              >
                <Radio className="h-3 w-3" />
                {dev.connectivity_status.toUpperCase()}
              </span>
            </div>

            <div className="mt-4 grid grid-cols-2 gap-3 text-xs">
              <div>
                <span className="text-slate-500">Last Seen:</span>
                <div className="font-mono">{formatUtcTimestamp(dev.last_seen_at)}</div>
              </div>
              <div>
                <span className="text-slate-500">Sensor Status:</span>
                <div className={`font-semibold ${sensorOk ? "text-emerald-500" : "text-amber-500"}`}>
                  {dev.sensor_status}
                </div>
              </div>
              <div>
                <span className="text-slate-500">Last Data Quality:</span>
                <div className="font-mono">{dev.last_data_quality || "—"}</div>
              </div>
              <div>
                <span className="text-slate-500">Last Sequence / Uptime:</span>
                <div className="font-mono">
                  #{dev.last_seq ?? "—"} • {dev.last_uptime_ms ?? "—"} ms
                </div>
              </div>
              <div>
                <span className="text-slate-500">Packet Gaps / Resets:</span>
                <div className="font-mono">
                  {dev.packet_loss_count} gaps • {dev.power_reset_count} resets
                </div>
              </div>
              <div>
                <span className="text-slate-500">ESP32 Buffer Drops:</span>
                <div className="font-mono">{dev.buffered_dropped_total}</div>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
