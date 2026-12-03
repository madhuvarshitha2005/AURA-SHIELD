import { AnimatePresence, motion } from "framer-motion";
import {
  WifiOff,
  Bell, BrainCircuit, CircleCheck, Ellipsis, History, LayoutDashboard, LocateFixed, LogOut, Map as MapIcon,
  MapPin, MessageCircleHeart, Phone, Route, Settings, ShieldAlert, Siren, TimerReset, Users, X,
} from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { api, timeAgo } from "../api";
import { useApp } from "../App.jsx";
import { enablePush, pushSupported } from "../push.js";
import { cacheSosContacts, clearPendingSos, makeShakeDetector, pendingSos, queueSos, SHAKE_KEY } from "../safetytools.js";
import { FakeCallOverlay, OfflineSmsPanel, SirenButton } from "./SafetyTools.jsx";
import { Brand, DeliveryList, Modal, RiskBadge, Spinner } from "./ui.jsx";
import { Butterfly, Sprig } from "./Illustrations.jsx";

const SafetyCtx = createContext(null);
export const useSafety = () => useContext(SafetyCtx);

export const NAV = [
  ["/", LayoutDashboard, "Dashboard"],
  ["/risk", MapIcon, "Risk Intelligence"],
  ["/journey", Route, "Safe Journey"],
  ["/checkin", TimerReset, "Check-in Timer"],
  ["/assistant", MessageCircleHeart, "Aura Assistant"],
  ["/sos", Siren, "Emergency SOS"],
  ["/contacts", Users, "Trusted Contacts"],
  ["/activity", History, "Activity & History"],
  ["/model", BrainCircuit, "ML Model Report"],
  ["/settings", Settings, "Profile & Settings"],
];
const MOBILE = [["/", LayoutDashboard, "Home"], ["/journey", Route, "Journey"], null, ["/assistant", MessageCircleHeart, "Aura"]];

/* ================================================================== SOS dialog (hold to send) */
export function SOSDialog({ open, onClose, auto = false }) {
  const { geo, toast } = useApp();
  const { refreshStatus } = useSafety();
  const nav = useNavigate();
  const [phase, setPhase] = useState("idle");     // idle | holding | sending | done | error
  const [res, setRes] = useState(null);
  const [err, setErr] = useState(null);
  const [offline, setOffline] = useState(false);
  const [count, setCount] = useState(5);
  const timer = useRef(null);
  const HOLD_MS = 1500;

  useEffect(() => { if (!open) { setPhase("idle"); setRes(null); setErr(null); setOffline(false); clearTimeout(timer.current); } }, [open]);

  const send = async (trigger = "button") => {
    setPhase("sending");
    const l = geo.loc;
    const fresh = l && (l.source !== "gps" || Date.now() - l.at < 10 * 60000);     // never send a stale GPS fix as "current"
    const body = { ...(fresh ? { lat: l.lat, lon: l.lon, accuracy_m: l.accuracy ?? null,
      location_source: l.source === "gps" ? "gps" : "manual", recorded_at: l.at ? new Date(l.at).toISOString() : null } : {}), trigger };
    try {
      const r = await api("/emergency/sos", { method: "POST", body });
      setRes(r); setPhase("done");
      if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
      refreshStatus();
    } catch (e) {
      // no connection: keep the SOS and send it automatically when the network returns
      if (!e.status) { queueSos(body); setOffline(true); }
      setErr(e.message); setPhase("error");
    }
  };
  // shake-triggered: 5-second countdown that can be cancelled, then sends automatically
  useEffect(() => {
    if (!open || !auto || phase !== "idle") return;
    setCount(5);
    navigator.vibrate?.([300, 100, 300]);
    const t = setInterval(() => setCount((c) => {
      if (c <= 1) { clearInterval(t); send("shake"); return 0; }
      return c - 1;
    }), 1000);
    return () => clearInterval(t);
  }, [open, auto]); // eslint-disable-line
  const down = () => { if (phase !== "idle") return; setPhase("holding"); timer.current = setTimeout(() => send("button"), HOLD_MS); };
  const up = () => { if (phase === "holding") { clearTimeout(timer.current); setPhase("idle"); } };
  const resolve = async () => {
    try {
      const r = await api(`/emergency/${res.event_id}/resolve`, { method: "POST" });
      toast(`Emergency closed. Contacts: ${r.delivery_text || "none notified"}.`, "ok");
      refreshStatus(); onClose();
    } catch (e) { toast(e.message, "danger"); }
  };

  return (
    <Modal open={open} onClose={phase === "sending" ? null : onClose} title={phase === "done" ? "Emergency alert created" : "Emergency SOS"} tone="danger">
      {auto && phase === "idle" && (
        <div className="space-y-4 text-center">
          <p className="text-sm text-plum-600">Shake detected. Sending an SOS to your trusted contacts in</p>
          <div className="text-6xl font-black text-blush-600 tabular-nums" aria-live="assertive">{count}</div>
          <div className="flex gap-2">
            <button className="btn-danger grow" onClick={() => send("shake")}><Siren size={16} />Send now</button>
            <button className="btn-outline grow" onClick={onClose}>Cancel</button>
          </div>
        </div>
      )}
      {!auto && (phase === "idle" || phase === "holding") && (
        <div className="text-center">
          <ol className="mx-auto mb-2 flex max-w-xs justify-center gap-3 text-[11px] font-semibold text-plum-500">
            <li className="flex items-center gap-1"><span className="grid h-5 w-5 place-items-center rounded-full bg-blush-600 text-white">1</span>Hold SOS</li>
            <li className="flex items-center gap-1"><span className="grid h-5 w-5 place-items-center rounded-full bg-blush-400 text-white">2</span>Call 112</li>
            <li className="flex items-center gap-1"><span className="grid h-5 w-5 place-items-center rounded-full bg-lavender-400 text-white">3</span>Get to people</li>
          </ol>
          <p className="text-sm text-plum-500">Press and <b>hold for 1.5 seconds</b> to alert your trusted contacts with your location.</p>
          <div className="my-6 grid place-items-center">
            <button onPointerDown={down} onPointerUp={up} onPointerLeave={up} onContextMenu={(e) => e.preventDefault()}
              aria-label="Hold to send SOS"
              className="relative grid h-40 w-40 select-none place-items-center rounded-full bg-gradient-to-br from-blush-500 to-blush-700 text-white shadow-sos touch-none">
              <span className="absolute inset-0 animate-pulsering rounded-full bg-blush-400/50" />
              <svg className="absolute inset-0 -rotate-90" viewBox="0 0 100 100">
                <circle cx="50" cy="50" r="47" fill="none" stroke="rgba(255,255,255,.25)" strokeWidth="4" />
                <motion.circle cx="50" cy="50" r="47" fill="none" stroke="#fff" strokeWidth="4" strokeLinecap="round" strokeDasharray={295}
                  initial={false} animate={{ strokeDashoffset: phase === "holding" ? 0 : 295 }} transition={{ duration: phase === "holding" ? HOLD_MS / 1000 : 0.2, ease: "linear" }} />
              </svg>
              <span className="relative text-3xl font-black tracking-wider">SOS</span>
              <span className="absolute bottom-8 text-[11px] font-semibold uppercase tracking-widest text-white/80">{phase === "holding" ? "keep holding" : "hold"}</span>
            </button>
          </div>
          <div className="mb-4 flex items-center justify-center gap-2 text-xs text-plum-400">
            <MapPin size={14} />{geo.loc ? `${geo.area?.label ? `${geo.area.label} · ` : ""}${geo.loc.source === "gps" ? "Live GPS" : "Manual location"}${geo.loc.accuracy ? ` · ±${Math.round(geo.loc.accuracy)} m` : ""}` : "Location unavailable – your last known location will be used if recent"}
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            <a href="tel:112" className="btn-outline w-full"><Phone size={16} />Call 112 directly</a>
            <SirenButton className="w-full" />
          </div>
        </div>
      )}
      {phase === "sending" && <div className="flex flex-col items-center gap-3 py-10 text-plum-500"><Spinner size={32} />Creating emergency event and notifying contacts…</div>}
      {phase === "error" && (
        <div className="space-y-4">
          <div className="rounded-2xl bg-blush-50 p-4 text-sm text-blush-700"><b>The SOS could not reach AURA-SHIELD.</b><br />{err}
            {offline && <div className="mt-1">It is saved on this phone and will be sent automatically as soon as you're back online.</div>}</div>
          <a href="tel:112" className="btn-danger btn-lg w-full"><Phone size={18} />Call 112 now</a>
          {offline && <OfflineSmsPanel />}
          <SirenButton className="w-full" />
          <button className="btn-outline w-full" onClick={() => setPhase("idle")}>Try again</button>
        </div>
      )}
      {phase === "done" && res && (
        <div className="space-y-4">
          <div className={`rounded-2xl p-4 text-sm ${res.delivery.reached ? "bg-emerald-50 text-emerald-800" : "bg-amber-50 text-amber-800"}`}>
            {res.delivery.reached ? <CircleCheck className="mb-1" size={18} /> : <ShieldAlert className="mb-1" size={18} />}
            Event #{res.event_id} recorded at {new Date(res.created_at).toLocaleTimeString()}{res.duplicate ? " (already active – not sent twice)" : ""}.<br />
            <b>Contacts: {res.delivery_text}.</b>
            {!res.delivery.reached && <div className="mt-1">Nobody has been reached automatically – please call 112 or a trusted person now.</div>}
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            <a href="tel:112" className="btn-danger btn-lg w-full"><Phone size={18} />Call 112 now</a>
            <SirenButton className="btn-lg w-full" />
          </div>
          <DeliveryList items={res.notifications} empty="You have no trusted contacts who receive SOS alerts." />
          {!res.location && <p className="text-xs text-blush-600">Your location was unavailable, so it was not shared.</p>}
          {res.nearest_police?.[0] && <p className="text-sm text-plum-500">Nearest police: <b>{res.nearest_police[0].name}</b> ({res.nearest_police[0].distance_km} km)</p>}
          <div className="flex gap-2">
            <button className="btn-success grow" onClick={resolve}><CircleCheck size={16} />I'm safe – close alert</button>
            <button className="btn-outline" onClick={() => { onClose(); nav("/sos"); }}>Details</button>
          </div>
        </div>
      )}
    </Modal>
  );
}

/* ================================================================== zone / journey modals */
function RiskAlertModal({ alert, onClose, inJourney }) {
  const nav = useNavigate();
  if (!alert) return null;
  return (
    <Modal open={!!alert} onClose={onClose} title="Heads-up: higher-risk area">
      <div className="space-y-3 text-sm">
        <div className="flex items-center gap-2"><RiskBadge level={alert.level} score={alert.score} size="lg" /></div>
        <p className="text-plum-600">{alert.message}</p>
        {alert.reasons?.length > 0 && <div><div className="label">Why</div><ul className="list-disc space-y-0.5 pl-5 text-plum-600">{alert.reasons.map((r) => <li key={r}>{r}</li>)}</ul></div>}
        {(alert.nearest_police?.[0] || alert.nearest_hospital?.[0]) && (
          <div className="rounded-2xl bg-lavender-50 p-3">
            {alert.nearest_police?.[0] && <div>👮 {alert.nearest_police[0].name} · {alert.nearest_police[0].distance_km} km</div>}
            {alert.nearest_hospital?.[0] && <div>🏥 {alert.nearest_hospital[0].name} · {alert.nearest_hospital[0].distance_km} km</div>}
          </div>
        )}
        <p className="text-xs text-plum-400">{alert.disclaimer}</p>
        <div className="flex gap-2">
          {inJourney ? <p className="grow self-center text-xs text-plum-500">Your journey is being monitored and contacts can follow you.</p>
            : <button className="btn-primary grow" onClick={() => { onClose(); nav("/journey"); }}>Start a safe journey</button>}
          <button className="btn-outline" onClick={onClose}>OK</button>
        </div>
      </div>
    </Modal>
  );
}

/* ================================================================== layout */
function SideNav({ onNavigate }) {
  return (
    <nav className="flex flex-col gap-1">
      {NAV.map(([to, Icon, label]) => (
        <NavLink key={to} to={to} end={to === "/"} onClick={onNavigate}
          className={({ isActive }) => `group flex items-center gap-3 rounded-2xl px-3 py-2.5 text-sm font-medium transition ${isActive
            ? "bg-gradient-to-r from-lavender-100 to-blush-50 text-lavender-800 shadow-sm" : "text-plum-500 hover:bg-lavender-50 hover:text-plum-800"}`}>
          {({ isActive }) => (<><span className={`grid h-8 w-8 place-items-center rounded-xl transition ${isActive ? "bg-white text-lavender-600 shadow-sm" : "text-plum-400 group-hover:text-lavender-600"}`}><Icon size={17} /></span>{label}</>)}
        </NavLink>
      ))}
    </nav>
  );
}

function MobileLink({ to, Icon, label }) {
  return (
    <NavLink to={to} end={to === "/"} className={({ isActive }) => `flex flex-col items-center gap-0.5 py-1.5 text-[10px] font-semibold ${isActive ? "text-lavender-700" : "text-plum-400"}`}>
      <Icon size={21} />{label}
    </NavLink>
  );
}

function Bellmenu({ items, onOpen }) {
  const [open, setOpen] = useState(false);
  const unseen = items.filter((a) => !a.seen).length;
  return (
    <div className="relative">
      <button className="btn-ghost relative p-2.5" onClick={() => { setOpen(!open); if (!open) onOpen(); }} aria-label="Alerts">
        <Bell size={19} />{unseen > 0 && <span className="absolute right-1.5 top-1.5 grid h-4 min-w-4 place-items-center rounded-full bg-blush-500 px-1 text-[10px] font-bold text-white">{unseen}</span>}
      </button>
      <AnimatePresence>
        {open && (
          <motion.div initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }}
            className="absolute right-0 z-[900] mt-2 w-80 rounded-3xl border border-lavender-100 bg-white p-3 shadow-soft">
            <div className="mb-2 flex items-center justify-between px-1"><b className="text-sm">Recent alerts</b><button className="btn-ghost p-1" onClick={() => setOpen(false)}><X size={14} /></button></div>
            <div className="max-h-80 space-y-1 overflow-y-auto scrollbar-thin">
              {items.length === 0 && <p className="px-1 py-4 text-center text-sm text-plum-400">No alerts yet.</p>}
              {items.slice(0, 25).map((a) => (
                <div key={a.id} className={`rounded-2xl border-l-4 px-3 py-2 text-xs ${a.level >= 2 ? "border-blush-500 bg-blush-50" : a.level === 1 ? "border-amber-400 bg-amber-50/60" : "border-lavender-300 bg-lavender-50/60"}`}>
                  <div className="text-plum-700">{a.message}</div><div className="mt-0.5 text-[10px] text-plum-400">{timeAgo(a.created_at)}</div>
                </div>
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export default function Shell({ children }) {
  const { user, logout, toast, geo, notifyBrowser } = useApp();
  const loc = useLocation();
  const nav = useNavigate();
  const [more, setMore] = useState(false);
  const [sosOpen, setSosOpen] = useState(false);
  const [alerts, setAlerts] = useState([]);
  const [status, setStatus] = useState({ journey: null, checkin: null, emergency: null });
  const [riskAlert, setRiskAlert] = useState(null);
  const [devPrompt, setDevPrompt] = useState(null);
  const [arrival, setArrival] = useState(null);
  const [simulating, setSimulating] = useState(false);     // demo simulator active -> live GPS pings paused
  const [sosAuto, setSosAuto] = useState(false);
  const [fakeCall, setFakeCall] = useState(null);
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true), off = () => setOnline(false);
    window.addEventListener("online", on); window.addEventListener("offline", off);
    return () => { window.removeEventListener("online", on); window.removeEventListener("offline", off); };
  }, []);
  const lastMonitor = useRef({ t: 0, lat: 0, lon: 0 });
  const lastPing = useRef({ t: 0, lat: 0, lon: 0 });
  const lastAlertId = useRef(null);
  const pingQueue = useRef((() => { try { return JSON.parse(sessionStorage.getItem("aura_ping_queue")) || []; } catch { return []; } })());
  const [queued, setQueued] = useState(pingQueue.current.length);

  useEffect(() => { setMore(false); }, [loc.pathname]);

  /* ---- status of active safety sessions ---- */
  const refreshStatus = useCallback(async () => {
    try {
      const [journey, checkin, emergency] = await Promise.all([api("/journeys/active"), api("/checkins/active"), api("/emergency/active")]);
      setStatus({ journey, checkin, emergency });
    } catch { /* offline - keep last */ }
  }, []);
  useEffect(() => { refreshStatus(); const t = setInterval(refreshStatus, 15000); return () => clearInterval(t); }, [refreshStatus]);

  /* ---- alert inbox polling: toasts + browser notifications (reminders, overdue, escalations) ---- */
  const pollAlerts = useCallback(async () => {
    try {
      const list = await api("/alerts");
      setAlerts(list);
      const fresh = list.filter((a) => !a.seen && (lastAlertId.current == null || a.id > lastAlertId.current));
      if (lastAlertId.current != null) {
        fresh.filter((a) => a.level >= 1).reverse().forEach((a) => {
          toast(a.message, a.level >= 2 ? "danger" : "warn", 9000);
          notifyBrowser("AURA-SHIELD", a.message);
        });
        if (fresh.length) refreshStatus();
      }
      if (list.length) lastAlertId.current = Math.max(lastAlertId.current ?? 0, list[0].id);
      else if (lastAlertId.current == null) lastAlertId.current = 0;
    } catch { /* ignore */ }
  }, [toast, notifyBrowser, refreshStatus]);
  useEffect(() => { pollAlerts(); const t = setInterval(pollAlerts, 12000); return () => clearInterval(t); }, [pollAlerts]);
  // keep this browser's push subscription registered (silent – permission is only asked from Settings/Onboarding)
  useEffect(() => {
    if (user?.notifications_consent && pushSupported() && Notification.permission === "granted") enablePush().catch(() => {});
  }, [user?.id, user?.notifications_consent]);
  const markSeen = async () => { try { await api("/alerts/seen", { method: "POST" }); setAlerts((a) => a.map((x) => ({ ...x, seen: 1 }))); } catch { /* ignore */ } };

  /* ---- device safety data: cache SOS contacts' numbers for the offline SMS fallback ---- */
  useEffect(() => {
    const load = () => api("/contacts").then(cacheSosContacts).catch(() => {});
    load(); const t = setInterval(load, 5 * 60000); return () => clearInterval(t);
  }, [user?.id]);

  /* ---- an SOS pressed while offline is sent as soon as the connection returns ---- */
  useEffect(() => {
    const flush = async () => {
      const p = pendingSos();
      if (!p || !navigator.onLine) return;
      try {
        const pressed = new Date(p.pressed_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
        const r = await api("/emergency/sos", { method: "POST", body: { ...p.body, note: `SOS pressed at ${pressed} while offline - sent after reconnecting.` } });
        clearPendingSos();
        toast(`Your offline SOS was sent now. Contacts: ${r.delivery_text}.`, "danger", 15000, "SOS delivered after reconnecting");
        refreshStatus();
      } catch (e) { if (e.status && e.status < 500) clearPendingSos(); }
    };
    flush();
    window.addEventListener("online", flush);
    return () => window.removeEventListener("online", flush);
  }, [user?.id]); // eslint-disable-line

  /* ---- shake-to-SOS (opt-in per device, Settings → Notifications & alerts) ---- */
  const [shakeVer, setShakeVer] = useState(0);
  useEffect(() => { const f = () => setShakeVer((v) => v + 1); window.addEventListener("aura-shake-changed", f); return () => window.removeEventListener("aura-shake-changed", f); }, []);
  useEffect(() => {
    let enabled = false;
    try { enabled = localStorage.getItem(SHAKE_KEY) === "1"; } catch { /* ignore */ }
    if (!enabled || !("DeviceMotionEvent" in window)) return;
    const detect = makeShakeDetector();
    const onMotion = (e) => {
      const a = e.accelerationIncludingGravity;
      if (!a || a.x == null) return;
      if (detect(a.x, a.y, a.z, e.timeStamp || performance.now()) && !sosOpen) { setSosAuto(true); setSosOpen(true); }
    };
    window.addEventListener("devicemotion", onMotion);
    return () => window.removeEventListener("devicemotion", onMotion);
  }, [sosOpen, shakeVer]); // eslint-disable-line

  /* ---- low-battery safeguard during a journey (Battery Status API: Chrome / Edge / Android) ---- */
  useEffect(() => {
    const j = status.journey;
    if (!j || !navigator.getBattery) return;
    let bat = null, sent = false;
    const check = () => {
      if (!bat || sent || bat.charging || bat.level > 0.15) return;
      sent = true;
      api(`/journeys/${j.id}/battery`, { method: "POST", body: { level: bat.level, charging: bat.charging } })
        .then((r) => { if (r.alerted) toast(`Battery ${Math.round(bat.level * 100)}% – low-battery alert with your live link to contacts: ${r.delivery_text}.`, r.delivery.reached ? "warn" : "danger", 12000); })
        .catch(() => { sent = false; });
    };
    navigator.getBattery().then((b) => { bat = b; check(); b.addEventListener("levelchange", check); b.addEventListener("chargingchange", check); }).catch(() => {});
    return () => { if (bat) { bat.removeEventListener("levelchange", check); bat.removeEventListener("chargingchange", check); } };
  }, [status.journey?.id]); // eslint-disable-line

  /* ---- journey ping handler (shared by live GPS and the demo simulator) ---- */
  const handleEvents = useCallback((r) => {
    for (const ev of r.events || []) {
      if (ev.type === "deviation") setDevPrompt(ev);
      else if (ev.type === "arrival") setArrival(ev);
      else if (ev.type === "high_risk_entry") setRiskAlert(ev);
      else if (ev.type === "deviation_escalated") toast(ev.message, "danger", 10000);
      else if (ev.type === "low_accuracy" || ev.type === "stale_location") toast(ev.message, "warn", 5000);
    }
  }, [toast]);
  const sendPing = useCallback(async (jid, lat, lon, accuracy, at, source = "gps") => {
    const r = await api(`/journeys/${jid}/location`, { method: "POST",
      body: { lat, lon, accuracy_m: accuracy ?? null, recorded_at: new Date(at || Date.now()).toISOString(), source } });
    handleEvents(r);
    return r;
  }, [handleEvents]);

  // Pings that failed (no network) are queued with their ORIGINAL fix time and replayed when the connection
  // returns, so the journey track has no holes. The server stores late fixes but never acts on them as current.
  const flushQueue = useCallback(async () => {
    const q = pingQueue.current;
    while (q.length) {
      const p = q[0];
      try { await api(`/journeys/${p.jid}/location`, { method: "POST", body: p.body }); q.shift(); }
      catch (e) { if (e.status && e.status < 500) q.shift(); else break; }     // 4xx (journey ended…) -> drop
    }
    try { sessionStorage.setItem("aura_ping_queue", JSON.stringify(q)); } catch { /* ignore */ }
    setQueued(q.length);
  }, []);
  const pushPing = useCallback(async (jid, g) => {
    lastPing.current = { t: Date.now(), lat: g.lat, lon: g.lon };
    const body = { lat: g.lat, lon: g.lon, accuracy_m: g.accuracy ?? null, recorded_at: new Date(g.at).toISOString(), source: "gps" };
    try {
      if (pingQueue.current.length) await flushQueue();
      handleEvents(await api(`/journeys/${jid}/location`, { method: "POST", body }));
    } catch (e) {
      if (!e.status || e.status >= 500) {                      // network / server down -> keep it
        pingQueue.current = [...pingQueue.current.slice(-59), { jid, body }];
        try { sessionStorage.setItem("aura_ping_queue", JSON.stringify(pingQueue.current)); } catch { /* ignore */ }
        setQueued(pingQueue.current.length);
      }
    }
  }, [flushQueue, handleEvents]);
  useEffect(() => { window.addEventListener("online", flushQueue); return () => window.removeEventListener("online", flushQueue); }, [flushQueue]);

  // live GPS -> journey pings (every 10 s or 25 m of movement)
  useEffect(() => {
    const j = status.journey, g = geo.loc;
    if (!j || !g || g.source !== "gps" || simulating) return;
    if (Date.now() - g.at > 60000 || g.accuracy > 1000) return;           // outdated or unusable fix: don't send
    const L = lastPing.current, moved = Math.hypot((g.lat - L.lat) * 111000, (g.lon - L.lon) * 108000);
    if (Date.now() - L.t < 10000 && moved < 25) return;
    pushPing(j.id, g);
  }, [geo.loc?.lat, geo.loc?.lon, geo.loc?.at, status.journey?.id]); // eslint-disable-line

  // heartbeat: while standing still the browser may deliver no new fixes; ask for one and re-send the
  // position every 30 s so contacts never see a frozen "last update" for someone who is simply waiting.
  useEffect(() => {
    if (!status.journey || simulating) return;
    const t = setInterval(() => {
      const g = geo.loc;
      if (Date.now() - lastPing.current.t < 30000) return;
      if (!g || g.source !== "gps" || Date.now() - g.at > 30000) { geo.refresh?.(); return; }
      pushPing(status.journey.id, g);
    }, 10000);
    return () => clearInterval(t);
  }, [status.journey?.id, simulating, geo.loc, pushPing]); // eslint-disable-line

  // keep the screen awake during a journey or emergency: on most phones GPS stops when the screen locks
  const [awake, setAwake] = useState(false);
  useEffect(() => {
    const need = !!(status.journey || status.emergency) && user?.location_consent && !simulating;
    if (!need || !("wakeLock" in navigator)) { setAwake(false); return; }
    let lock = null, dead = false;
    const acquire = async () => {
      try {
        if (document.visibilityState !== "visible" || dead) return;
        lock = await navigator.wakeLock.request("screen");
        setAwake(true);
        lock.addEventListener("release", () => setAwake(false));
      } catch { setAwake(false); }
    };
    acquire();
    const onVis = () => { if (document.visibilityState === "visible") acquire(); };
    document.addEventListener("visibilitychange", onVis);
    return () => { dead = true; document.removeEventListener("visibilitychange", onVis); lock?.release().catch(() => {}); setAwake(false); };
  }, [!!status.journey, !!status.emergency, user?.location_consent, simulating]); // eslint-disable-line

  // passive risk-zone monitoring (consent required; every 60 s or 100 m)
  useEffect(() => {
    const g = geo.loc;
    if (!g || g.source !== "gps" || !user?.location_consent || !user?.risk_alerts_enabled || status.journey) return;
    const L = lastMonitor.current, moved = Math.hypot((g.lat - L.lat) * 111000, (g.lon - L.lon) * 108000);
    if (Date.now() - L.t < 60000 && moved < 100) return;
    lastMonitor.current = { t: Date.now(), lat: g.lat, lon: g.lon };
    api("/risk/monitor", { method: "POST", body: { lat: g.lat, lon: g.lon, accuracy_m: g.accuracy ?? null } })
      .then((r) => { if (r.alert) { setRiskAlert(r.alert); notifyBrowser("Higher-risk area", r.alert.message); } }).catch(() => {});
  }, [geo.loc?.lat, geo.loc?.lon, user?.location_consent, user?.risk_alerts_enabled, status.journey]); // eslint-disable-line

  const devRespond = async (action) => {
    const j = status.journey; setDevPrompt(null);
    try {
      const r = await api(`/journeys/${j.id}/deviation`, { method: "POST", body: { action, lat: geo.loc?.lat ?? null, lon: geo.loc?.lon ?? null } });
      if (action === "acknowledge") toast("Thanks – deviation alerts paused for 5 minutes.", "ok");
      else toast(`SOS created. Contacts: ${r.emergency.delivery_text}.`, "danger", 12000);
      refreshStatus();
    } catch (e) { toast(e.message, "danger"); }
  };
  const confirmArrival = async () => {
    const j = status.journey; setArrival(null);
    try { await api(`/journeys/${j.id}/complete`, { method: "POST" }); toast("Arrived safely – location sharing stopped.", "ok"); refreshStatus(); }
    catch (e) { toast(e.message, "danger"); }
  };
  const checkinSafe = async () => {
    try { await api(`/checkins/${status.checkin.id}/confirm`, { method: "POST" }); toast("Checked in – marked safe.", "ok"); refreshStatus(); }
    catch (e) { toast(e.message, "danger"); }
  };

  const emergency = status.emergency && !["safe_phrase", "silent"].includes(status.emergency.trigger) ? status.emergency : null;
  const overdue = status.checkin && ["overdue", "escalated"].includes(status.checkin.status) ? status.checkin : null;
  const title = NAV.find(([to]) => to === loc.pathname)?.[2] ?? "AURA-SHIELD";
  const safety = { ...status, refreshStatus, sendPing, openSOS: () => { setSosAuto(false); setSosOpen(true); }, setStatus, simulating,
    setSimulating, awake, queued, startFakeCall: setFakeCall };

  return (
    <SafetyCtx.Provider value={safety}>
      <div className="floral-bg min-h-screen">
        {/* desktop sidebar */}
        <aside className="fixed inset-y-0 left-0 z-40 hidden w-64 flex-col border-r border-lavender-100 bg-white/70 px-4 py-5 backdrop-blur-xl lg:flex">
          <div className="relative mb-6 px-2"><Brand sub /><Butterfly size={22} className="absolute -top-1 right-0 rotate-12 opacity-80" /></div>
          <div className="grow overflow-y-auto scrollbar-thin"><SideNav /></div>
          <div className="relative mt-3 overflow-hidden rounded-3xl bg-gradient-to-br from-lavender-100 via-white to-blush-50 p-3.5 ring-1 ring-lavender-100">
            <Sprig width={110} height={55} color="#d2bffa" className="pointer-events-none absolute -bottom-3 -right-4 opacity-70" />
            <div className="relative font-brand text-xl leading-tight text-lavender-700">Fearless steps,</div>
            <div className="relative text-[11px] font-medium text-plum-500">every single day. In danger, call <b>112</b>.</div>
          </div>
          <button className="btn-danger btn-lg mt-4 w-full" onClick={() => setSosOpen(true)}><Siren size={20} />SOS</button>
          <div className="mt-4 flex items-center gap-3 rounded-2xl bg-lavender-50 p-3">
            <div className="grid h-9 w-9 place-items-center rounded-full bg-gradient-to-br from-lavender-400 to-blush-400 font-bold text-white">{user?.name?.[0]}</div>
            <div className="min-w-0 grow"><div className="truncate text-sm font-semibold text-plum-800">{user?.name}</div><div className="truncate text-[11px] text-plum-400">{user?.email}</div></div>
            <button className="btn-ghost p-2" onClick={() => logout()} title="Log out" aria-label="Log out"><LogOut size={16} /></button>
          </div>
        </aside>

        <div className="lg:pl-64">
          {/* top bar */}
          <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-lavender-100/70 bg-white/60 px-4 py-2.5 backdrop-blur-xl sm:px-6">
            <div className="lg:hidden"><Brand /></div>
            <div className="hidden font-display text-lg font-semibold text-plum-700 lg:block">{title}</div>
            <div className="grow" />
            <button onClick={() => nav("/settings?tab=privacy")}
              className={`hidden items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-semibold sm:flex ${geo.loc?.source === "gps" ? "bg-emerald-50 text-emerald-700" : geo.loc ? "bg-amber-50 text-amber-700" : "bg-lilac-100 text-plum-500"}`}>
              <LocateFixed size={14} /><span className="max-w-[220px] truncate">{geo.area?.label ? `${geo.area.label} · ` : ""}{geo.loc?.source === "gps" ? `GPS ±${Math.round(geo.loc.accuracy || 0)} m` : geo.loc ? "Manual location" : "Location off"}</span>
            </button>
            {status.journey && <button onClick={() => nav("/journey")} className="hidden items-center gap-1.5 rounded-full bg-lavender-100 px-3 py-1.5 text-xs font-semibold text-lavender-800 sm:flex"><Route size={14} />Sharing live · {Math.round(status.journey.progress_pct || 0)}%</button>}
            <Bellmenu items={alerts} onOpen={markSeen} />
          </header>

          {/* critical banners */}
          <AnimatePresence>
            {(emergency || overdue) && (
              <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}
                className="bg-gradient-to-r from-blush-600 to-blush-500 px-4 py-2.5 text-sm text-white sm:px-6">
                {emergency ? (
                  <div className="flex flex-wrap items-center gap-3"><Siren size={18} /><b>Emergency active</b> since {new Date(emergency.created_at).toLocaleTimeString()} · contacts: {emergency.delivery_text}
                    <div className="grow" /><a href="tel:112" className="btn-sm rounded-xl bg-white/20 px-3 py-1 font-semibold">Call 112</a><button className="btn-sm rounded-xl bg-white px-3 py-1 font-semibold text-blush-700" onClick={() => nav("/sos")}>Manage</button></div>
                ) : (
                  <div className="flex flex-wrap items-center gap-3"><TimerReset size={18} /><b>Check-in {overdue.status === "escalated" ? "missed – contacts notified" : "overdue"}:</b> {overdue.label}
                    <div className="grow" /><button className="btn-sm rounded-xl bg-white px-3 py-1 font-semibold text-blush-700" onClick={checkinSafe}>I'm Safe</button></div>
                )}
              </motion.div>
            )}
          </AnimatePresence>

          <main className="mx-auto max-w-7xl px-4 pb-32 pt-6 sm:px-6 lg:pb-12">
            {!online && (
              <div role="status" className="mb-4 flex flex-wrap items-center gap-2 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-800">
                <WifiOff size={16} /><b>You're offline.</b> SOS is saved and sent when you reconnect, and you can text your contacts from your phone. Siren and fake call still work.
              </div>
            )}
            {/* enter-only transition: each page mounts exactly once per navigation */}
            <motion.div key={loc.pathname} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: .22 }}>
              {children}
            </motion.div>
          </main>
        </div>

        {/* desktop floating SOS (always reachable) */}
        <button onClick={() => setSosOpen(true)} aria-label="Open SOS"
          className="fixed bottom-6 right-6 z-[800] hidden h-16 w-16 place-items-center rounded-full bg-gradient-to-br from-blush-500 to-blush-700 font-black text-white shadow-sos transition hover:scale-105 lg:grid">
          <span className="absolute inset-0 animate-pulsering rounded-full bg-blush-400/40" /><span className="relative">SOS</span>
        </button>

        {/* mobile bottom navigation */}
        <nav className="pb-safe fixed inset-x-0 bottom-0 z-[800] border-t border-lavender-100 bg-white/90 backdrop-blur-xl lg:hidden">
          <div className="mx-auto grid max-w-md grid-cols-5 items-end px-2 pt-1.5">
            {MOBILE.map((m) => m ? (
              <MobileLink key={m[0]} to={m[0]} Icon={m[1]} label={m[2]} />
            ) : (
              <button key="sos" onClick={() => setSosOpen(true)} aria-label="Open SOS" className="-mt-7 flex flex-col items-center">
                <span className="relative grid h-16 w-16 place-items-center rounded-full border-4 border-white bg-gradient-to-br from-blush-500 to-blush-700 text-sm font-black text-white shadow-sos">
                  <span className="absolute inset-0 animate-pulsering rounded-full bg-blush-400/40" /><span className="relative">SOS</span></span>
              </button>
            ))}
            <button onClick={() => setMore(true)} className="flex flex-col items-center gap-0.5 py-1.5 text-[10px] font-semibold text-plum-400"><Ellipsis size={21} />More</button>
          </div>
        </nav>
        <AnimatePresence>
          {more && (
            <motion.div className="fixed inset-0 z-[1100] bg-plum-900/30 backdrop-blur-sm lg:hidden" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setMore(false)}>
              <motion.div className="absolute inset-x-0 bottom-0 rounded-t-4xl bg-white p-5 pb-8" initial={{ y: 300 }} animate={{ y: 0 }} exit={{ y: 300 }} transition={{ type: "spring", damping: 28 }} onClick={(e) => e.stopPropagation()}>
                <div className="mx-auto mb-4 h-1.5 w-10 rounded-full bg-lavender-200" />
                <SideNav onNavigate={() => setMore(false)} />
                <button className="btn-outline mt-3 w-full" onClick={() => logout()}><LogOut size={16} />Log out</button>
              </motion.div>
            </motion.div>
          )}
        </AnimatePresence>

        <SOSDialog open={sosOpen} auto={sosAuto} onClose={() => { setSosOpen(false); setSosAuto(false); }} />
        <FakeCallOverlay call={fakeCall} onEnd={() => setFakeCall(null)} />
        <RiskAlertModal alert={riskAlert} onClose={() => setRiskAlert(null)} inJourney={!!status.journey} />
        <Modal open={!!devPrompt} onClose={() => setDevPrompt(null)} title="Are you OK?">
          <p className="text-sm text-plum-600">{devPrompt?.message}</p>
          <div className="mt-5 grid gap-2">
            <button className="btn-success btn-lg" onClick={() => devRespond("acknowledge")}>I'm OK – I changed my route</button>
            <button className="btn-danger btn-lg" onClick={() => devRespond("need_help")}><Siren size={18} />I need help</button>
          </div>
        </Modal>
        <Modal open={!!arrival} onClose={() => setArrival(null)} title="You've reached your destination">
          <p className="text-sm text-plum-600">Confirm you've arrived safely? Your contacts will be told and live sharing will stop.</p>
          <div className="mt-5 flex gap-2"><button className="btn-success grow" onClick={confirmArrival}><CircleCheck size={16} />Yes, I've arrived</button><button className="btn-outline" onClick={() => setArrival(null)}>Not yet</button></div>
        </Modal>
      </div>
    </SafetyCtx.Provider>
  );
}

