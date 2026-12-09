import { Capacitor } from "@capacitor/core";
import { LocalNotifications } from "@capacitor/local-notifications";
import type { AnomalyEventOut } from "../types/api";

const LAST_NOTIFIED_KEY = "gridguard_last_notified_anomaly_id";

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
  const prevRaw = localStorage.getItem(LAST_NOTIFIED_KEY);
  const prevId = prevRaw ? Number(prevRaw) : 0;
  if (event.id <= prevId) {
    return false;
  }

  localStorage.setItem(LAST_NOTIFIED_KEY, String(event.id));
  const title = `GridGuard Alert (${event.severity.toUpperCase()}): ${event.event_category.replace(/_/g, " ")}`;
  const body = `${event.device_id}: ${event.explanation}`;

  if (Capacitor.isNativePlatform()) {
    try {
      const perm = await LocalNotifications.checkPermissions();
      if (perm.display === "granted") {
        await LocalNotifications.schedule({
          notifications: [
            {
              id: event.id % 2147483647,
              title,
              body,
              schedule: { at: new Date(Date.now() + 100) },
              extra: { eventId: event.id },
            },
          ],
        });
        return true;
      }
    } catch {
      return false;
    }
  }

  if (typeof Notification !== "undefined" && Notification.permission === "granted") {
    new Notification(title, { body });
    return true;
  }
  return false;
}
