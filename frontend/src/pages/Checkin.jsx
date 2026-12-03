import { motion } from "framer-motion";
import { BellRing, CircleCheck, Clock, Hourglass, Plus, TimerReset, Users, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { TIPS } from "../tips.js";
import { api, fmtDateTime, fmtTime } from "../api";
import { useApp } from "../App.jsx";
import ContactPicker from "../components/ContactPicker.jsx";
import { useSafety } from "../components/Shell.jsx";
import { Countdown, DeliveryList, Empty, ErrorNote, Field, Loading, Modal, Note, PageHeader, Seg, Toggle, useNow } from "../components/ui.jsx";

const STATUS = {
  active: ["chip", "Waiting for you"], overdue: ["chip-amber", "Overdue – grace period"], escalated: ["chip-blush", "Contacts notified"],
  completed: ["chip-green", "Completed"], cancelled: ["chip-gray", "Cancelled"],
};

function Ring({ c }) {
  const now = useNow();
  const start = new Date(c.created_at).getTime(), end = new Date(c.expected_at).getTime(), grace = new Date(c.grace_ends_at).getTime();
  const overdue = now > end;
  const pct = overdue ? Math.min(1, (now - end) / (grace - end)) : Math.max(0, Math.min(1, (now - start) / (end - start)));
  const R = 88, C = 2 * Math.PI * R;
  const color = c.status === "escalated" ? "#d93f6a" : overdue ? "#f59e0b" : "#9f7aea";
  return (
    <div className="relative mx-auto h-56 w-56">
      <svg viewBox="0 0 200 200" className="h-full w-full -rotate-90">
        <circle cx="100" cy="100" r={R} fill="none" stroke="#f1ebff" strokeWidth="12" />
        <motion.circle cx="100" cy="100" r={R} fill="none" stroke={color} strokeWidth="12" strokeLinecap="round" strokeDasharray={C}
          animate={{ strokeDashoffset: C * (1 - pct) }} transition={{ duration: .6 }} />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
        <div className="text-xs font-semibold uppercase tracking-widest text-plum-400">{c.status === "escalated" ? "missed by" : overdue ? "grace left" : "time left"}</div>
        <div className="text-4xl font-bold text-plum-800">{c.status === "escalated" ? <Countdown to={c.expected_at} /> : overdue ? <Countdown to={c.grace_ends_at} /> : <Countdown to={c.expected_at} />}</div>
        <div className="mt-1 text-xs text-plum-400">due {fmtTime(c.expected_at)}</div>
      </div>
    </div>
  );
}

function StartForm({ onStarted }) {
  const { user, toast } = useApp();
  const [contacts, setContacts] = useState([]);
  const [chosen, setChosen] = useState([]);
  const [how, setHow] = useState("in");
  const [mins, setMins] = useState(30);
  const [at, setAt] = useState(() => { const d = new Date(Date.now() + 45 * 60000); return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; });
  const [label, setLabel] = useState("Reach home safely");
  const [reminder, setReminder] = useState(user.checkin_default_reminder_min ?? 5);
  const [grace, setGrace] = useState(user.checkin_default_grace_min ?? 5);
  const [share, setShare] = useState(true);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { api("/contacts").then((c) => { setContacts(c); setChosen(c.filter((x) => x.notify_on_checkin).map((x) => x.id)); }).catch((e) => setErr(`Could not load contacts: ${e.message}`)); }, []);

  const submit = async (e) => {
    e.preventDefault(); setErr("");
    let body = { label, reminder_min_before: +reminder, grace_min: +grace, contact_ids: chosen, share_location: share };
    if (how === "in") body.expected_in_min = +mins;
    else {
      const [h, m] = at.split(":").map(Number); const d = new Date(); d.setHours(h, m, 0, 0);
      if (d.getTime() < Date.now()) d.setDate(d.getDate() + 1);
      body.expected_at = d.toISOString();
    }
    setBusy(true);
    try { const c = await api("/checkins/start", { method: "POST", body }); toast(`Check-in set for ${fmtTime(c.expected_at)}.`, "ok"); onStarted(c); }
    catch (ex) { setErr(ex.message); }
    setBusy(false);
  };

  return (
    <form onSubmit={submit} className="card space-y-4">
      <div className="card-title"><Plus size={18} className="text-lavender-500" />New check-in</div>
      <Field label="What is it for?"><input className="input" value={label} onChange={(e) => setLabel(e.target.value)} maxLength={120} /></Field>
      <div>
        <span className="label">Expected arrival</span>
        <Seg value={how} onChange={setHow} options={[["in", "In…"], ["at", "At time"]]} />
        <div className="mt-2">
          {how === "in" ? (
            <div className="flex flex-wrap gap-2">
              {[10, 15, 30, 45, 60, 90, 120].map((m) => <button type="button" key={m} onClick={() => setMins(m)} className={`rounded-xl px-3 py-1.5 text-xs font-semibold ${mins === m ? "bg-lavender-500 text-white" : "bg-lavender-50 text-plum-500"}`}>{m < 60 ? `${m} min` : `${m / 60} h`}</button>)}
              <input type="number" min={1} max={1440} className="input w-24 py-1.5" value={mins} onChange={(e) => setMins(e.target.value)} aria-label="Minutes" />
            </div>
          ) : <input type="time" className="input w-40" value={at} onChange={(e) => setAt(e.target.value)} aria-label="Arrival time" />}
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Reminder before"><select className="select" value={reminder} onChange={(e) => setReminder(e.target.value)}>{[0, 2, 5, 10, 15].map((m) => <option key={m} value={m}>{m ? `${m} min` : "No reminder"}</option>)}</select></Field>
        <Field label="Grace period"><select className="select" value={grace} onChange={(e) => setGrace(e.target.value)}>{[1, 2, 5, 10, 15, 30].map((m) => <option key={m} value={m}>{m} min</option>)}</select></Field>
      </div>
      <div><span className="label">Notify if I don't respond</span><ContactPicker contacts={contacts} value={chosen} onChange={setChosen} /></div>
      <Toggle on={share} onChange={setShare} label="Include my latest location and its time" hint={user.share_location_in_alerts ? `Shared ${user.share_precision === "approximate" ? "approximately (~100 m)" : "exactly"}` : "Location in alerts is turned off in Settings – it won't be included"} />
      <ErrorNote>{err}</ErrorNote>
      <button className="btn-primary btn-lg w-full" disabled={busy}><TimerReset size={18} />{busy ? "Starting…" : "Start check-in timer"}</button>
      <p className="text-[11px] text-plum-400">The timer runs on the server – it keeps working if you close the app or lose signal.</p>
    </form>
  );
}

export default function Checkin() {
  const { toast } = useApp();
  const { refreshStatus } = useSafety();
  const [active, setActive] = useState(undefined);
  const [hist, setHist] = useState([]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [cancelOpen, setCancelOpen] = useState(false);
  const load = useCallback(async () => {
    try { const [a, h] = await Promise.all([api("/checkins/active"), api("/checkins")]); setActive(a); setHist(h); setErr(""); }
    catch (e) { setErr(e.message); setActive((x) => x ?? null); }
  }, []);
  useEffect(() => { load(); const t = setInterval(load, 10000); return () => clearInterval(t); }, [load]);

  const act = async (path, body, msg) => {
    setBusy(true);
    try { const r = await api(`/checkins/${active.id}/${path}`, { method: "POST", body }); toast(r.all_clear_sent ? `${msg} All-clear: ${r.all_clear_text}.` : msg, "ok"); await load(); refreshStatus(); }
    catch (e) { toast(e.message, "danger"); }
    setBusy(false); setCancelOpen(false);
  };

  return (
    <div>
      <PageHeader icon={TimerReset} art="checkin" tone="blush" eyebrow="Someone always knows" tips={TIPS.checkin} title="Smart Check-in Timer" subtitle="If you don't confirm you're safe, your trusted contacts are alerted automatically" />
      <ErrorNote onRetry={load}>{err}</ErrorNote>
      {active === undefined ? <Loading /> : (
        <div className="grid gap-5 lg:grid-cols-[1fr_1fr]">
          {active ? (
            <div className="card-tint space-y-4">
              <div className="flex items-center justify-between"><div className="card-title">{active.label}</div><span className={STATUS[active.status][0]}>{STATUS[active.status][1]}</span></div>
              <Ring c={active} />
              {active.status === "overdue" && <Note tone="amber" icon={Hourglass}>Your check-in is overdue. Confirm within the grace period or your contacts will be notified.</Note>}
              {active.status === "escalated" && <Note tone="blush" icon={BellRing}>Contacts were notified that you missed this check-in. Confirm you're safe to send them an all-clear.</Note>}
              <button className="btn-success btn-lg w-full" onClick={() => act("confirm", undefined, "Marked safe.")} disabled={busy}><CircleCheck size={20} />I'm Safe</button>
              <div className="grid grid-cols-3 gap-2">
                {[10, 15, 30].map((m) => <button key={m} className="btn-soft" disabled={busy || active.status === "escalated"} onClick={() => act("extend", { minutes: m }, `Extended by ${m} min.`)}>+{m} min</button>)}
              </div>
              <button className="btn-ghost w-full" onClick={() => setCancelOpen(true)} disabled={busy}><X size={15} />Cancel check-in</button>
              <div className="divider" />
              <div className="space-y-1 text-xs text-plum-500">
                <div className="flex justify-between"><span>Reminder</span><b>{active.reminder_min_before ? `${fmtTime(active.reminder_at)}${active.reminder_sent_at ? " · sent" : ""}` : "off"}</b></div>
                <div className="flex justify-between"><span>Grace period ends</span><b>{fmtTime(active.grace_ends_at)}</b></div>
                <div className="flex justify-between"><span>Location in alert</span><b>{active.share_location ? "yes" : "no"}</b></div>
                <div className="flex justify-between"><span>Extended</span><b>{active.extended_count}×</b></div>
              </div>
              {active.notifications.length > 0 && <><div className="label">Notifications</div><DeliveryList items={active.notifications} /></>}
            </div>
          ) : <StartForm onStarted={(c) => { setActive(c); load(); refreshStatus(); }} />}

          <div className="space-y-5">
            <div className="card">
              <div className="card-title mb-3"><Clock size={18} className="text-lavender-500" />How it works</div>
              <ol className="space-y-2.5 text-sm text-plum-600">
                {["You set when you expect to arrive.", "A reminder arrives shortly before.", "At the time, we ask: are you safe?", "Tap \"I'm Safe\" – or extend if you're running late.", "No answer? The grace period starts.", "Then your selected contacts are notified, with your latest location and its time if you allow it."].map((t, i) => (
                  <li key={t} className="flex gap-3"><span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-lavender-100 text-xs font-bold text-lavender-700">{i + 1}</span>{t}</li>
                ))}
              </ol>
            </div>
            <div className="card">
              <div className="card-title mb-3"><Users size={18} className="text-lavender-500" />Recent check-ins</div>
              {hist.length === 0 ? <Empty art="checkin" title="No check-ins yet" text="Your timers will appear here." /> : (
                <ul className="divide-y divide-lavender-50">
                  {hist.slice(0, 10).map((c) => (
                    <li key={c.id} className="flex items-center justify-between gap-2 py-2.5 text-sm">
                      <div className="min-w-0"><div className="truncate font-medium">{c.label}</div><div className="text-xs text-plum-400">{fmtDateTime(c.created_at)} · due {fmtTime(c.expected_at)}</div></div>
                      <span className={STATUS[c.status][0]}>{c.status}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      )}
      <Modal open={cancelOpen} onClose={() => setCancelOpen(false)} title="Cancel this check-in?">
        <p className="text-sm text-plum-600">Nobody will be alerted for it.{active?.status === "escalated" ? " Contacts who were already notified will get an update." : ""}</p>
        <div className="mt-5 flex gap-2"><button className="btn-danger grow" onClick={() => act("cancel", undefined, "Check-in cancelled.")}>Cancel check-in</button><button className="btn-outline" onClick={() => setCancelOpen(false)}>Keep it</button></div>
      </Modal>
    </div>
  );
}
