import { AnimatePresence, motion } from "framer-motion";
import { CircleCheck, Info, Siren, TriangleAlert } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { clearDeviceSafetyData } from "./safetytools.js";
import { api, areaName, auth } from "./api";
import Shell from "./components/Shell.jsx";
import { Loading } from "./components/ui.jsx";
import Login from "./pages/Login.jsx";
import { ForgotPassword, ResetPassword } from "./pages/PasswordReset.jsx";
import Onboarding from "./pages/Onboarding.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import RiskIntel from "./pages/RiskIntel.jsx";
import Journey from "./pages/Journey.jsx";
import Checkin from "./pages/Checkin.jsx";
import Assistant from "./pages/Assistant.jsx";
import Emergency from "./pages/Emergency.jsx";
import Contacts from "./pages/Contacts.jsx";
import Activity from "./pages/Activity.jsx";
import ModelReport from "./pages/ModelReport.jsx";
import Settings from "./pages/Settings.jsx";
import Share from "./pages/Share.jsx";

const Ctx = createContext(null);
export const useApp = () => useContext(Ctx);

/* ------------------------------------------------------------------ geolocation with explicit permission */
const MANUAL_KEY = "aura_manual_loc";
// a real device fix: coordinates, accuracy and the device's own timestamp
const fix = (p) => ({ lat: p.coords.latitude, lon: p.coords.longitude, accuracy: p.coords.accuracy,
  speed: p.coords.speed, heading: p.coords.heading, at: p.timestamp || Date.now() });

function useGeolocation(user) {
  const [perm, setPerm] = useState("unknown");      // unknown | prompt | granted | denied | unsupported
  const [gps, setGps] = useState(null);             // {lat, lon, accuracy, at}
  const [error, setError] = useState(null);
  const [errorCode, setErrorCode] = useState(null);   // 1 denied · 2 unavailable · 3 timeout
  const [manual, setManualState] = useState(() => {
    try { return JSON.parse(sessionStorage.getItem(MANUAL_KEY)) || null; } catch { return null; }
  });
  const watchId = useRef(null);

  useEffect(() => {
    if (!navigator.geolocation) { setPerm("unsupported"); return; }
    navigator.permissions?.query({ name: "geolocation" }).then((p) => {
      setPerm(p.state);
      p.onchange = () => setPerm(p.state);
    }).catch(() => setPerm("prompt"));
  }, []);

  const start = useCallback(() => {
    if (!navigator.geolocation || watchId.current != null) return;
    watchId.current = navigator.geolocation.watchPosition(
      (p) => { setGps(fix(p)); setError(null); setErrorCode(null); setPerm("granted"); },
      (e) => {
        setError(e.message); setErrorCode(e.code);
        if (e.code === 1) { setPerm("denied"); navigator.geolocation.clearWatch(watchId.current); watchId.current = null; }
        // codes 2/3 (unavailable / timeout): the watch keeps running and retries by itself
      },
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 }
    );
  }, []);
  const stop = useCallback(() => {
    if (watchId.current != null) navigator.geolocation.clearWatch(watchId.current);
    watchId.current = null; setGps(null);
  }, []);

  // One-shot fresh fix (used by the watchdog and the journey heartbeat).
  const refresh = useCallback(() => {
    if (!navigator.geolocation) return;
    navigator.geolocation.getCurrentPosition((p) => { setGps(fix(p)); setError(null); setErrorCode(null); },
      (e) => { setErrorCode(e.code); if (e.code === 1) setPerm("denied"); },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 10000 });
  }, []);

  // Watchdog: mobile browsers silently suspend watchPosition when the screen locks or the tab is
  // backgrounded, and some never resume it. Restart the watch when we come back to the foreground or
  // when no fix has arrived for 45 s while tracking should be running.
  const lastFixAt = useRef(0);
  useEffect(() => { if (gps) lastFixAt.current = gps.at; }, [gps]);
  useEffect(() => {
    if (!user?.location_consent || perm !== "granted") return;
    const restart = () => {
      if (watchId.current != null) navigator.geolocation.clearWatch(watchId.current);
      watchId.current = null; start(); refresh();
    };
    const onVis = () => { if (document.visibilityState === "visible" && Date.now() - lastFixAt.current > 30000) restart(); };
    const t = setInterval(() => { if (document.visibilityState === "visible" && Date.now() - lastFixAt.current > 45000) restart(); }, 15000);
    document.addEventListener("visibilitychange", onVis);
    window.addEventListener("online", onVis);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", onVis); window.removeEventListener("online", onVis); };
  }, [user?.location_consent, perm, start, refresh]);

  // Track only when the user consented in AURA-SHIELD *and* the browser allows it.
  useEffect(() => {
    if (user?.location_consent && perm === "granted") start();
    if (!user?.location_consent) stop();
  }, [user?.location_consent, perm, start, stop]);
  useEffect(() => () => stop(), [stop]);

  const request = useCallback(() => new Promise((resolve) => {
    if (!navigator.geolocation) return resolve(false);
    navigator.geolocation.getCurrentPosition(
      (p) => { setGps(fix(p)); setErrorCode(null); setPerm("granted"); start(); resolve(true); },
      (e) => { setError(e.message); setErrorCode(e.code); if (e.code === 1) setPerm("denied"); resolve(false); },
      { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 }
    );
  }), [start]);

  const setManual = useCallback((p) => {
    setManualState(p);
    try { p ? sessionStorage.setItem(MANUAL_KEY, JSON.stringify(p)) : sessionStorage.removeItem(MANUAL_KEY); } catch { /* ignore */ }
  }, []);

  // GPS (when consented) wins; a manually chosen location is clearly labelled as manual.
  const loc = gps && user?.location_consent ? { ...gps, source: "gps" } : manual ? { ...manual, source: "manual" } : null;

  // Area name of the current position ("Kukatpally, Hyderabad"), refreshed after ~60 m of movement or 3 min.
  const [area, setArea] = useState(null);
  const lastArea = useRef({ lat: null, lon: null, t: 0 });
  useEffect(() => {
    if (!loc || !user) return;
    const L = lastArea.current;
    const moved = L.lat == null ? Infinity : Math.hypot((loc.lat - L.lat) * 111000, (loc.lon - L.lon) * 108000);
    if (moved < 60 && Date.now() - L.t < 180000) return;
    lastArea.current = { lat: loc.lat, lon: loc.lon, t: Date.now() };
    areaName(loc.lat, loc.lon).then(setArea).catch(() => setArea((a) => a));   // keep the last known name on errors
  }, [loc?.lat, loc?.lon, user?.id]); // eslint-disable-line

  return { loc, gps, perm, error, errorCode, request, refresh, setManual, manual, area: area?.status === "ok" ? area : null };
}

/* ------------------------------------------------------------------ toasts */
const TOAST_ICON = { info: Info, ok: CircleCheck, warn: TriangleAlert, danger: Siren };
function Toasts({ toasts, dismiss }) {
  const tone = { info: "border-lavender-200 bg-white/95 [--accent:#9f7aea]", ok: "border-emerald-200 bg-white/95 [--accent:#34d399]", warn: "border-amber-200 bg-white/95 [--accent:#f59e0b]", danger: "border-blush-300 bg-blush-50/95 [--accent:#d93f6a]" };
  return (
    <div className="pointer-events-none fixed inset-x-3 top-3 z-[1500] flex flex-col items-center gap-2 sm:left-auto sm:right-4 sm:items-end" aria-live="polite">
      <AnimatePresence>
        {toasts.map((t) => (
          <motion.div key={t.id} layout initial={{ opacity: 0, y: -12, scale: .97 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, x: 40 }}
            className={`pointer-events-auto relative flex w-full max-w-sm cursor-pointer items-start gap-3 overflow-hidden rounded-2xl border py-3 pl-4 pr-4 text-sm text-plum-700 shadow-soft backdrop-blur ${tone[t.kind]}`}
            onClick={() => dismiss(t.id)} role="status">
            <span className="absolute inset-y-0 left-0 w-1.5" style={{ background: "var(--accent)" }} />
            {(() => { const I = TOAST_ICON[t.kind] || Info; return <I size={17} className="mt-0.5 shrink-0" style={{ color: "var(--accent)" }} />; })()}
            <span className="min-w-0">{t.title && <span className="block font-semibold text-plum-800">{t.title}</span>}{t.text}</span>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}

function Protected({ user, children }) {
  const loc = useLocation();
  if (!user) return <Navigate to="/login" state={{ from: loc.pathname }} replace />;
  if (!user.onboarding_done && loc.pathname !== "/onboarding") return <Navigate to="/onboarding" replace />;
  return children;
}

export default function App() {
  const [user, setUser] = useState(null);
  const [ready, setReady] = useState(false);
  const [toasts, setToasts] = useState([]);
  const navigate = useNavigate();
  const geo = useGeolocation(user);

  const toast = useCallback((text, kind = "info", ms = 6000, title) => {
    const id = Math.random().toString(36).slice(2);
    setToasts((t) => [...t.slice(-4), { id, text, kind, title }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), ms);
  }, []);

  const refreshUser = useCallback(async () => {
    if (!auth.token) { setUser(null); setReady(true); return null; }
    try {
      const u = await api("/me"); setUser(u); setReady(true);
      try { localStorage.setItem("aura_user_cache", JSON.stringify(u)); } catch { /* ignore */ }
      return u;
    } catch (e) {
      // No connection (status 0): keep the signed-in session from this device so SOS, siren, fake call and the
      // offline SMS fallback stay usable. A real auth failure (401) still signs out.
      if (!e.status) {
        try { const c = JSON.parse(localStorage.getItem("aura_user_cache")); if (c) { setUser(c); setReady(true); return c; } } catch { /* ignore */ }
      }
      setUser(null); setReady(true); return null;
    }
  }, []);
  useEffect(() => { refreshUser(); }, [refreshUser]);

  const logout = useCallback(async (allDevices = false) => {
    try { await api("/auth/logout", { method: "POST", params: { all_devices: allDevices } }); } catch { /* token may be gone */ }
    auth.set(null); setUser(null); geo.setManual(null); clearDeviceSafetyData(); navigate("/login");
  }, [navigate, geo]);

  const notifyBrowser = useCallback((title, body) => {
    try {
      if (user?.notifications_consent && "Notification" in window && Notification.permission === "granted" && document.visibilityState !== "visible")
        new Notification(title, { body, icon: "/favicon.svg", tag: title });
    } catch { /* not supported */ }
  }, [user?.notifications_consent]);

  const value = useMemo(() => ({ user, setUser, refreshUser, logout, toast, geo, notifyBrowser }),
    [user, refreshUser, logout, toast, geo, notifyBrowser]);

  if (!ready) return <div className="floral-bg grid min-h-screen place-items-center"><Loading text="Starting AURA-SHIELD…" /></div>;
  return (
    <Ctx.Provider value={value}>
      <Toasts toasts={toasts} dismiss={(id) => setToasts((t) => t.filter((x) => x.id !== id))} />
      <Routes>
        <Route path="/share/:token" element={<Share />} />
        <Route path="/login" element={user ? <Navigate to="/" replace /> : <Login />} />
        <Route path="/register" element={user ? <Navigate to="/" replace /> : <Login initialMode="register" />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/reset-password" element={<ResetPassword />} />
        <Route path="/onboarding" element={<Protected user={user}><Onboarding /></Protected>} />
        <Route path="/*" element={
          <Protected user={user}>
            <Shell>
              <Routes>
                <Route path="/" element={<Dashboard />} />
                <Route path="/risk" element={<RiskIntel />} />
                <Route path="/journey" element={<Journey />} />
                <Route path="/checkin" element={<Checkin />} />
                <Route path="/assistant" element={<Assistant />} />
                <Route path="/sos" element={<Emergency />} />
                <Route path="/contacts" element={<Contacts />} />
                <Route path="/activity" element={<Activity />} />
                <Route path="/model" element={<ModelReport />} />
                <Route path="/settings" element={<Settings />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Shell>
          </Protected>
        } />
      </Routes>
    </Ctx.Provider>
  );
}
