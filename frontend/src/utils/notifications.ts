import { Capacitor } from "@capacitor/core";
import { LocalNotifications } from "@capacitor/local-notifications";
import type { AnomalyEventOut } from "../types/api";

const LAST_NOTIFIED_KEY = "gridguard_last_notified_anomaly_id";

export async function checkNotificationPermission(): Promise<boolean> {
  if (Capacitor.isNativePlatform()) {
    try {
      const current = await LocalNotifications.checkPermissions();
      return current.display === "granted";
    } catch {
      return false;
    }
  }
  if (typeof Notification !== "undefined") {
    return Notification.permission === "granted";
  }
  return false;
}

export async function ensureNotificationPermission(): Promise<boolean> {
  if (Capacitor.isNativePlatform()) {
    try {
      const current = await LocalNotifications.checkPermissions();
      if (current.display === "granted") {
        return true;
      }
      const requested = await LocalNotifications.requestPermissions();
      return requested.display === "granted";
    } catch {
      return false;
    }
  }

  if (typeof Notification !== "undefined") {
    if (Notification.permission === "granted") return true;
    if (Notification.permission !== "denied") {
      const res = await Notification.requestPermission();
      return res === "granted";
    }
  }
  return false;
}

export async function notifyFaultIfNew(event: AnomalyEventOut): Promise<boolean> {
  return (await notifyFaultsBatch([event])) > 0;
}

export async function notifyFaultsBatch(events: AnomalyEventOut[]): Promise<number> {
  if (events.length === 0) return 0;

  const granted = await checkNotificationPermission();
  if (!granted) {
    return 0;
  }

  const maxId = Math.max(...events.map((e) => e.id));
  const prevRaw = localStorage.getItem(LAST_NOTIFIED_KEY);
  if (prevRaw === null) {
    // Baseline watermark on first authorized poll so historical faults do not flood the user.
    localStorage.setItem(LAST_NOTIFIED_KEY, String(maxId));
    return 0;
  }

  const prevId = Number(prevRaw) || 0;
  const unseen = events
    .filter((e) => e.id > prevId && e.severity !== "info")
    .sort((a, b) => a.id - b.id)
    .slice(-5);
  if (unseen.length === 0) {
    if (maxId > prevId) {
      localStorage.setItem(LAST_NOTIFIED_KEY, String(maxId));
    }
    return 0;
  }

  let sent = 0;
  if (Capacitor.isNativePlatform()) {
    try {
      await LocalNotifications.schedule({
        notifications: unseen.map((event) => ({
          id: Math.max(1, event.id % 2147483647),
          title: `GridGuard Alert (${event.severity.toUpperCase()}): ${event.event_category.replace(/_/g, " ")}`,
          body: `${event.device_id}: ${event.explanation}`,
          extra: { eventId: event.id },
        })),
      });
      sent = unseen.length;
    } catch {
      return 0;
    }
  } else if (typeof Notification !== "undefined") {
    for (const event of unseen) {
      const title = `GridGuard Alert (${event.severity.toUpperCase()}): ${event.event_category.replace(/_/g, " ")}`;
      const body = `${event.device_id}: ${event.explanation}`;
      new Notification(title, { body });
      sent += 1;
    }
  }

  if (sent > 0) {
    localStorage.setItem(LAST_NOTIFIED_KEY, String(maxId));
  }
  return sent;
}
