import { Bell, Database, Download, KeyRound, LocateFixed, LogOut, MapPin, Shield, Trash2, User } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { TIPS } from "../tips.js";
import { api, auth } from "../api";
import { disablePush, enablePush, pushSupported } from "../push.js";
import { requestMotionPermission, SHAKE_KEY, shakeSupported } from "../safetytools.js";
import { useApp } from "../App.jsx";
import { ManualPicker } from "../components/LocationTools.jsx";
import { ErrorNote, Field, Modal, Note, PageHeader, Tabs, Toggle } from "../components/ui.jsx";

function Profile() {
  const { user, refreshUser, toast } = useApp();
  const [f, setF] = useState({ name: user.name, phone: user.phone || "" });
  const [err, setErr] = useState("");
  const save = async (e) => {
    e.preventDefault(); setErr("");
    try { await api("/me/profile", { method: "PATCH", body: { name: f.name, phone: f.phone || null } }); await refreshUser(); toast("Profile saved", "ok"); }
    catch (ex) { setErr(ex.message); }
  };
  return (
    <form onSubmit={save} className="card max-w-xl space-y-4">
      <div className="flex items-center gap-4">
        <div className="grid h-16 w-16 place-items-center rounded-3xl bg-gradient-to-br from-lavender-400 to-blush-400 text-2xl font-bold text-white">{user.name[0]}</div>
        <div><div className="font-display text-xl font-semibold">{user.name}</div><div className="text-sm text-plum-400">{user.email} · member since {new Date(user.created_at).toLocaleDateString()}</div></div>
      </div>
      <Field label="Full name"><input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required minLength={2} /></Field>
      <Field label="Phone" hint="Used as your callback number in alerts."><input className="input" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} placeholder="+91 98xxxxxxxx" /></Field>
      <Field label="E-mail"><input className="input" value={user.email} disabled /></Field>
      <ErrorNote>{err}</ErrorNote>
      <button className="btn-primary">Save profile</button>
    </form>
  );
}

function Security() {
  const { setUser, refreshUser, toast, logout } = useApp();
  const [f, setF] = useState({ current_password: "", new_password: "", repeat: "" });
  const [err, setErr] = useState("");
  const change = async (e) => {
    e.preventDefault(); setErr("");
    if (f.new_password !== f.repeat) return setErr("New passwords don't match");
    try {
      const r = await api("/auth/change-password", { method: "POST", body: { current_password: f.current_password, new_password: f.new_password } });
      auth.set(r.token); await refreshUser(); setF({ current_password: "", new_password: "", repeat: "" });
      toast("Password changed – other devices were signed out.", "ok");
    } catch (ex) { setErr(ex.message); }
  };
  return (
    <div className="grid max-w-4xl gap-5 lg:grid-cols-2">
      <form onSubmit={change} className="card space-y-3">
        <div className="card-title"><KeyRound size={18} className="text-lavender-500" />Change password</div>
        <input className="input" type="password" placeholder="Current password" value={f.current_password} onChange={(e) => setF({ ...f, current_password: e.target.value })} required aria-label="Current password" />
        <input className="input" type="password" placeholder="New password" minLength={8} value={f.new_password} onChange={(e) => setF({ ...f, new_password: e.target.value })} required aria-label="New password" />
        <input className="input" type="password" placeholder="Repeat new password" minLength={8} value={f.repeat} onChange={(e) => setF({ ...f, repeat: e.target.value })} required aria-label="Repeat new password" />
        <ErrorNote>{err}</ErrorNote>
        <button className="btn-primary">Update password</button>
      </form>
      <div className="card space-y-3">
        <div className="card-title"><Shield size={18} className="text-lavender-500" />Sessions</div>
        <p className="text-sm text-plum-500">Sessions expire automatically after 24 hours. If you lost a device, sign out everywhere.</p>
        <button className="btn-outline w-full" onClick={() => logout(false)}><LogOut size={15} />Log out of this device</button>
        <button className="btn-danger w-full" onClick={() => logout(true)}><LogOut size={15} />Log out of all devices</button>
      </div>
    </div>
  );
}

function Privacy() {
  const { user, refreshUser, toast, geo } = useApp();
  const [phrase, setPhrase] = useState(user.safe_phrase || "");
  const [picker, setPicker] = useState(false);
  const patch = async (body, msg = "Saved") => {
    try { await api("/me/settings", { method: "PATCH", body }); await refreshUser(); toast(msg, "ok"); } catch (e) { toast(e.message, "danger"); }
  };
  const setConsent = async (v) => {
    if (v) { const ok = await geo.request(); if (!ok) return toast("Your browser blocked location access. Allow it in the site settings first.", "warn", 9000); }
    patch({ location_consent: v }, v ? "Location enabled" : "Location disabled – stored location erased");
  };
  return (
    <div className="grid max-w-5xl gap-5 lg:grid-cols-2">
      <div className="card space-y-1">
        <div className="card-title mb-2"><LocateFixed size={18} className="text-lavender-500" />Location permission</div>
        <Toggle on={!!user.location_consent} onChange={setConsent} label="Allow AURA-SHIELD to use my location" hint="Required for live risk checks, zone alerts, journeys and SOS location. Turning it off erases your stored location." />
        <div className="py-1 text-xs text-plum-400">Browser permission: <b>{geo.perm}</b>{geo.gps ? ` · GPS ±${Math.round(geo.gps.accuracy)} m` : ""}{geo.error ? ` · ${geo.error}` : ""}</div>
        <div className="flex flex-wrap gap-2 pt-2">
          <button className="btn-outline btn-sm" onClick={() => setPicker(true)}><MapPin size={13} />{geo.manual ? "Change manual location" : "Set manual location"}</button>
          {geo.manual && <span className="chip-amber">Manual location in use when GPS is off</span>}
        </div>
      </div>
      <div className="card space-y-1">
        <div className="card-title mb-2"><MapPin size={18} className="text-lavender-500" />Location sharing</div>
        <Toggle on={user.share_precision === "approximate"} onChange={(v) => patch({ share_precision: v ? "approximate" : "exact" })} label="Share approximate location only (~100 m)" hint="Applies to SOS messages, check-in alerts and live links." />
        <Toggle on={!!user.share_location_in_alerts} onChange={(v) => patch({ share_location_in_alerts: v })} label="Include my location in alerts" hint="If off, alerts are sent without location or live links." />
        <Field label="Follow-Me link expires after"><select className="select" value={user.share_default_expiry_min} onChange={(e) => patch({ share_default_expiry_min: +e.target.value })}>{[30, 60, 120, 240, 480, 1440].map((m) => <option key={m} value={m}>{m < 60 ? `${m} minutes` : `${m / 60} hours`}</option>)}</select></Field>
      </div>
      <div className="card space-y-3">
        <div className="card-title"><Shield size={18} className="text-lavender-500" />Discreet emergency phrase</div>
        <p className="text-sm text-plum-500">If you type this phrase to the assistant, a <b>silent SOS</b> goes to your contacts and the assistant replies normally – nothing alarming appears on screen.</p>
        <input className="input" value={phrase} onChange={(e) => setPhrase(e.target.value)} placeholder="e.g. is the pharmacy open late" maxLength={80} aria-label="Safe phrase" />
        <div className="flex gap-2"><button className="btn-primary btn-sm" onClick={() => patch({ safe_phrase: phrase }, phrase ? "Safe phrase saved" : "Safe phrase removed")}>Save phrase</button>{user.safe_phrase && <button className="btn-ghost btn-sm" onClick={() => { setPhrase(""); patch({ safe_phrase: "" }, "Safe phrase removed"); }}>Remove</button>}</div>
      </div>
      <div className="card space-y-3">
        <div className="card-title"><Database size={18} className="text-lavender-500" />Data retention</div>
        <Field label="Keep location-bearing history for" hint="Older risk assessments and alerts are deleted, and coordinates are removed from older journeys and emergencies. Journey tracks are deleted 24 h after a journey ends."><select className="select" value={user.retention_days} onChange={(e) => patch({ retention_days: +e.target.value })}>{[1, 7, 30, 90, 180, 365].map((d) => <option key={d} value={d}>{d} day{d > 1 ? "s" : ""}</option>)}</select></Field>
      </div>
      <ManualPicker open={picker} onClose={() => setPicker(false)} />
    </div>
  );
}

function Notifications() {
  const { user, refreshUser, toast } = useApp();
  const [perm, setPerm] = useState(typeof Notification !== "undefined" ? Notification.permission : "unsupported");
  const [pushState, setPushState] = useState(null);
  const [pushInfo, setPushInfo] = useState(null);
  const [shake, setShake] = useState(() => { try { return localStorage.getItem(SHAKE_KEY) === "1"; } catch { return false; } });
  const toggleShake = async (v) => {
    if (v && !(await requestMotionPermission())) return toast("Motion sensor access was not granted on this device.", "warn");
    try { v ? localStorage.setItem(SHAKE_KEY, "1") : localStorage.removeItem(SHAKE_KEY); } catch { /* ignore */ }
    setShake(v); window.dispatchEvent(new Event("aura-shake-changed"));
    toast(v ? "Shake-to-SOS on for this device: shake firmly 4 times – a 5-second countdown lets you cancel." : "Shake-to-SOS off.", "ok", 8000);
  };
  const refreshPush = () => api("/push/status").then(setPushState).catch(() => setPushState(null));
  useEffect(() => { refreshPush(); }, []);
  const testPush = async () => {
    try { const r = await api("/push/test", { method: "POST" }); toast(r.sent ? "Test push accepted by the push service – it should appear in a moment." : `Push not sent (${r.failed ? "push service error" : "no subscription"}).`, r.sent ? "ok" : "warn", 7000); refreshPush(); }
    catch (e) { toast(e.message, "danger"); }
  };
  const patch = async (body) => { try { await api("/me/settings", { method: "PATCH", body }); await refreshUser(); toast("Saved", "ok"); } catch (e) { toast(e.message, "danger"); } };
  const enable = async (v) => {
    if (v && perm !== "granted" && typeof Notification !== "undefined") { const p = await Notification.requestPermission(); setPerm(p); if (p !== "granted") return toast("Notifications are blocked by your browser.", "warn"); }
    patch({ notifications_consent: v });
    if (v) { const r = await enablePush().catch((e) => ({ ok: false, reason: e.message })); setPushInfo(r.ok ? null : r.reason); refreshPush(); }
    else { await disablePush(); refreshPush(); }
  };
  const providers = user.notification_providers || {};
  return (
    <div className="grid max-w-5xl gap-5 lg:grid-cols-2">
      <div className="card space-y-1">
        <div className="card-title mb-2"><Bell size={18} className="text-lavender-500" />Notifications to you</div>
        <Toggle on={!!user.notifications_consent} onChange={enable} disabled={perm === "unsupported"} label="Browser notifications" hint={`Check-in reminders, overdue prompts and risk-area alerts · browser permission: ${perm}`} />
        <div className="rounded-2xl bg-lavender-50 p-3 text-sm">
          <div>Background push (works when the app is closed): <b className={pushState?.devices ? "text-emerald-600" : "text-amber-700"}>
            {!pushSupported() ? "not supported by this browser" : pushState?.devices ? `${pushState.devices} device(s) subscribed` : "not subscribed"}</b></div>
          {pushInfo && <div className="mt-1 text-amber-700">{pushInfo}</div>}
          {pushState?.devices > 0 && <button className="btn-ghost mt-2 !px-3 !py-1.5 text-xs" onClick={testPush}><Bell size={13} />Send a test push</button>}
          <div className="mt-1 text-xs text-plum-400">"Sent" means the browser's push service accepted it – push services do not confirm on-screen display. On iPhone, add AURA-SHIELD to the Home Screen first.</div>
        </div>
        <Toggle on={shake} onChange={toggleShake} disabled={!shakeSupported()} label="Shake phone to start SOS (this device)"
          hint="Shake firmly 4 times. A 5-second countdown lets you cancel before contacts are alerted. Works while AURA-SHIELD is open." />
        <Field label="Default check-in reminder"><select className="select" value={user.checkin_default_reminder_min} onChange={(e) => patch({ checkin_default_reminder_min: +e.target.value })}>{[0, 2, 5, 10, 15].map((m) => <option key={m} value={m}>{m ? `${m} min before` : "No reminder"}</option>)}</select></Field>
        <Field label="Default grace period"><select className="select" value={user.checkin_default_grace_min} onChange={(e) => patch({ checkin_default_grace_min: +e.target.value })}>{[1, 2, 5, 10, 15, 30].map((m) => <option key={m} value={m}>{m} min</option>)}</select></Field>
      </div>
      <div className="card space-y-1">
        <div className="card-title mb-2"><Shield size={18} className="text-lavender-500" />Risk alerts</div>
        <Toggle on={!!user.risk_alerts_enabled} onChange={(v) => patch({ risk_alerts_enabled: v })} label="Alert me when I enter a higher-risk area" />
        <Field label="From level"><select className="select" value={user.risk_alert_min_level} onChange={(e) => patch({ risk_alert_min_level: e.target.value })}>{["Moderate", "High", "Critical"].map((l) => <option key={l}>{l}</option>)}</select></Field>
        <Toggle on={!!user.risk_alert_notify_contacts} onChange={(v) => patch({ risk_alert_notify_contacts: v })} label="Tell contacts when I enter a Critical area" />
      </div>
      <div className="card lg:col-span-2">
        <div className="card-title mb-2">Delivery to your contacts</div>
        <div className="grid gap-2 sm:grid-cols-2 text-sm">
          <div className="rounded-2xl bg-lavender-50 p-3">SMS (Twilio): <b className={providers.sms ? "text-emerald-600" : "text-amber-700"}>{providers.sms ? "configured" : "not configured"}</b></div>
          <div className="rounded-2xl bg-lavender-50 p-3">E-mail (SMTP): <b className={providers.email ? "text-emerald-600" : "text-amber-700"}>{providers.email ? "configured" : "not configured"}</b></div>
        </div>
        {!providers.sms && !providers.email && <div className="mt-3"><Note tone="amber">Without a provider, alerts are recorded with status "not delivered". The server administrator can add Twilio or SMTP credentials in <span className="kbd">backend/.env</span>.</Note></div>}
      </div>
    </div>
  );
}

function DataTab() {
  const { toast, logout } = useApp();
  const [cats, setCats] = useState([]);
  const [confirm, setConfirm] = useState(null);
  const [typed, setTyped] = useState("");
  const CATS = [["assistant", "Assistant conversations"], ["assessments", "Risk assessments"], ["journeys", "Finished journeys"], ["checkins", "Finished check-ins"], ["emergency", "Resolved emergencies"], ["alerts", "Alerts & risk alerts"], ["notifications", "Notification outbox"], ["reports", "Incident reports"], ["location", "Last known location"]];
  const exportData = async () => {
    try {
      const d = await api("/me/export");
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(d, null, 2)], { type: "application/json" }));
      a.download = "aura-shield-my-data.json"; a.click();
    } catch (e) { toast(e.message, "danger"); }
  };
  const delSelected = async () => {
    try { const r = await api("/me/delete-data", { method: "POST", body: { categories: cats } }); toast(`Deleted: ${Object.entries(r.deleted).map(([k, v]) => `${k} ${v}`).join(", ")}`, "ok", 8000); setCats([]); }
    catch (e) { toast(e.message, "danger"); }
    setConfirm(null);
  };
  const delAccount = async () => {
    try { await api("/me", { method: "DELETE" }); auth.set(null); toast("Account and all data deleted.", "ok"); logout(); } catch (e) { toast(e.message, "danger"); }
  };
  return (
    <div className="grid max-w-5xl gap-5 lg:grid-cols-2">
      <div className="card space-y-3">
        <div className="card-title"><Download size={18} className="text-lavender-500" />Export my data</div>
        <p className="text-sm text-plum-500">Download everything AURA-SHIELD stores about you as JSON.</p>
        <button className="btn-outline" onClick={exportData}><Download size={15} />Download export</button>
      </div>
      <div className="card space-y-3">
        <div className="card-title"><Trash2 size={18} className="text-lavender-500" />Delete selected data</div>
        <div className="grid grid-cols-2 gap-1.5">{CATS.map(([k, l]) => <label key={k} className="flex items-center gap-2 text-sm"><input type="checkbox" className="accent-lavender-500" checked={cats.includes(k)} onChange={() => setCats((x) => (x.includes(k) ? x.filter((y) => y !== k) : [...x, k]))} />{l}</label>)}</div>
        <button className="btn-outline" disabled={!cats.length} onClick={() => setConfirm("some")}><Trash2 size={15} />Delete selected</button>
      </div>
      <div className="card space-y-3 border-blush-200 lg:col-span-2">
        <div className="card-title text-blush-700"><Trash2 size={18} />Delete account</div>
        <p className="text-sm text-plum-500">Permanently deletes your account, contacts, journeys, check-ins, emergencies, conversations and assessments. This cannot be undone.</p>
        <button className="btn-danger w-fit" onClick={() => setConfirm("all")}>Delete my account</button>
      </div>
      <Modal open={confirm === "some"} onClose={() => setConfirm(null)} title="Delete selected data?">
        <p className="text-sm text-plum-600">This permanently removes: {cats.map((c) => CATS.find((x) => x[0] === c)[1]).join(", ")}.</p>
        <div className="mt-5 flex gap-2"><button className="btn-danger grow" onClick={delSelected}>Delete</button><button className="btn-outline" onClick={() => setConfirm(null)}>Cancel</button></div>
      </Modal>
      <Modal open={confirm === "all"} onClose={() => { setConfirm(null); setTyped(""); }} title="Delete your account?">
        <p className="text-sm text-plum-600">Type <b>DELETE</b> to confirm.</p>
        <input className="input mt-3" value={typed} onChange={(e) => setTyped(e.target.value)} aria-label="Type DELETE" />
        <div className="mt-5 flex gap-2"><button className="btn-danger grow" disabled={typed !== "DELETE"} onClick={delAccount}>Delete forever</button><button className="btn-outline" onClick={() => setConfirm(null)}>Cancel</button></div>
      </Modal>
    </div>
  );
}

export default function Settings() {
  const [sp, setSp] = useSearchParams();
  const tab = sp.get("tab") || "profile";
  const { logout } = useApp();
  useEffect(() => { window.scrollTo(0, 0); }, [tab]);
  return (
    <div>
      <PageHeader icon={User} art="settings" tone="lilac" eyebrow="You are in control" tips={TIPS.settings} title="Profile, Privacy & Settings" subtitle="You decide what is shared, with whom and for how long" actions={<button className="btn-outline btn-sm" onClick={() => logout()}><LogOut size={14} />Log out</button>} />
      <Tabs value={tab} onChange={(t) => setSp({ tab: t })} tabs={[["profile", "Profile", User], ["security", "Account security", KeyRound], ["privacy", "Privacy & location", LocateFixed], ["notifications", "Notifications & alerts", Bell], ["data", "Your data", Database]]} />
      {tab === "profile" && <Profile />}
      {tab === "security" && <Security />}
      {tab === "privacy" && <Privacy />}
      {tab === "notifications" && <Notifications />}
      {tab === "data" && <DataTab />}
    </div>
  );
}
