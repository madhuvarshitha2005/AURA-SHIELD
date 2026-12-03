// Device-side safety tools: loud siren, fake-call ringtone, offline SMS fallback, pending-SOS queue,
// shake detection and battery monitoring. Everything here works without the server.

/* ------------------------------------------------------------------ audio */
let ctx = null;
function audio() {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return null;
  if (!ctx) ctx = new AC();
  if (ctx.state === "suspended") ctx.resume().catch(() => {});
  return ctx;
}

/** Loud two-tone siren (square wave sweep). Returns a stop() function. Must start from a user gesture. */
export function startSiren() {
  const a = audio();
  if (!a) return () => {};
  const osc = a.createOscillator(), gain = a.createGain(), lfo = a.createOscillator(), lfoGain = a.createGain();
  osc.type = "square"; osc.frequency.value = 1000;
  lfo.type = "triangle"; lfo.frequency.value = 1.6;            // ~1.6 sweeps per second
  lfoGain.gain.value = 450;                                     // 550 Hz … 1450 Hz
  lfo.connect(lfoGain); lfoGain.connect(osc.frequency);
  gain.gain.value = 0.9;
  osc.connect(gain); gain.connect(a.destination);
  osc.start(); lfo.start();
  const vib = navigator.vibrate ? setInterval(() => navigator.vibrate([400, 150, 400]), 1000) : null;
  return () => {
    try { osc.stop(); lfo.stop(); osc.disconnect(); gain.disconnect(); } catch { /* already stopped */ }
    if (vib) { clearInterval(vib); navigator.vibrate?.(0); }
  };
}

/** Classic phone ring (two 440/480 Hz tones, 2 s on / 4 s off). Returns stop(). */
export function startRingtone() {
  const a = audio();
  let stopped = false, timer = null, nodes = [];
  const ring = () => {
    if (stopped || !a) return;
    const g = a.createGain(); g.gain.value = 0.25; g.connect(a.destination);
    nodes = [440, 480].map((f) => { const o = a.createOscillator(); o.frequency.value = f; o.connect(g); o.start(); o.stop(a.currentTime + 2); return o; });
    navigator.vibrate?.([800, 400, 800]);
    timer = setTimeout(ring, 6000);
  };
  ring();
  return () => { stopped = true; clearTimeout(timer); nodes.forEach((o) => { try { o.stop(); } catch { /* done */ } }); navigator.vibrate?.(0); };
}

/* ------------------------------------------------------------------ offline SOS */
const CONTACTS_KEY = "aura_sos_contacts";
const PENDING_KEY = "aura_pending_sos";

/** Cache the phone numbers of SOS contacts on this device so an SMS can be composed with no internet. */
export function cacheSosContacts(list) {
  try {
    const keep = (list || []).filter((c) => c.notify_on_sos && c.phone).map((c) => ({ name: c.name, phone: c.phone }));
    localStorage.setItem(CONTACTS_KEY, JSON.stringify(keep));
  } catch { /* storage unavailable */ }
}
export function cachedSosContacts() {
  try { return JSON.parse(localStorage.getItem(CONTACTS_KEY)) || []; } catch { return []; }
}
export function clearDeviceSafetyData() {
  try { [CONTACTS_KEY, PENDING_KEY, "aura_user_cache"].forEach((k) => localStorage.removeItem(k)); } catch { /* ignore */ }
}

export function sosText(name, loc) {
  const where = loc
    ? ` My location (${loc.source === "gps" ? "GPS" : "chosen manually"}, ${new Date(loc.at || Date.now()).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}): https://www.openstreetmap.org/?mlat=${loc.lat.toFixed(5)}&mlon=${loc.lon.toFixed(5)}#map=17/${loc.lat.toFixed(5)}/${loc.lon.toFixed(5)}`
    : " My location is not available.";
  return `EMERGENCY: ${name || "I"} need${name ? "s" : ""} help.${where} Please call me or 112.`;
}

/** sms: link for one or more numbers. Android accepts comma-separated numbers; iOS uses "&body=". */
export function smsLink(numbers, body) {
  const ios = /iPad|iPhone|iPod/.test(navigator.userAgent);
  const to = numbers.map((n) => n.replace(/[^\d+]/g, "")).join(",");          // per-contact buttons are offered too
  return `sms:${to}${ios ? "&" : "?"}body=${encodeURIComponent(body)}`;
}

/** Remember an SOS that couldn't reach the server; it is sent automatically when the connection returns. */
export function queueSos(body) {
  try { localStorage.setItem(PENDING_KEY, JSON.stringify({ body, pressed_at: new Date().toISOString() })); } catch { /* ignore */ }
}
export function pendingSos() {
  try {
    const p = JSON.parse(localStorage.getItem(PENDING_KEY));
    if (!p) return null;
    if (Date.now() - Date.parse(p.pressed_at) > 60 * 60000) { localStorage.removeItem(PENDING_KEY); return null; } // > 1 h: too old to auto-send
    return p;
  } catch { return null; }
}
export function clearPendingSos() { try { localStorage.removeItem(PENDING_KEY); } catch { /* ignore */ } }

/* ------------------------------------------------------------------ shake detection */
/**
 * Detects a deliberate shake: `count` strong jolts (acceleration change > threshold m/s²) within `windowMs`.
 * Pure function over a list of samples so it can be unit-tested; the hook below feeds it DeviceMotion data.
 */
export function makeShakeDetector({ threshold = 25, count = 4, windowMs = 1800, cooldownMs = 4000 } = {}) {
  let last = null, peaks = [], lastFire = -Infinity;
  return (x, y, z, t) => {
    if (last) {
      const d = Math.abs(x - last.x) + Math.abs(y - last.y) + Math.abs(z - last.z);
      if (d > threshold && (!peaks.length || t - peaks[peaks.length - 1] > 120)) peaks.push(t);   // one peak per jolt
    }
    last = { x, y, z };
    peaks = peaks.filter((p) => t - p <= windowMs);
    if (peaks.length >= count && t - lastFire > cooldownMs) { lastFire = t; peaks = []; return true; }
    return false;
  };
}

export const SHAKE_KEY = "aura_shake_sos";
export const shakeSupported = () => typeof window !== "undefined" && "DeviceMotionEvent" in window;
/** iOS 13+ needs an explicit permission request from a user gesture. */
export async function requestMotionPermission() {
  const D = window.DeviceMotionEvent;
  if (D && typeof D.requestPermission === "function") {
    try { return (await D.requestPermission()) === "granted"; } catch { return false; }
  }
  return shakeSupported();
}
