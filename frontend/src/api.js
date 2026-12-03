const TOKEN_KEY = "aura_token";

// "Remember me" keeps the session in localStorage; otherwise sessionStorage (ends when the browser closes).
export const auth = {
  get token() {
    try { return localStorage.getItem(TOKEN_KEY) || sessionStorage.getItem(TOKEN_KEY); } catch { return null; }
  },
  set(t, remember) {
    try {
      if (!t) { localStorage.removeItem(TOKEN_KEY); sessionStorage.removeItem(TOKEN_KEY); return; }
      const keep = remember ?? !!localStorage.getItem(TOKEN_KEY);
      (keep ? localStorage : sessionStorage).setItem(TOKEN_KEY, t);
      (keep ? sessionStorage : localStorage).removeItem(TOKEN_KEY);
    } catch { /* storage unavailable */ }
  },
};

// Server clock offset (ms) learned from response Date headers - countdowns use server time, so a wrong
// phone clock cannot make a check-in look further away than it is.
let _skew = 0;
export const serverNow = () => Date.now() + _skew;
function learnSkew(res) {
  const d = res.headers.get("date");
  if (!d) return;
  const t = Date.parse(d);
  if (!Number.isNaN(t)) {
    const s = t + 500 - Date.now();                    // Date header has 1 s resolution
    if (Math.abs(s - _skew) > 1500) _skew = s;
  }
}

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

export async function api(path, { method = "GET", body, params, signal } = {}) {
  let url = `/api${path}`;
  if (params) {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ""));
    if ([...q].length) url += `?${q}`;
  }
  const headers = { "Content-Type": "application/json" };
  if (auth.token) headers.Authorization = `Bearer ${auth.token}`;
  let res;
  try {
    res = await fetch(url, { method, headers, body: body ? JSON.stringify(body) : undefined, signal });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new ApiError("Cannot reach the AURA-SHIELD server. Check your connection.", 0);
  }
  learnSkew(res);
  if (res.status === 204) return null;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    if (res.status === 401 && auth.token && !path.startsWith("/auth")) {
      auth.set(null);
      if (!location.pathname.startsWith("/login")) window.location.href = "/login?expired=1";
    }
    let msg = data?.detail || res.statusText;
    if (Array.isArray(msg)) msg = msg.map((d) => `${d.loc?.slice(-1)[0]}: ${d.msg}`).join("; ");
    else if (msg && typeof msg === "object") msg = msg.message || JSON.stringify(msg);
    throw new ApiError(msg, res.status);
  }
  return data;
}

export const LEVELS = ["Low", "Moderate", "High", "Critical"];
export const LEVEL_COLORS = { Low: "#34d399", Moderate: "#fbbf24", High: "#fb7185", Critical: "#be123c" };
export const LEVEL_BG = { Low: "bg-emerald-50 text-emerald-700", Moderate: "bg-amber-50 text-amber-700", High: "bg-blush-100 text-blush-700", Critical: "bg-rose-100 text-rose-800" };
export const BUCKETS = [["morning", "Morning", "06–12"], ["afternoon", "Afternoon", "12–18"], ["evening", "Evening", "18–22"], ["night", "Night", "22–06"]];
export const COVERAGE = { lat: [12.83, 13.14], lon: [77.45, 77.78] };
export const inCoverage = (lat, lon) => lat > COVERAGE.lat[0] && lat < COVERAGE.lat[1] && lon > COVERAGE.lon[0] && lon < COVERAGE.lon[1];
export const CITY_CENTER = [12.9716, 77.5946];

export function currentBucket(d = new Date()) {
  const h = d.getHours();
  if (h >= 6 && h < 12) return "morning";
  if (h >= 12 && h < 18) return "afternoon";
  if (h >= 18 && h < 22) return "evening";
  return "night";
}
export function currentDayType(d = new Date()) {
  let wd = d.getDay();               // 0 = Sunday
  if (d.getHours() < 6) wd = (wd + 6) % 7;
  return wd === 0 || wd === 6 ? "weekend" : "weekday";
}

/** Map configuration from the server (tile provider, geocoder, routing) - fetched once and cached. */
let _mapCfg = null;
export function getMapConfig() {
  if (!_mapCfg) {
    _mapCfg = fetch("/api/config/map").then((r) => {
      if (!r.ok) throw new Error(`Map configuration unavailable (HTTP ${r.status})`);
      return r.json();
    }).catch((e) => { _mapCfg = null; throw e; });
  }
  return _mapCfg;
}

/** Place autocomplete - MapTiler Geocoding when configured, otherwise a Photon-compatible geocoder. */
const INDIA_BBOX = "68.1,6.5,97.5,35.7";          // w,s,e,n – place search is limited to India

function distKm(a, b) {
  const R = 6371, r = Math.PI / 180;
  const x = Math.sin(((b.lat - a.lat) * r) / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(((b.lon - a.lon) * r) / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(x));
}

/**
 * Place / area / landmark search, limited to India and ranked around `near` (your GPS position):
 * MapTiler Geocoding when configured, else Photon. Each result carries its distance from you.
 */
export async function searchPlaces(q, near, signal) {
  const cfg = await getMapConfig().catch(() => ({}));
  const country = (cfg.geocoder_country || "in").toLowerCase();
  let url;
  if (cfg.geocoder === "maptiler") {
    const p = new URLSearchParams({ autocomplete: "true", fuzzyMatch: "true", limit: "8", language: "en", country });
    if (near) p.set("proximity", `${near.lon.toFixed(5)},${near.lat.toFixed(5)}`);
    url = cfg.geocoder_url.replace("{q}", encodeURIComponent(q)) + "&" + p;
  } else {
    const p = new URLSearchParams({ q, limit: "8", lang: "en", bbox: INDIA_BBOX });
    if (near) { p.set("lat", near.lat); p.set("lon", near.lon); p.set("location_bias_scale", "0.6"); }
    url = `${cfg.geocoder_url || "https://photon.komoot.io/api/"}?${p}`;
  }
  let r;
  try { r = await fetch(url, { signal }); }
  catch (e) { if (e.name === "AbortError") throw e; throw new Error(navigator.onLine ? "Place search service is unreachable" : "You are offline – place search unavailable"); }
  if (r.status === 401 || r.status === 403) throw new Error(`Place search refused the request (HTTP ${r.status}) – check the map API key`);
  if (r.status === 429) throw new Error("Place search is rate-limited – try again shortly");
  if (!r.ok) throw new Error(`Place search failed (HTTP ${r.status})`);
  const j = await r.json();
  const out = (j.features || []).map((f) => {
    if (cfg.geocoder === "maptiler") {
      const [lon, lat] = f.center || f.geometry.coordinates;
      const name = f.text || f.place_name;
      const sub = (f.place_name || "").replace(name, "").replace(/^,\s*/, "");
      return { name, sub, lat, lon };
    }
    const pr = f.properties;
    if (pr.countrycode && pr.countrycode.toLowerCase() !== country) return null;
    const name = pr.name || pr.street || "Unnamed place";
    const sub = [pr.street && pr.name ? pr.street : null, pr.district || pr.locality, pr.city, pr.state].filter(Boolean).join(", ");
    return { name, sub, lat: f.geometry.coordinates[1], lon: f.geometry.coordinates[0] };
  }).filter(Boolean);
  if (near) {
    out.forEach((x) => { x.distance_km = distKm(near, x); });
    // the provider ranks by text match; among equally good matches prefer what's near you
    out.sort((a, b) => (a.distance_km > 150) - (b.distance_km > 150));
  }
  return out;
}

const _areaCache = new Map();
/** Area name for a point ("Kukatpally, Hyderabad") via the backend (cached there and here). */
export async function areaName(lat, lon) {
  const k = `${lat.toFixed(4)},${lon.toFixed(4)}`;
  if (_areaCache.has(k)) return _areaCache.get(k);
  const r = await api("/geo/reverse", { params: { lat: lat.toFixed(6), lon: lon.toFixed(6) } });
  if (r.status === "ok") _areaCache.set(k, r);
  return r;
}

export function fmtDuration(s) {
  if (s == null) return "–";
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}
export function fmtDist(m) {
  if (m == null) return "–";
  return m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toFixed(1)} km`;
}
export function fmtTime(iso) {
  if (!iso) return "–";
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
export function fmtDateTime(iso) {
  if (!iso) return "–";
  return new Date(iso).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
export function timeAgo(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}
export const DELIVERY_LABEL = {
  accepted: "Accepted by provider – delivery not yet confirmed", sent: "Sent – delivery not confirmed",
  delivered: "Delivered (confirmed)", undelivered: "Undelivered", failed: "Failed",
  no_provider: "Not delivered – no SMS/e-mail provider configured", no_channel: "No phone/e-mail",
};
export const USER_TZ = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone; } catch { return undefined; } })();
