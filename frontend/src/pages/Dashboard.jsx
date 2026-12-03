import { motion } from "framer-motion";
import {
  ArrowRight, BrainCircuit, Moon, Building2, Clock, Hospital, Map as MapIcon, MapPin, MessageCircleHeart, Phone, RefreshCw,
  Route, Share2, ShieldCheck, Siren, Sparkles, TimerReset, TriangleAlert, UserPlus, Users,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, fmtDateTime, fmtTime, LEVEL_COLORS, timeAgo } from "../api";
import { useApp } from "../App.jsx";
import { Butterfly } from "../components/Illustrations.jsx";
import AnimatedButterflies from "../components/AnimatedButterflies.jsx";
import heroSmall from "../assets/aura-women-720.webp";
import { TIPS } from "../tips.js";
import { LocationPrompt, ManualPicker } from "../components/LocationTools.jsx";
import { useSafety } from "../components/Shell.jsx";
import { QuickTools } from "../components/SafetyTools.jsx";
import { Countdown, Empty, ErrorNote, Loading, Note, ProbBar, RiskBadge, RiskGauge, SafetyTip, Spinner } from "../components/ui.jsx";

const CAT_ICON = { journey: Route, sharing: Share2, checkin_completed: TimerReset, checkin_missed: TimerReset, sos: Siren, notification: Phone, deviation: TriangleAlert, risk_alert: TriangleAlert, assessment: MapIcon, report: TriangleAlert };

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

function QuickAction({ to, onClick, icon: Icon, title, text, tone }) {
  const cls = "group card flex items-center gap-3 p-4 transition hover:-translate-y-0.5 hover:shadow-glow";
  const inner = (
    <>
      <div className={`grid h-12 w-12 shrink-0 place-items-center rounded-2xl ${tone}`}><Icon size={22} /></div>
      <div className="min-w-0 grow text-left"><div className="font-semibold text-plum-800">{title}</div><div className="truncate text-xs text-plum-400">{text}</div></div>
      <ArrowRight size={16} className="text-plum-300 transition group-hover:translate-x-0.5 group-hover:text-lavender-500" />
    </>
  );
  return to ? <Link to={to} className={cls}>{inner}</Link> : <button onClick={onClick} className={cls}>{inner}</button>;
}

function StatusPill({ ok, on, off, neutral }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ring-1 ${ok ? "bg-white text-plum-700 ring-lavender-100" : neutral ? "bg-white/60 text-plum-500 ring-lavender-100" : "bg-blush-50 text-blush-700 ring-blush-200"}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${ok ? "bg-emerald-400" : neutral ? "bg-lavender-300" : "bg-blush-500"}`} />{ok ? on : off}
    </span>
  );
}

/** Personalized insights - every line is derived from the user's own live data. */
function Insights({ d }) {
  const items = [];
  const f = d.forecast || [];
  const worst = f.reduce((a, x) => (x.score != null && (a == null || x.score > a.score) ? x : a), null);
  const nowLv = d.risk?.prediction?.level;
  if (nowLv && worst && worst.level && worst.score > (d.risk.prediction.score || 0) + 5)
    items.push([Moon, "lavender", `Risk here rises to ${worst.level} in the ${worst.time_bucket}`, `From ${fmtTime(worst.starts_at)} the predicted score is ${Math.round(worst.score)} (now ${Math.round(d.risk.prediction.score)}). Plan a cab or a monitored journey.`]);
  else if (nowLv === "High" || nowLv === "Critical")
    items.push([TriangleAlert, "blush", `You're in a predicted ${nowLv} area`, "Share your live location or start a check-in before moving on."]);
  else if (nowLv)
    items.push([ShieldCheck, "green", `Predicted risk around you is ${nowLv}`, "Still stay aware – predictions are estimates, not live events."]);
  if (d.contacts.length === 0) items.push([UserPlus, "blush", "Nobody can be alerted yet", "Add a trusted contact so SOS and missed check-ins reach someone."]);
  else if (d.contacts.length === 1) items.push([Users, "lavender", "Add a backup contact", `Only ${d.contacts[0].name} receives your alerts. A second person helps if they're unavailable.`]);
  if (!d.sharing.location_consent) items.push([MapPin, "cream", "Location is off", "Turn it on in Settings so an SOS can include where you are."]);
  if (!d.notification_providers.sms && !d.notification_providers.email) items.push([Phone, "cream", "Alerts aren't being delivered", "No SMS/e-mail provider is configured on the server – alerts are recorded only."]);
  const used = d.counts.journeys_7d + d.counts.checkins_7d;
  items.push(used ? [Sparkles, "green", `${used} safety session${used > 1 ? "s" : ""} this week`, `${d.counts.journeys_7d} journey(s) and ${d.counts.checkins_7d} check-in(s) – keep it up.`]
    : [Sparkles, "lavender", "Try a check-in on your next trip", "It quietly alerts your contacts only if you don't arrive."]);
  const tone = { lavender: "bg-lavender-100 text-lavender-700", blush: "bg-blush-100 text-blush-600", green: "bg-emerald-50 text-emerald-700", cream: "bg-cream-200 text-plum-600" };
  return (
    <section className="card relative overflow-hidden">
      <Butterfly size={30} color="#fdb3c7" className="pointer-events-none absolute right-5 top-4 opacity-80" />
      <div className="card-title mb-3"><Sparkles size={18} className="text-blush-500" />Personalized safety insights</div>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {items.slice(0, 4).map(([Icon, t, title, text]) => (
          <div key={title} className="flex gap-3 rounded-2xl bg-gradient-to-br from-white to-lavender-50/60 p-3.5 ring-1 ring-lavender-100">
            <div className={`grid h-9 w-9 shrink-0 place-items-center rounded-xl ${tone[t]}`}><Icon size={17} /></div>
            <div className="min-w-0"><div className="text-sm font-semibold text-plum-800">{title}</div><div className="mt-0.5 text-xs leading-relaxed text-plum-500">{text}</div></div>
          </div>
        ))}
      </div>
    </section>
  );
}

export default function Dashboard() {
  const { user, geo } = useApp();
  const safety = useSafety();
  const { openSOS } = safety;
  const nav = useNavigate();
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [picker, setPicker] = useState(false);
  const loc = geo.loc;

  const load = useCallback(async () => {
    setBusy(true);
    try { setD(await api("/dashboard", { params: loc ? { lat: loc.lat, lon: loc.lon } : {} })); setErr(""); }
    catch (e) { setErr(e.message); }
    setBusy(false);
  }, [loc?.lat, loc?.lon]); // eslint-disable-line
  // poll faster while a city's risk data is being prepared (first use of Hyderabad takes ~2 min)
  const preparing = d?.risk?.status === "city_preparing";
  useEffect(() => { load(); const t = setInterval(load, preparing ? 8000 : 20000); return () => clearInterval(t); }, [load, preparing]);

  if (!d && !err) return <Loading text="Loading your safety dashboard…" />;
  if (!d) return <ErrorNote onRetry={load}>{err}</ErrorNote>;

  const r = d.risk, p = r?.prediction;
  return (
    <div className="space-y-6">
      {/* welcome hero - light, mature, uses the brand illustration */}
      <motion.section initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
        className="relative overflow-hidden rounded-[2rem] border border-white shadow-soft"
        style={{ background: "radial-gradient(70% 90% at 15% 10%, #fbe3f1 0%, transparent 60%), radial-gradient(60% 80% at 85% 80%, #eadcff 0%, transparent 65%), linear-gradient(120deg, #fdf2f8 0%, #f5e8ff 100%)" }}>
        <div className="relative grid items-center md:grid-cols-[1fr_minmax(0,300px)] lg:grid-cols-[1fr_minmax(0,340px)]">
          <div className="p-6 sm:p-8">
            <p className="text-[11px] font-bold uppercase tracking-[.3em] text-lavender-500">{greeting()}</p>
            <h1 className="mt-1 font-display text-3xl font-semibold text-plum-800 sm:text-[40px]">{d.user.first_name}</h1>
            <p className="mt-1 text-sm text-plum-500">Here is your safety picture right now · updated {fmtTime(d.local_time)}</p>
            <div className="mt-4 flex flex-wrap gap-2">
              <StatusPill ok={d.sharing.location_consent} on={geo.area?.label ? `You're in ${geo.area.label}` : "Location on"} off="Location off" />
              <StatusPill ok={d.contacts.length > 0} on={`${d.contacts.length} trusted contact${d.contacts.length === 1 ? "" : "s"}`} off="No contacts yet" />
              <StatusPill ok={!!(d.journey || d.checkin)} on={d.journey ? "Journey shared live" : "Check-in running"} off="No active session" neutral />
            </div>
            <SafetyTip tips={TIPS.dashboard} />
          </div>
          <div className="relative hidden h-full min-h-[240px] md:block">
            <img src={heroSmall} alt="" aria-hidden="true" className="absolute inset-0 h-full w-full object-cover object-[50%_28%]"
              style={{ maskImage: "linear-gradient(to right, transparent 0, #000 30%), linear-gradient(to bottom, #000 70%, transparent 100%)", WebkitMaskImage: "linear-gradient(to right, transparent 0, #000 30%)" }} />
            <AnimatedButterflies preset="hero" />
          </div>
        </div>
        <button className="absolute right-4 top-4 inline-flex items-center gap-1.5 rounded-xl bg-white/80 px-3 py-1.5 text-xs font-semibold text-plum-600 shadow-sm ring-1 ring-lavender-100 hover:bg-white" onClick={load} disabled={busy}>
          {busy ? <Spinner size={13} /> : <RefreshCw size={13} />}Refresh</button>
      </motion.section>
      <ErrorNote onRetry={load}>{err && `Live update failed: ${err}`}</ErrorNote>

      <div className="grid gap-5 lg:grid-cols-3">
        {/* current safety status */}
        <motion.section initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="card-tint relative overflow-hidden lg:col-span-2">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="card-title"><ShieldCheck size={19} className="text-lavender-500" />Current location safety</div>
            {d.location && <span className={d.location.source === "device" && loc?.source === "gps" ? "chip-green" : "chip-amber"}><MapPin size={11} />{loc?.source === "manual" ? "Manual location" : loc?.source === "gps" ? `GPS ±${Math.round(loc.accuracy || 0)} m` : d.location.source}</span>}
          </div>
          {loc && (
            <div className="mt-2 flex items-start gap-2 text-sm text-plum-600" data-testid="current-area">
              <MapPin size={15} className="mt-0.5 shrink-0 text-lavender-500" />
              <span>{geo.area ? <><b className="text-plum-800">{geo.area.label}</b>{(geo.area.road || geo.area.state) && <span className="text-plum-400"> · {[geo.area.road, geo.area.state].filter(Boolean).join(", ")}</span>}</>
                : <span className="text-plum-400">Finding your area name…</span>}
                <span className="block text-[11px] text-plum-400">{loc.lat.toFixed(5)}, {loc.lon.toFixed(5)}{loc.source === "gps" && loc.accuracy ? ` · accurate to ±${Math.round(loc.accuracy)} m` : ""}
                  {loc.source === "gps" && loc.accuracy > 50 ? " – on a laptop this comes from Wi-Fi; a phone's GPS is usually 5–15 m" : ""}</span></span>
            </div>
          )}
          {!d.location ? <div className="mt-3"><LocationPrompt compact /></div>
            : r?.status === "city_preparing" ? (
              <div className="mt-4"><Note tone="lavender" icon={Spinner}>{r.message}</Note>
                <p className="mt-1 text-[11px] text-plum-400">This page refreshes automatically. Your location, SOS, journeys and check-ins already work.</p></div>
            ) : r?.status !== "ok" ? (
              <div className="mt-4"><Note tone="amber" icon={TriangleAlert}><b>Insufficient Data.</b> {r?.message}</Note>
                <button className="btn-ghost btn-sm mt-2" onClick={() => setPicker(true)}>Choose another location</button></div>
            ) : (
              <div className="mt-4 grid gap-5 sm:grid-cols-[auto_1fr]">
                <div className="flex flex-col items-center">
                  <RiskGauge score={p.score} level={p.level} />
                  <RiskBadge level={p.level} size="lg" />
                  <div className="mt-2 text-center text-[11px] text-plum-400">{r.time_bucket} · {r.day_type}<br />assessed {fmtTime(r.assessed_at)}</div>
                </div>
                <div className="min-w-0 space-y-3">
                  <div className="grid grid-cols-2 gap-2 text-xs">
                    <div className="rounded-2xl bg-white/70 p-2.5"><div className="text-plum-400">Model confidence</div><div className="text-base font-bold text-plum-800">{Math.round(p.confidence * 100)}%</div></div>
                    <div className="rounded-2xl bg-white/70 p-2.5"><div className="text-plum-400">Data coverage</div><div className="text-base font-bold text-plum-800">{r.coverage.level}</div></div>
                  </div>
                  <ProbBar probabilities={p.probabilities} />
                  <div>
                    <div className="label">Top contributing factors</div>
                    <ul className="space-y-1.5">
                      {r.explanation.slice(0, 3).map((e) => (
                        <li key={e.feature} className="flex items-center justify-between gap-2 text-sm">
                          <span className="truncate text-plum-600">{e.label} <span className="text-plum-400">· {e.value}</span></span>
                          <span className={`shrink-0 text-xs font-semibold ${e.impact > 0 ? "text-blush-600" : "text-emerald-600"}`}>{e.impact > 0 ? "▲ raises" : "▼ lowers"}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                  {r.coverage.level !== "Good" && <p className="text-xs text-amber-700">{r.coverage.message}</p>}
                  <p className="text-[11px] text-plum-400">AI prediction for {r.city || "this city"} · model {r.model_version} · trained on {/synthetic/i.test(r.historical?.data_source || r.data_source || "") ? "SYNTHETIC demonstration incident data (not real crime records)" : "historical incident reports"} · not a guarantee of safety.</p>
                </div>
              </div>
            )}
        </motion.section>

        {/* SOS */}
        <section className="card relative flex flex-col items-center justify-center overflow-hidden text-center">
          <div className="absolute -right-10 -top-10 h-40 w-40 rounded-full bg-blush-100/60" />
          <div className="relative text-sm font-semibold text-plum-500">In danger?</div>
          <button onClick={openSOS} aria-label="Open SOS"
            className="relative my-4 grid h-36 w-36 place-items-center rounded-full bg-gradient-to-br from-blush-500 to-blush-700 text-white shadow-sos transition hover:scale-105">
            <span className="absolute inset-0 animate-pulsering rounded-full bg-blush-400/40" />
            <span className="relative"><Siren className="mx-auto mb-1" size={30} /><span className="text-2xl font-black tracking-wider">SOS</span></span>
          </button>
          <p className="relative text-xs text-plum-400">Hold to alert {d.contacts.filter((c) => c.notify_on_sos).length} trusted contact(s) with your location</p>
          <a href="tel:112" className="btn-outline btn-sm relative mt-3"><Phone size={14} />Call 112</a>
        </section>
      </div>

      {/* quick actions */}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <QuickAction to="/journey" icon={Route} title={d.journey ? "Journey in progress" : "Start Safe Journey"} text={d.journey ? `To ${d.journey.destination || "destination"}` : "Risk-aware route + Follow-Me"} tone="bg-lavender-100 text-lavender-700" />
        <QuickAction to="/checkin" icon={TimerReset} title="Smart Check-in" text={d.checkin ? `${d.checkin.status} · due ${fmtTime(d.checkin.expected_at)}` : "Alert contacts if I don't arrive"} tone="bg-blush-100 text-blush-600" />
        <QuickAction to="/assistant" icon={MessageCircleHeart} title="Ask Aura" text="AI safety assistant" tone="bg-cream-200 text-plum-600" />
        <QuickAction to="/risk" icon={MapIcon} title="Safety heatmap" text="Predicted risk by time & day" tone="bg-emerald-50 text-emerald-700" />
      </div>
      <QuickTools startFakeCall={safety.startFakeCall} />

      <div className="grid gap-5 lg:grid-cols-3">
        {/* active sessions */}
        <section className="card space-y-4">
          <div className="card-title"><Clock size={18} className="text-lavender-500" />Active safety sessions</div>
          {!d.journey && !d.checkin && !d.active_emergency && <Empty art="journey" title="Nothing running" text="Start a journey or check-in before you head out." />}
          {d.journey && (
            <div className="rounded-2xl bg-lavender-50 p-3">
              <div className="flex items-center justify-between text-sm"><b>Journey to {d.journey.destination || "destination"}</b><span className={d.journey.status === "escalated" ? "chip-blush" : "chip"}>{d.journey.status}</span></div>
              <div className="mt-2 h-2 overflow-hidden rounded-full bg-white"><div className="h-full rounded-full bg-gradient-to-r from-lavender-500 to-blush-400" style={{ width: `${d.journey.progress_pct || 0}%` }} /></div>
              <div className="mt-1.5 flex justify-between text-xs text-plum-400"><span>{Math.round(d.journey.progress_pct || 0)}% · ETA {fmtTime(d.journey.eta_at)}</span><span>check-in <Countdown to={d.journey.next_checkin_due} /></span></div>
              <button className="btn-soft btn-sm mt-2 w-full" onClick={() => nav("/journey")}>Open journey</button>
            </div>
          )}
          {d.checkin && (
            <div className={`rounded-2xl p-3 ${d.checkin.status === "active" ? "bg-blush-50" : "bg-blush-100"}`}>
              <div className="flex items-center justify-between text-sm"><b>{d.checkin.label}</b><span className="chip-blush">{d.checkin.status}</span></div>
              <div className="mt-1 text-2xl font-bold text-plum-800"><Countdown to={d.checkin.expected_at} /></div>
              <button className="btn-soft btn-sm mt-1 w-full" onClick={() => nav("/checkin")}>Manage check-in</button>
            </div>
          )}
          {d.active_emergency && !["safe_phrase", "silent"].includes(d.active_emergency.trigger) && (
            <div className="rounded-2xl bg-blush-600 p-3 text-sm text-white"><b>Emergency active</b> since {fmtTime(d.active_emergency.created_at)}<button className="btn-sm mt-2 w-full rounded-xl bg-white text-blush-700" onClick={() => nav("/sos")}>Manage</button></div>
          )}
        </section>

        {/* contacts + sharing */}
        <section className="card space-y-4">
          <div className="flex items-center justify-between"><div className="card-title"><Users size={18} className="text-lavender-500" />Trusted contacts</div><Link to="/contacts" className="text-xs font-semibold text-lavender-600">Manage</Link></div>
          {d.contacts.length === 0 ? <Empty art="contacts" title="No contacts yet" text="Alerts can't reach anyone until you add a trusted contact." action={<Link className="btn-primary btn-sm" to="/contacts">Add contact</Link>} /> : (
            <ul className="space-y-2">
              {d.contacts.slice(0, 4).map((c) => (
                <li key={c.id} className="flex items-center gap-3">
                  <div className="grid h-9 w-9 place-items-center rounded-full bg-gradient-to-br from-lavender-200 to-blush-200 text-sm font-bold text-lavender-800">{c.name[0]}</div>
                  <div className="min-w-0 grow"><div className="truncate text-sm font-semibold">{c.name}</div><div className="truncate text-xs text-plum-400">{c.relation || c.phone || c.email}</div></div>
                  {c.notify_on_sos ? <span className="chip-blush">SOS</span> : null}
                </li>
              ))}
            </ul>
          )}
          <div className="divider" />
          <div className="label">Location & sharing</div>
          <div className="space-y-1.5 text-sm">
            <div className="flex justify-between"><span className="text-plum-500">Location permission</span><b className={d.sharing.location_consent ? "text-emerald-600" : "text-plum-400"}>{d.sharing.location_consent ? "On" : "Off"}</b></div>
            <div className="flex justify-between"><span className="text-plum-500">Live journey link</span><b className={d.sharing.journey_link_active ? "text-lavender-600" : "text-plum-400"}>{d.sharing.journey_link_active ? "Sharing" : "Not sharing"}</b></div>
            <div className="flex justify-between"><span className="text-plum-500">Precision</span><b>{d.sharing.precision}</b></div>
            {!d.notification_providers.sms && !d.notification_providers.email && <p className="pt-1 text-[11px] text-amber-700">No SMS/e-mail provider is configured on the server, so alerts are recorded but not delivered.</p>}
          </div>
        </section>

        {/* nearby help */}
        <section className="card space-y-3">
          <div className="card-title"><Building2 size={18} className="text-lavender-500" />Nearby help</div>
          {!d.nearby ? <p className="text-sm text-plum-400">Turn on location to list the nearest police stations and hospitals.</p> : (
            <>
              {[...d.nearby.police.slice(0, 3), ...d.nearby.hospital.slice(0, 2)].map((x) => (
                <div key={x.id} className="flex items-center gap-3 text-sm">
                  <div className={`grid h-8 w-8 place-items-center rounded-xl ${x.type === "police" ? "bg-lavender-100 text-lavender-700" : "bg-blush-100 text-blush-600"}`}>{x.type === "police" ? <ShieldCheck size={15} /> : <Hospital size={15} />}</div>
                  <div className="min-w-0 grow"><div className="truncate font-medium">{x.name}</div><div className="text-xs text-plum-400">{x.distance_km} km</div></div>
                  {x.phone && <a href={`tel:${x.phone}`} className="btn-ghost p-1.5" aria-label={`Call ${x.name}`}><Phone size={14} /></a>}
                </div>
              ))}
              {d.nearby.police.length + d.nearby.hospital.length === 0 && <p className="text-sm text-plum-400">None found within 5 km.</p>}
              <p className="text-[10px] text-plum-400">Source: {d.nearby.source}</p>
            </>
          )}
        </section>
      </div>

      <Insights d={d} />

      <div className="grid gap-5 lg:grid-cols-2">
        {/* predictive summary */}
        <section className="card">
          <div className="flex items-center justify-between"><div className="card-title"><Sparkles size={18} className="text-lavender-500" />Predictive location intelligence</div><Link to="/risk" className="text-xs font-semibold text-lavender-600">Open heatmap</Link></div>
          {!d.forecast ? <p className="mt-3 text-sm text-plum-400">{d.location ? "Insufficient Data for a forecast at this location." : "Share a location to see how risk here changes through the day."}</p> : (
            <>
              <p className="mb-3 mt-1 text-xs text-plum-400">How predicted risk at your location changes over the next time slots.</p>
              <div className="grid grid-cols-3 gap-2">
                {d.forecast.map((f) => (
                  <div key={f.starts_at} className="rounded-2xl bg-lavender-50/70 p-3 text-center">
                    <div className="text-xs font-semibold capitalize text-plum-500">{f.time_bucket}</div>
                    <div className="text-[10px] text-plum-400">{f.day_type} · from {fmtTime(f.starts_at)}</div>
                    <div className="mx-auto my-2 h-2.5 w-2.5 rounded-full" style={{ background: f.level ? LEVEL_COLORS[f.level] : "#d2bffa" }} />
                    <RiskBadge level={f.level} score={f.score} />
                  </div>
                ))}
              </div>
              {r?.advice?.length > 0 && <ul className="mt-4 space-y-1 text-sm text-plum-600">{r.advice.slice(0, 3).map((a) => <li key={a} className="flex gap-2"><span className="text-blush-400">✿</span>{a}</li>)}</ul>}
            </>
          )}
          <div className="mt-4 grid grid-cols-3 gap-2 text-center text-xs">
            <div className="rounded-2xl bg-cream-100 p-2"><div className="text-lg font-bold text-plum-800">{d.counts.journeys_7d}</div>journeys · 7d</div>
            <div className="rounded-2xl bg-cream-100 p-2"><div className="text-lg font-bold text-plum-800">{d.counts.checkins_7d}</div>check-ins · 7d</div>
            <div className="rounded-2xl bg-cream-100 p-2"><div className="text-lg font-bold text-plum-800">{d.counts.risk_alerts_7d}</div>risk alerts · 7d</div>
          </div>
        </section>

        {/* recent activity */}
        <section className="card">
          <div className="flex items-center justify-between"><div className="card-title"><BrainCircuit size={18} className="text-lavender-500" />Recent safety activity</div><Link to="/activity" className="text-xs font-semibold text-lavender-600">View all</Link></div>
          {d.recent_activity.length === 0 ? <p className="mt-3 text-sm text-plum-400">No activity yet.</p> : (
            <ul className="mt-3 space-y-2.5">
              {d.recent_activity.map((e) => {
                const Icon = CAT_ICON[e.category] || Clock;
                return (
                  <li key={e.key} className="flex items-start gap-3">
                    <div className={`mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-xl ${e.severity >= 2 ? "bg-blush-100 text-blush-600" : "bg-lavender-50 text-lavender-600"}`}><Icon size={15} /></div>
                    <div className="min-w-0 grow"><div className="truncate text-sm font-medium text-plum-700">{e.title}</div><div className="truncate text-xs text-plum-400">{e.description}</div></div>
                    <span className="shrink-0 text-[11px] text-plum-400" title={fmtDateTime(e.at)}>{timeAgo(e.at)}</span>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>
      <ManualPicker open={picker} onClose={() => setPicker(false)} />
    </div>
  );
}
