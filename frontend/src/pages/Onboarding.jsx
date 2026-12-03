import { AnimatePresence, motion } from "framer-motion";
import { Bell, Check, HeartHandshake, MapPin, Sparkles, Users } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { enablePush } from "../push.js";
import { useApp } from "../App.jsx";
import ContactForm from "../components/ContactForm.jsx";
import { HeroIllustration } from "./Login.jsx";
import { Brand, Note } from "../components/ui.jsx";

const STEPS = [["welcome", Sparkles, "Welcome"], ["contacts", Users, "Trusted contacts"], ["location", MapPin, "Location"], ["notifications", Bell, "Notifications"], ["done", Check, "Ready"]];

export default function Onboarding() {
  const { user, refreshUser, geo, toast } = useApp();
  const nav = useNavigate();
  const [i, setI] = useState(0);
  const [contacts, setContacts] = useState([]);
  const [notifPerm, setNotifPerm] = useState(typeof Notification !== "undefined" ? Notification.permission : "unsupported");
  const step = STEPS[i][0];

  useEffect(() => { api("/contacts").then(setContacts).catch(() => {}); }, []);

  const save = async (body) => {
    try { await api("/me/settings", { method: "PATCH", body }); await refreshUser(); return true; }
    catch (e) { toast(`Could not save: ${e.message}`, "danger"); return false; }
  };
  const allowLocation = async () => {
    const ok = await geo.request();
    if (!(await save({ location_consent: ok }))) return;
    toast(ok ? "Location enabled – used for risk checks, journeys and SOS." : "Location was blocked by the browser. You can enable it later in Settings.", ok ? "ok" : "warn");
    if (ok) setI(3);
  };
  const allowNotifications = async () => {
    let p = notifPerm;
    if (typeof Notification !== "undefined") p = await Notification.requestPermission();
    setNotifPerm(p);
    if (!(await save({ notifications_consent: p === "granted" }))) return;
    if (p === "granted") enablePush().catch(() => {});
    if (p === "granted") setI(4);
  };
  const finish = async () => {
    if (await save({ onboarding_done: true })) nav("/", { replace: true });
  };

  return (
    <div className="min-h-screen bg-aura-gradient px-4 py-8">
      <div className="mx-auto max-w-2xl">
        <div className="mb-6 flex items-center justify-between"><Brand /><button className="btn-ghost btn-sm" onClick={finish}>Skip setup</button></div>
        <div className="mb-6 flex items-center gap-2">
          {STEPS.map(([k, Icon, l], n) => (
            <div key={k} className="flex grow items-center gap-2">
              <div className={`grid h-9 w-9 shrink-0 place-items-center rounded-full transition ${n <= i ? "bg-gradient-to-br from-lavender-500 to-blush-400 text-white shadow-glow" : "bg-white text-plum-300"}`}><Icon size={16} /></div>
              {n < STEPS.length - 1 && <div className={`h-1 grow rounded-full ${n < i ? "bg-lavender-400" : "bg-white"}`} />}
            </div>
          ))}
        </div>
        <AnimatePresence mode="wait">
          <motion.div key={step} initial={{ opacity: 0, x: 20 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -20 }} className="rounded-4xl bg-white/90 p-7 shadow-glow">
            {step === "welcome" && (
              <div className="grid items-center gap-6 sm:grid-cols-[1fr_auto]">
                <div>
                  <h1 className="font-display text-3xl font-semibold">Hi {user?.name?.split(" ")[0]}, welcome to <span className="font-brand wordmark text-5xl font-normal"><span className="wordmark-cap">A</span>ura-Shield</span></h1>
                  <p className="mt-3 text-plum-500">Three quick steps make sure help can reach you: add someone you trust, allow location, and allow notifications. You stay in control of every one.</p>
                  <button className="btn-primary btn-lg mt-6" onClick={() => setI(1)}>Let's begin</button>
                </div>
                <HeroIllustration className="mx-auto h-56 w-56" />
              </div>
            )}
            {step === "contacts" && (
              <div>
                <h2 className="card-title text-2xl"><HeartHandshake className="text-blush-500" />Who should we alert?</h2>
                <p className="mb-5 mt-1 text-sm text-plum-500">Trusted contacts receive your SOS, missed check-ins and Follow-Me links.</p>
                {contacts.length > 0 && (
                  <div className="mb-4 flex flex-wrap gap-2">{contacts.map((c) => <span key={c.id} className="chip"><Check size={12} />{c.name}</span>)}</div>
                )}
                <ContactForm compact onSaved={(c) => { setContacts((x) => [...x, c]); toast(`${c.name} added`, "ok"); }} />
                <div className="mt-6 flex justify-between"><button className="btn-ghost" onClick={() => setI(0)}>Back</button>
                  <button className="btn-primary" onClick={() => setI(2)}>{contacts.length ? "Continue" : "Skip for now"}</button></div>
              </div>
            )}
            {step === "location" && (
              <div>
                <h2 className="card-title text-2xl"><MapPin className="text-lavender-500" />Allow location</h2>
                <p className="mt-1 text-sm text-plum-500">Used to assess risk where you are, track journeys you start, and include your position in an SOS. It is never shared unless you start a journey, a check-in escalates or you press SOS.</p>
                <div className="mt-5 space-y-3">
                  {geo.perm === "denied" && <Note tone="amber">Your browser is blocking location for this site. Enable it in the browser's site settings, then try again.</Note>}
                  {user?.location_consent ? <Note tone="green" icon={Check}>Location is enabled{geo.gps ? ` (±${Math.round(geo.gps.accuracy)} m)` : ""}.</Note>
                    : <button className="btn-primary btn-lg w-full" onClick={allowLocation}><MapPin size={18} />Allow location access</button>}
                </div>
                <div className="mt-6 flex justify-between"><button className="btn-ghost" onClick={() => setI(1)}>Back</button><button className="btn-outline" onClick={() => setI(3)}>{user?.location_consent ? "Continue" : "Not now"}</button></div>
              </div>
            )}
            {step === "notifications" && (
              <div>
                <h2 className="card-title text-2xl"><Bell className="text-lavender-500" />Allow notifications</h2>
                <p className="mt-1 text-sm text-plum-500">So check-in reminders and high-risk area alerts reach you even when the app is in the background.</p>
                <div className="mt-5">
                  {notifPerm === "unsupported" && <Note tone="amber">This browser does not support notifications. Alerts will appear inside the app.</Note>}
                  {notifPerm === "denied" && <Note tone="amber">Notifications are blocked in your browser settings. Alerts will still appear inside the app.</Note>}
                  {notifPerm === "granted" && user?.notifications_consent ? <Note tone="green" icon={Check}>Notifications are enabled.</Note>
                    : notifPerm !== "unsupported" && notifPerm !== "denied" && <button className="btn-primary btn-lg w-full" onClick={allowNotifications}><Bell size={18} />Allow notifications</button>}
                </div>
                <div className="mt-6 flex justify-between"><button className="btn-ghost" onClick={() => setI(2)}>Back</button><button className="btn-outline" onClick={() => setI(4)}>Continue</button></div>
              </div>
            )}
            {step === "done" && (
              <div className="text-center">
                <div className="mx-auto grid h-16 w-16 place-items-center rounded-full bg-gradient-to-br from-lavender-500 to-blush-400 text-white shadow-glow"><Check size={30} /></div>
                <h2 className="mt-4 font-display text-3xl font-semibold">You're all set</h2>
                <p className="mx-auto mt-2 max-w-sm text-sm text-plum-500">{contacts.length} trusted contact(s) · location {user?.location_consent ? "on" : "off"} · notifications {user?.notifications_consent ? "on" : "off"}. You can change any of this in Settings.</p>
                <button className="btn-primary btn-lg mt-6" onClick={finish}>Go to my dashboard</button>
              </div>
            )}
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  );
}
