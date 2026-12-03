// Web Push subscription helper. Alerts reach the device through the browser's push service,
// so check-in reminders / overdue / risk alerts appear even when AURA-SHIELD is closed
// (where the browser supports it – iOS needs the app added to the Home Screen).
import { api } from "./api";

export const pushSupported = () =>
  typeof window !== "undefined" && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

function b64ToBytes(b64) {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

export async function registerSW() {
  if (!pushSupported()) return null;
  try { return await navigator.serviceWorker.register("/sw.js"); } catch { return null; }
}

/** Subscribe this browser. Returns {ok, reason}. Never claims success unless the server stored it. */
export async function enablePush() {
  if (!pushSupported()) return { ok: false, reason: "This browser does not support Web Push." };
  if (Notification.permission !== "granted") {
    const p = await Notification.requestPermission();
    if (p !== "granted") return { ok: false, reason: "Notification permission was not granted." };
  }
  const reg = (await registerSW()) || (await navigator.serviceWorker.ready);
  const { public_key, enabled } = await api("/push/public-key");
  if (!enabled || !public_key) return { ok: false, reason: "Web Push is not configured on the server." };
  let sub = await reg.pushManager.getSubscription();
  if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(public_key) });
  const j = sub.toJSON();
  await api("/push/subscribe", { method: "POST", body: { endpoint: j.endpoint, keys: j.keys } });
  return { ok: true };
}

export async function disablePush() {
  if (!pushSupported()) return;
  const reg = await navigator.serviceWorker.getRegistration();
  const sub = reg && (await reg.pushManager.getSubscription());
  if (sub) { await api("/push/unsubscribe", { method: "POST", body: { endpoint: sub.endpoint } }).catch(() => {}); await sub.unsubscribe().catch(() => {}); }
}
