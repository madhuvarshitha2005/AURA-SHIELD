import { AnimatePresence, motion } from "framer-motion";
import { MessageSquareText, Phone, PhoneCall, PhoneOff, Volume2, VolumeX } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useApp } from "../App.jsx";
import { Modal } from "./ui.jsx";
import { cachedSosContacts, smsLink, sosText, startRingtone, startSiren } from "../safetytools.js";

/* ------------------------------------------------------------------ siren */
export function SirenButton({ className = "" }) {
  const [on, setOn] = useState(false);
  const stop = useRef(null);
  useEffect(() => () => stop.current?.(), []);
  const toggle = () => {
    if (on) { stop.current?.(); stop.current = null; setOn(false); }
    else { stop.current = startSiren(); setOn(true); }
  };
  return (
    <>
      <button type="button" onClick={toggle} aria-pressed={on}
        className={`${on ? "btn-danger animate-pulse" : "btn-outline"} ${className}`}>
        {on ? <VolumeX size={16} /> : <Volume2 size={16} />}{on ? "Stop siren" : "Loud siren"}
      </button>
      {on && <div aria-hidden className="pointer-events-none fixed inset-0 z-[1400] animate-[sirenflash_0.6s_steps(2)_infinite] bg-blush-600/25" />}
    </>
  );
}

/* ------------------------------------------------------------------ offline SMS fallback */
export function OfflineSmsPanel() {
  const { user, geo } = useApp();
  const contacts = cachedSosContacts();
  const text = sosText(user?.name, geo.loc);
  if (!contacts.length) {
    return <p className="text-xs text-plum-500">No SOS contacts with a phone number are saved on this device yet – call 112.</p>;
  }
  return (
    <div className="space-y-2">
      <a className="btn-primary w-full" href={smsLink(contacts.map((c) => c.phone), text)}>
        <MessageSquareText size={16} />Text all {contacts.length} SOS contact(s) from my phone
      </a>
      <div className="flex flex-wrap gap-1.5">
        {contacts.map((c) => <a key={c.phone} className="btn-ghost btn-sm" href={smsLink([c.phone], text)}>SMS {c.name}</a>)}
      </div>
      <p className="text-[11px] text-plum-400">Uses your phone's own SMS app and mobile network – works without internet. You still have to press send.</p>
    </div>
  );
}

/* ------------------------------------------------------------------ fake incoming call */
export function FakeCallSetup({ onStart }) {
  const [name, setName] = useState(() => { try { return localStorage.getItem("aura_fake_caller") || "Mom"; } catch { return "Mom"; } });
  const [delay, setDelay] = useState(10);
  const go = () => { try { localStorage.setItem("aura_fake_caller", name); } catch { /* ignore */ } onStart({ name: name || "Mom", delay }); };
  return (
    <div className="space-y-3">
      <p className="text-sm text-plum-500">A realistic incoming call to give you a reason to leave an uncomfortable situation. Nothing is sent anywhere.</p>
      <label className="block"><span className="label">Caller name</span>
        <input className="input" value={name} maxLength={30} onChange={(e) => setName(e.target.value)} /></label>
      <div><span className="label">Ring in</span>
        <div className="flex flex-wrap gap-1.5">{[[0, "Now"], [10, "10 s"], [30, "30 s"], [60, "1 min"], [300, "5 min"]].map(([s, l]) =>
          <button key={s} type="button" onClick={() => setDelay(s)} className={delay === s ? "chip" : "chip-gray"}>{l}</button>)}</div></div>
      <button className="btn-primary w-full" onClick={go}><PhoneCall size={16} />Schedule fake call</button>
    </div>
  );
}

export function FakeCallOverlay({ call, onEnd }) {
  const [phase, setPhase] = useState("waiting");      // waiting | ringing | talking
  const [secs, setSecs] = useState(0);
  const stopRing = useRef(null);
  useEffect(() => {
    if (!call) return;
    setPhase("waiting"); setSecs(0);
    const t = setTimeout(() => { setPhase("ringing"); stopRing.current = startRingtone(); }, call.delay * 1000);
    return () => { clearTimeout(t); stopRing.current?.(); };
  }, [call]);
  useEffect(() => {
    if (phase !== "talking") return;
    const t = setInterval(() => setSecs((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [phase]);
  if (!call || phase === "waiting") return null;
  const end = () => { stopRing.current?.(); onEnd(); };
  return (
    <AnimatePresence>
      <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} role="dialog" aria-label="Incoming call"
        className="fixed inset-0 z-[2000] flex flex-col items-center justify-between bg-gradient-to-b from-slate-800 via-slate-900 to-black px-6 py-16 text-white">
        <div className="text-center">
          <div className="text-sm uppercase tracking-widest text-white/60">{phase === "ringing" ? "Incoming call" : "On call"}</div>
          <div className="mt-6 grid h-28 w-28 place-items-center rounded-full bg-white/10 text-5xl font-semibold mx-auto">{call.name.slice(0, 1).toUpperCase()}</div>
          <div className="mt-5 text-3xl font-semibold">{call.name}</div>
          <div className="mt-1 text-white/60">{phase === "ringing" ? "mobile" : `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`}</div>
        </div>
        {phase === "ringing" ? (
          <div className="flex w-full max-w-xs justify-between">
            <button onClick={end} aria-label="Decline" className="grid h-16 w-16 place-items-center rounded-full bg-rose-600"><PhoneOff /></button>
            <button onClick={() => { stopRing.current?.(); setPhase("talking"); }} aria-label="Accept"
              className="grid h-16 w-16 place-items-center rounded-full bg-emerald-500 ring-8 ring-emerald-400/30 animate-pulse"><Phone /></button>
          </div>
        ) : (
          <button onClick={end} aria-label="End call" className="grid h-16 w-16 place-items-center rounded-full bg-rose-600"><PhoneOff /></button>
        )}
      </motion.div>
    </AnimatePresence>
  );
}

/* ------------------------------------------------------------------ quick tools card */
export function QuickTools({ startFakeCall }) {
  const [fake, setFake] = useState(false);
  const [sms, setSms] = useState(false);
  return (
    <div className="card space-y-3">
      <div className="card-title"><PhoneCall size={18} className="text-lavender-500" />Quick safety tools</div>
      <div className="grid gap-2 sm:grid-cols-3">
        <button className="btn-soft" onClick={() => setFake(true)}><PhoneCall size={16} />Fake call</button>
        <SirenButton className="w-full" />
        <button className="btn-soft" onClick={() => setSms(true)}><MessageSquareText size={16} />SMS from my phone</button>
      </div>
      <p className="text-[11px] text-plum-400">Fake call and siren work offline. "SMS from my phone" texts your SOS contacts through your own mobile network.</p>
      <Modal open={fake} onClose={() => setFake(false)} title="Fake incoming call">
        <FakeCallSetup onStart={(c) => { setFake(false); startFakeCall(c); }} />
      </Modal>
      <Modal open={sms} onClose={() => setSms(false)} title="Text my SOS contacts">
        <OfflineSmsPanel />
      </Modal>
    </div>
  );
}
