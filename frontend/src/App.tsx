import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Capacitor } from "@capacitor/core";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Cpu,
  LayoutDashboard,
  Moon,
  Radio,
  RefreshCw,
  Settings,
  Smartphone,
  Sun,
  Zap,
} from "lucide-react";
import { apiClient, getApiBaseUrl } from "./api/client";
import { ServerSettingsModal } from "./components/ServerSettingsModal";
import { AnalyticsPage } from "./pages/AnalyticsPage";
import { AnomaliesPage } from "./pages/AnomaliesPage";
import { DevicesPage } from "./pages/DevicesPage";
import { LiveMonitoringPage, type TimeWindowKey } from "./pages/LiveMonitoringPage";
import { MLInsightsPage } from "./pages/MLInsightsPage";
import { OverviewPage } from "./pages/OverviewPage";
import type {
  AnalyticsSummaryOut,
  AnomalyEventOut,
  DeviceSummaryOut,
  HealthOut,
  InferenceSummaryOut,
  LatestReadingOut,
  MLStatusOut,
  ReadingOut,
} from "./types/api";
import {
  checkNotificationPermission,
  ensureNotificationPermission,
  notifyFaultsBatch,
} from "./utils/notifications";

type PageKey = "overview" | "live" | "analytics" | "anomalies" | "devices" | "ml";

function computeStartIso(windowKey: TimeWindowKey): string | undefined {
  const now = Date.now();
  const map: Record<TimeWindowKey, number | null> = {
    "5m": 5 * 60 * 1000,
    "15m": 15 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "24h": 24 * 60 * 60 * 1000,
    all: null,
  };
  const delta = map[windowKey];
  return delta ? new Date(now - delta).toISOString() : undefined;
}

export function App() {
  const isNativeAndroid = Capacitor.isNativePlatform();
  const [mobileMode, setMobileMode] = useState<boolean>(() => {
    if (isNativeAndroid) return true;
    return new URLSearchParams(window.location.search).get("mode") === "mobile";
  });
  const [activePage, setActivePage] = useState<PageKey>("overview");
  const [darkMode, setDarkMode] = useState<boolean>(() => localStorage.getItem("gg_theme") !== "light");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [windowKey, setWindowKey] = useState<TimeWindowKey>("15m");
  const [notificationsEnabled, setNotificationsEnabled] = useState(false);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [health, setHealth] = useState<HealthOut | null>(null);
  const [latest, setLatest] = useState<LatestReadingOut | null>(null);
  const [history, setHistory] = useState<ReadingOut[]>([]);
  const [summary, setSummary] = useState<AnalyticsSummaryOut | null>(null);
  const [anomalies, setAnomalies] = useState<AnomalyEventOut[]>([]);
  const [devices, setDevices] = useState<DeviceSummaryOut[]>([]);
  const [mlStatus, setMlStatus] = useState<MLStatusOut | null>(null);
  const [predictions, setPredictions] = useState<InferenceSummaryOut[]>([]);
  const inFlightRef = useRef(false);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
    localStorage.setItem("gg_theme", darkMode ? "dark" : "light");
  }, [darkMode]);

  useEffect(() => {
    void checkNotificationPermission().then(setNotificationsEnabled);
  }, []);

  const fetchAll = useCallback(
    async (manual = false) => {
      if (inFlightRef.current) return;
      inFlightRef.current = true;
      if (manual) setLoading(true);
      setError(null);
      try {
        const startTime = computeStartIso(windowKey);
        const [hRes, devRes, anomRes] = await Promise.all([
          apiClient.getHealth(),
          apiClient.getDevices(),
          apiClient.getAnomalies(undefined, 100),
        ]);

        setHealth(hRes);
        setDevices(devRes);
        setAnomalies(anomRes);

        if (!mobileMode) {
          const [sumRes, histRes, mlRes, predRes] = await Promise.all([
            apiClient.getAnalyticsSummary(),
            apiClient.getReadingsHistory({ start_time: startTime, limit: 300 }),
            apiClient.getMLStatus(),
            apiClient.getRecentPredictions(25),
          ]);
          setSummary(sumRes);
          setHistory(histRes);
          setMlStatus(mlRes);
          setPredictions(predRes);
        }

        if (anomRes.length > 0) {
          await notifyFaultsBatch(anomRes);
        }

        try {
          const latestRes = await apiClient.getLatestReading();
          setLatest(latestRes);
        } catch (err) {
          if (err instanceof Error && err.message.startsWith("HTTP 404")) {
            setLatest(null);
          } else {
            throw err;
          }
        }
      } catch (err) {
        setHealth(null);
        setError(err instanceof Error ? err.message : "Failed to reach GridGuard backend");
      } finally {
        inFlightRef.current = false;
        setLoading(false);
      }
    },
    [windowKey, mobileMode]
  );

  useEffect(() => {
    void fetchAll();
    const timer = window.setInterval(() => {
      void fetchAll();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [fetchAll]);

  const handleEnableNotifications = async () => {
    const granted = await ensureNotificationPermission();
    setNotificationsEnabled(granted);
  };

  const handleConfirmLabel = async (eventId: number, label: string) => {
    const updated = await apiClient.confirmAnomalyLabel(eventId, label);
    setAnomalies((prev) => prev.map((a) => (a.id === updated.id ? updated : a)));
  };

  const navItems = useMemo(() => {
    if (mobileMode) {
      return [
        { key: "overview" as const, label: "Live Now", icon: LayoutDashboard },
        { key: "anomalies" as const, label: "Fault History", icon: AlertTriangle },
      ];
    }
    return [
      { key: "overview" as const, label: "Overview", icon: LayoutDashboard },
      { key: "live" as const, label: "Live Monitoring", icon: Activity },
      { key: "analytics" as const, label: "Analytics", icon: BarChart3 },
      { key: "anomalies" as const, label: "Anomaly Detection", icon: AlertTriangle },
      { key: "devices" as const, label: "Devices", icon: Radio },
      { key: "ml" as const, label: "ML Insights", icon: Cpu },
    ];
  }, [mobileMode]);

  const effectivePage: PageKey =
    mobileMode && activePage !== "overview" && activePage !== "anomalies"
      ? "overview"
      : activePage;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <div className="flex min-h-screen flex-col md:flex-row">
        {/* Desktop Sidebar */}
        {!mobileMode && (
          <aside className="hidden w-60 shrink-0 border-r border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900 md:flex md:flex-col">
            <div className="flex items-center gap-2.5 px-2 py-2">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-600 text-white">
                <Zap className="h-5 w-5" />
              </div>
              <div>
                <div className="text-sm font-bold tracking-tight">GridGuard</div>
                <div className="text-[11px] text-slate-500">IoT Grid Monitor</div>
              </div>
            </div>

            <nav className="mt-6 space-y-1">
              {navItems.map((item) => {
                const Icon = item.icon;
                const active = effectivePage === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => setActivePage(item.key)}
                    className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-xs font-medium transition ${
                      active
                        ? "bg-sky-600 text-white"
                        : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                    }`}
                  >
                    <Icon className="h-4 w-4" />
                    {item.label}
                  </button>
                );
              })}
            </nav>

            <div className="mt-auto rounded-lg border border-slate-200 p-3 text-[11px] text-slate-500 dark:border-slate-800 dark:text-slate-400">
              <div className="font-medium text-slate-700 dark:text-slate-300">API Endpoint</div>
              <div className="mt-0.5 truncate font-mono">{getApiBaseUrl()}</div>
            </div>
          </aside>
        )}

        <div className="flex flex-1 flex-col pb-16 md:pb-0">
          {/* Header */}
          <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 bg-white/90 px-4 py-3 backdrop-blur dark:border-slate-800 dark:bg-slate-950/90">
            <div className="flex items-center gap-2">
              {mobileMode && <Zap className="h-5 w-5 text-sky-500" />}
              <h1 className="text-sm font-semibold sm:text-base">
                {navItems.find((n) => n.key === effectivePage)?.label || "GridGuard"}
              </h1>
              {health ? (
                <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-500">
                  API OK
                </span>
              ) : (
                <span className="rounded-full bg-rose-500/15 px-2 py-0.5 text-[10px] font-medium text-rose-500">
                  OFFLINE
                </span>
              )}
            </div>

            <div className="flex items-center gap-1.5">
              {!isNativeAndroid && (
                <button
                  type="button"
                  onClick={() => setMobileMode((v) => !v)}
                  title="Toggle Android / Mobile Preview"
                  className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs ${
                    mobileMode
                      ? "border-sky-500/50 bg-sky-500/15 text-sky-500"
                      : "border-slate-300 dark:border-slate-700"
                  }`}
                >
                  <Smartphone className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">{mobileMode ? "APK View" : "Web View"}</span>
                </button>
              )}
              <button
                type="button"
                onClick={() => void fetchAll(true)}
                title="Refresh now"
                className="rounded-lg border border-slate-300 p-1.5 hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
              >
                <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
              </button>
              <button
                type="button"
                onClick={() => setDarkMode((d) => !d)}
                title="Toggle dark/light theme"
                className="rounded-lg border border-slate-300 p-1.5 hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
              >
                {darkMode ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
              </button>
              <button
                type="button"
                onClick={() => setSettingsOpen(true)}
                title="Backend connection settings"
                className="rounded-lg border border-slate-300 p-1.5 hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
              >
                <Settings className="h-4 w-4" />
              </button>
            </div>
          </header>

          {/* Main Content */}
          <main className="mx-auto w-full max-w-7xl flex-1 p-4 sm:p-6">
            {error && (
              <div className="mb-4 rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-400">
                Connection error ({getApiBaseUrl()}): {error}
              </div>
            )}

            {effectivePage === "overview" && (
              <OverviewPage
                latest={latest}
                devices={devices}
                anomalies={anomalies}
                health={health}
                notificationsEnabled={notificationsEnabled}
                onEnableNotifications={handleEnableNotifications}
                onConfirmLabel={handleConfirmLabel}
                onOpenHistory={() => setActivePage("anomalies")}
                mobileFocused={mobileMode}
              />
            )}
            {effectivePage === "live" && (
              <LiveMonitoringPage
                latest={latest}
                history={history}
                windowKey={windowKey}
                onChangeWindow={setWindowKey}
              />
            )}
            {effectivePage === "analytics" && (
              <AnalyticsPage summary={summary} history={history} />
            )}
            {effectivePage === "anomalies" && (
              <AnomaliesPage
                anomalies={anomalies}
                onConfirmLabel={handleConfirmLabel}
                compact={mobileMode}
              />
            )}
            {effectivePage === "devices" && <DevicesPage devices={devices} />}
            {effectivePage === "ml" && (
              <MLInsightsPage mlStatus={mlStatus} predictions={predictions} />
            )}
          </main>
        </div>
      </div>

      {/* Bottom Mobile Navigation (APK mode & small screens) */}
      <nav
        className={`fixed bottom-0 left-0 right-0 z-40 flex border-t border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900 ${
          mobileMode ? "" : "md:hidden"
        }`}
      >
        {navItems.map((item) => {
          const Icon = item.icon;
          const active = effectivePage === item.key;
          return (
            <button
              key={item.key}
              type="button"
              onClick={() => setActivePage(item.key)}
              className={`flex flex-1 flex-col items-center gap-0.5 py-2 text-[11px] font-medium ${
                active ? "text-sky-500" : "text-slate-500 dark:text-slate-400"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span className="truncate">{item.label}</span>
            </button>
          );
        })}
      </nav>

      <ServerSettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onSaved={() => void fetchAll()}
      />
    </div>
  );
}

export default App;
