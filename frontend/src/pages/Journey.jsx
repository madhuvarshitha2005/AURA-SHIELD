import {
  Car, CircleCheck, Clock, Copy, ExternalLink, Flag, Footprints, LocateFixed, Navigation, Play, Route as RouteIcon, Share2,
  ShieldCheck, Square, TriangleAlert, Users,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Marker, Polyline, Popup } from "react-leaflet";
import BaseMap from "../components/BaseMap.jsx";
import { TIPS } from "../tips.js";
import { api, areaName, serverNow, BUCKETS, CITY_CENTER, currentBucket, currentDayType, fmtDist, fmtDuration, fmtTime, LEVEL_COLORS, LEVELS, timeAgo } from "../api";
import { useApp } from "../App.jsx";
import ContactPicker from "../components/ContactPicker.jsx";
import { LocationPrompt, PlaceSearch } from "../components/LocationTools.jsx";
import { ClickCatcher, dotIcon, FitBounds, HeatLayer, Legend, pinIcon } from "../components/MapBits.jsx";
import { useSafety } from "../components/Shell.jsx";
import { Countdown, DeliveryList, ErrorNote, Field, Loading, Modal, Note, PageHeader, RiskBadge, Seg, Spinner } from "../components/ui.jsx";

/* ================================================================== planner */
function Planner({ onStarted }) {
  const { geo, toast, user } = useApp();
  const [origin, setOrigin] = useState(null);
  const [dest, setDest] = useState(null);
  const [mode, setMode] = useState("walk");
  const [bucket, setBucket] = useState(currentBucket());
  const [dayType, setDayType] = useState(currentDayType());
  const [plan, setPlan] = useState(null);
  const [selId, setSelId] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [heat, setHeat] = useState(null);
  const [contacts, setContacts] = useState([]);
  const [chosen, setChosen] = useState([]);
  const [interval, setIntervalMin] = useState(10);
  const [threshold, setThreshold] = useState(250);
  const [expiry, setExpiry] = useState(user.share_default_expiry_min || 120);
  const [starting, setStarting] = useState(false);

  // "My location" follows the live GPS fix (and its area name) until another start point is chosen
  const myLoc = () => geo.loc && { lat: geo.loc.lat, lon: geo.loc.lon, mine: true,
    name: `My location · ${geo.area?.label || (geo.loc.source === "gps" ? "GPS" : "manual")}` };
  useEffect(() => {
    if (geo.loc && (!origin || origin.mine)) {
      const m = myLoc();
      if (!origin || origin.name !== m.name || Math.hypot((origin.lat - m.lat) * 111000, (origin.lon - m.lon) * 108000) > 15) setOrigin(m);
    }
  }, [geo.loc?.lat, geo.loc?.lon, geo.area?.label]); // eslint-disable-line
  const heatAt = origin || geo.loc;
  const heatCity = heatAt ? `${heatAt.lat.toFixed(1)},${heatAt.lon.toFixed(1)}` : "";
  useEffect(() => {
    api("/risk/heatmap", { params: { time_bucket: bucket, day_type: dayType, ...(heatAt ? { lat: heatAt.lat, lon: heatAt.lon } : {}) } })
      .then(setHeat).catch(() => setHeat(null));
  }, [bucket, dayType, heatCity]); // eslint-disable-line
  useEffect(() => { api("/contacts").then((c) => { setContacts(c); setChosen(c.filter((x) => x.can_view_location).map((x) => x.id)); }).catch((e) => setErr(`Could not load contacts: ${e.message}`)); }, []);

  const compute = async () => {
    if (!origin) return setErr("Choose a starting point (your location, a search or the map).");
    if (!dest) return setErr("Choose a destination (search or tap the map).");
    setBusy(true); setErr(""); setPlan(null);
    try {
      const r = await api("/routes/safe", { method: "POST", body: { origin, destination: dest, mode, time_bucket: bucket, day_type: dayType } });
      setPlan(r); setSelId(r.recommended_id);
      if (r.warning) toast(r.warning, "warn", 8000);
    } catch (e) { setErr(e.message); }
    setBusy(false);
  };

  const start = async () => {
    const r = plan.routes.find((x) => x.id === selId);
    setStarting(true);
    try {
      const j = await api("/journeys/start", {
        method: "POST",
        body: {
          origin, destination: dest, destination_name: dest.name, mode, route: r.coords, distance_m: r.distance_m,
          route_risk: { overall_level: r.overall_level, risk_exposure: r.risk_exposure, high_risk_share: r.high_risk_share, tags: r.tags, high_risk_segments: r.high_risk_segments },
          checkin_interval_min: +interval, expected_duration_min: Math.max(1, Math.round(r.duration_s / 60)),
          contact_ids: chosen, share_expiry_min: +expiry, deviation_threshold_m: +threshold,
        },
      });
      const d = j.delivery;
      toast(d.total === 0 ? "Journey started. No contacts were selected, so nobody was notified." :
        d.reached ? `Journey started – live link handed to the provider for ${d.reached}/${d.total} contact(s)${d.delivered ? ` (${d.delivered} confirmed delivered)` : ""}.` :
          `Journey started, but the link was NOT delivered (${d.no_provider ? "no SMS/e-mail provider configured" : "delivery failed"}). Share it manually.`, d.reached || d.total === 0 ? "ok" : "warn", 10000);
      onStarted(j);
    } catch (e) { toast(e.message, "danger"); }
    setStarting(false);
  };

  const onMap = ({ lat, lng }) => {
    setDest({ lat, lon: lng, name: `Dropped pin ${lat.toFixed(4)}, ${lng.toFixed(4)}` }); setPlan(null);
    areaName(lat, lng).then((a) => { if (a.status === "ok") setDest((d) => (d && d.lat === lat ? { ...d, name: `${a.road ? `${a.road}, ` : ""}${a.label}` } : d)); }).catch(() => {});
  };
  const sel = plan?.routes.find((r) => r.id === selId);
  const center = origin ? [origin.lat, origin.lon] : undefined;      // no position yet: the map follows the first GPS fix

  return (
    <div className="grid gap-5 xl:grid-cols-[1fr_420px]">
      <div className="relative h-[420px] rounded-4xl shadow-soft sm:h-[600px] xl:sticky xl:top-20">
        <BaseMap center={center} zoom={13} className="h-full w-full">
          <HeatLayer data={heat} opacity={0.32} />
          <ClickCatcher onClick={onMap} />
          {origin && <Marker position={[origin.lat, origin.lon]} icon={dotIcon("#7447bd", 18, "#fff", true)}><Popup>Start: {origin.name}</Popup></Marker>}
          {dest && <Marker position={[dest.lat, dest.lon]} icon={pinIcon("🏁", "#ffe9ef", 34)}><Popup>{dest.name}</Popup></Marker>}
          {plan?.routes.filter((r) => r.id !== selId).map((r) => (
            <Polyline key={r.id} positions={r.coords} pathOptions={{ color: "#b99cf4", weight: 5, opacity: 0.55 }} eventHandlers={{ click: () => setSelId(r.id) }} />
          ))}
          {sel && <Polyline positions={sel.coords} pathOptions={{ color: "#7447bd", weight: 7, opacity: 0.9 }} />}
          {sel?.high_risk_segments.map((s, i) => <Polyline key={i} positions={s.coords} pathOptions={{ color: LEVEL_COLORS[s.level], weight: 9, opacity: 0.95 }} />)}
          {plan && <FitBounds points={plan.routes.flatMap((r) => [r.coords[0], r.coords[r.coords.length - 1]])} deps={plan.routes.length + (plan.routes[0]?.id ?? 0)} />}
        </BaseMap>
        <Legend note="Thick red/pink = high-risk stretch" />
      </div>

      <div className="space-y-4">
        <div className="card space-y-3">
          <div className="card-title"><Navigation size={18} className="text-lavender-500" />Plan your journey</div>
          {!geo.loc && !origin && <LocationPrompt compact />}
          <Field label="From">
            <PlaceSearch value={origin?.name} placeholder="Starting point" near={geo.loc} onPick={(p) => { setOrigin(p); setPlan(null); }}
              onUseMyLocation={() => { setOrigin(myLoc()); setPlan(null); }} />
          </Field>
          {geo.loc && !origin?.mine && <button className="text-xs font-semibold text-lavender-600" onClick={() => { setOrigin(myLoc()); setPlan(null); }}><LocateFixed size={12} className="mr-1 inline" />Use my current location</button>}
          <Field label="To" hint="…or tap the map to drop a destination pin.">
            <PlaceSearch value={dest?.name} placeholder="Where are you going? (area, street, landmark)" near={geo.loc || origin} onPick={(p) => { setDest(p); setPlan(null); }} />
          </Field>
          <div className="flex flex-wrap gap-2">
            <Seg value={mode} onChange={(v) => { setMode(v); setPlan(null); }} options={[["walk", <span key="w" className="flex items-center gap-1"><Footprints size={13} />Walk</span>], ["drive", <span key="d" className="flex items-center gap-1"><Car size={13} />Cab / drive</span>]]} />
            <select className="select w-auto py-1.5 text-xs" value={bucket} onChange={(e) => { setBucket(e.target.value); setPlan(null); }} aria-label="Time of day">{BUCKETS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
            <select className="select w-auto py-1.5 text-xs" value={dayType} onChange={(e) => { setDayType(e.target.value); setPlan(null); }} aria-label="Day type"><option value="weekday">Weekday</option><option value="weekend">Weekend</option></select>
          </div>
          <ErrorNote>{err}</ErrorNote>
          <button className="btn-primary btn-lg w-full" onClick={compute} disabled={busy}>{busy ? <><Spinner size={16} className="text-white" />Analysing routes…</> : <><RouteIcon size={18} />Compare routes by risk</>}</button>
        </div>

        {plan && (
          <div className="card space-y-3">
            <div className="flex items-center justify-between"><div className="card-title">Route options</div><span className="chip-gray">{plan.time_bucket} · {plan.day_type}</span></div>
            <p className="text-xs text-plum-500">{plan.summary}</p>
            {plan.routes.map((r) => (
              <button key={r.id} onClick={() => setSelId(r.id)} className={`w-full rounded-3xl border p-3.5 text-left transition ${r.id === selId ? "border-lavender-400 bg-lavender-50 shadow-sm" : "border-lavender-100 bg-white hover:border-lavender-200"}`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {r.tags.map((t) => <span key={t} className={t === "Lowest risk" ? "chip-green" : "chip"}>{t}</span>)}
                    <span className="text-sm font-semibold text-plum-800">{fmtDuration(r.duration_s)}</span><span className="text-xs text-plum-400">· {fmtDist(r.distance_m)}</span>
                  </div>
                  <RiskBadge level={r.overall_level} score={r.risk_exposure} />
                </div>
                <div className="mt-2 flex h-2 overflow-hidden rounded-full bg-lavender-50">
                  {LEVELS.map((l) => <div key={l} style={{ width: `${(r.share_by_level[l] || 0) * 100}%`, background: LEVEL_COLORS[l] }} />)}
                  <div style={{ width: `${(r.share_by_level.Unknown || 0) * 100}%`, background: "#e4d9fd" }} />
                </div>
                <div className="mt-1.5 text-[11px] text-plum-400">{Math.round(r.high_risk_share * 100)}% in high/critical zones · peak {Math.round(r.max_score)} · {r.high_risk_segments.length} high-risk segment(s){r.approximate && " · approximate path"}</div>
                <p className="mt-1.5 text-xs text-plum-600">{r.explanation}</p>
              </button>
            ))}
            <p className="text-[11px] text-plum-400">AI risk estimates{/synthetic/i.test(heat?.data_source || "") ? " (model trained on synthetic demonstration data)" : ""} – no route can be guaranteed safe.</p>
          </div>
        )}

        {plan && (
          <div className="card space-y-3">
            <div className="card-title"><Users size={18} className="text-lavender-500" />Who can follow you?</div>
            <ContactPicker contacts={contacts} value={chosen} onChange={setChosen} filter={(c) => c.can_view_location} emptyText="Add a trusted contact to share your journey." />
            <div className="grid grid-cols-3 gap-2">
              <Field label="Check-in every"><select className="select py-2 text-xs" value={interval} onChange={(e) => setIntervalMin(e.target.value)}>{[1, 5, 10, 15, 20, 30, 60].map((m) => <option key={m} value={m}>{m} min</option>)}</select></Field>
              <Field label="Deviation alert"><select className="select py-2 text-xs" value={threshold} onChange={(e) => setThreshold(e.target.value)}>{[100, 150, 250, 400, 600].map((m) => <option key={m} value={m}>{m} m</option>)}</select></Field>
              <Field label="Link expires"><select className="select py-2 text-xs" value={expiry} onChange={(e) => setExpiry(e.target.value)}>{[30, 60, 120, 240, 480, 1440].map((m) => <option key={m} value={m}>{m < 60 ? `${m} min` : `${m / 60} h`}</option>)}</select></Field>
            </div>
            <button className="btn-primary btn-lg w-full" onClick={start} disabled={starting}><Play size={18} />{starting ? "Starting…" : "Start journey & Follow-Me"}</button>
          </div>
        )}
      </div>
    </div>
  );
}

/* ================================================================== monitor */
function Monitor({ journey, reload }) {
  const { geo, toast } = useApp();
  const { sendPing, setSimulating, refreshStatus, awake, queued } = useSafety();
  const [sim, setSim] = useState(false);
  const [deviate, setDeviate] = useState(false);
  const [last, setLast] = useState(null);
  const [busy, setBusy] = useState(false);
  const [confirmEnd, setConfirmEnd] = useState(null);
  const idx = useRef(0);
  const devRef = useRef(false);
  devRef.current = deviate;

  useEffect(() => { setSimulating(sim); return () => setSimulating(false); }, [sim, setSimulating]);
  useEffect(() => {
    if (!sim) return;
    const route = journey.route;
    const t = setInterval(async () => {
      idx.current = Math.min(idx.current + Math.max(1, Math.round(route.length / 30)), route.length - 1);
      let [lat, lon] = route[idx.current];
      if (devRef.current) { lat += 0.004; lon += 0.004; }
      try { setLast(await sendPing(journey.id, lat, lon, null, Date.now(), "simulated")); reload(); } catch (e) { toast(e.message, "danger"); setSim(false); }
      if (idx.current >= route.length - 1) setSim(false);
    }, 2500);
    return () => clearInterval(t);
  }, [sim]); // eslint-disable-line

  const act = async (fn, okMsg) => { setBusy(true); try { await fn(); if (okMsg) toast(okMsg, "ok"); reload(); refreshStatus(); } catch (e) { toast(e.message, "danger"); } setBusy(false); };
  const checkin = () => act(() => api(`/journeys/${journey.id}/checkin`, { method: "POST" }), "Check-in recorded – stay safe!");
  // Arrival check-in: the server schedules it (survives closing the app); minutes are relative so no time-zone ambiguity.
  const arrivalCheckin = () => act(() => {
    const mins = Math.max(5, Math.ceil(((journey.eta_at ? Date.parse(journey.eta_at) : Date.now()) - serverNow()) / 60000) + 10);
    return api("/checkins/start", { method: "POST", body: { label: `Arrived at ${journey.dest_name || "destination"}`, expected_in_min: Math.min(mins, 1440), journey_id: journey.id } });
  }, "Arrival check-in set for 10 min after your ETA – you'll get a reminder.");
  const end = (status) => act(async () => {
    const r = await api(status === "completed" ? `/journeys/${journey.id}/complete` : `/journeys/${journey.id}/end`, { method: "POST", params: status === "cancelled" ? { status } : undefined });
    setConfirmEnd(null);
    toast(`${status === "completed" ? "Arrived safely" : "Journey ended"} – sharing stopped.`, "ok");
    return r;
  });
  const link = journey.share_url;
  const esc = journey.escalation_level;
  const pos = journey.last_lat != null ? [journey.last_lat, journey.last_lon] : journey.route[0];
  const segs = journey.route_risk?.high_risk_segments || [];

  return (
    <div className="grid gap-5 xl:grid-cols-[1fr_420px]">
      <div className="space-y-3">
        <div className="relative h-[420px] rounded-4xl shadow-soft sm:h-[560px]">
          <BaseMap center={pos} zoom={15} className="h-full w-full" showUser={false} locationHint={!sim}>
            <Polyline positions={journey.route} pathOptions={{ color: "#7447bd", weight: 6, opacity: 0.75 }} />
            {segs.map((s, i) => <Polyline key={i} positions={s.coords} pathOptions={{ color: LEVEL_COLORS[s.level], weight: 9, opacity: 0.9 }} />)}
            {journey.track?.length > 1 && <Polyline positions={journey.track} pathOptions={{ color: "#f98aa8", weight: 4, dashArray: "6 6" }} />}
            <Marker position={[journey.dest_lat, journey.dest_lon]} icon={pinIcon("🏁", "#ffe9ef", 34)} />
            <Marker position={pos} icon={dotIcon(last?.off_route ? "#fb7185" : "#7447bd", 20, "#fff", true)} />
            <FitBounds points={[journey.route[0], journey.route[journey.route.length - 1]]} deps={journey.id} />
          </BaseMap>
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="card p-3.5"><div className="text-xs text-plum-400">Progress</div><div className="text-xl font-bold">{Math.round(journey.progress_pct || 0)}%</div></div>
          <div className="card p-3.5"><div className="text-xs text-plum-400">ETA</div><div className="text-xl font-bold">{fmtTime(journey.eta_at)}</div></div>
          <div className="card p-3.5"><div className="text-xs text-plum-400">Remaining</div><div className="text-xl font-bold">{fmtDist(journey.remaining_m)}</div></div>
          <div className="card p-3.5"><div className="text-xs text-plum-400">Current zone</div><div className="mt-1"><RiskBadge level={last?.risk_level ?? journey.last_risk_level} /></div></div>
        </div>
      </div>

      <div className="space-y-4">
        <div className={`card space-y-3 ${esc >= 2 ? "ring-4 ring-blush-200" : esc === 1 ? "ring-4 ring-amber-100" : ""}`}>
          <div className="flex items-center justify-between"><div className="card-title"><RouteIcon size={18} className="text-lavender-500" />To {journey.dest_name || "destination"}</div>
            <span className={journey.status === "escalated" ? "chip-blush" : "chip-green"}>{journey.status}</span></div>
          <div className="h-2.5 overflow-hidden rounded-full bg-lavender-50"><div className="h-full rounded-full bg-gradient-to-r from-lavender-500 to-blush-400 transition-all" style={{ width: `${journey.progress_pct || 0}%` }} /></div>
          <div className="flex justify-between text-xs text-plum-400"><span>Started {fmtTime(journey.started_at)} · {journey.mode}</span><span>{fmtDist(journey.total_distance_m)} total</span></div>
          <div className="rounded-3xl bg-gradient-to-br from-lavender-50 to-blush-50 p-4 text-center">
            <div className="text-xs font-semibold text-plum-500">Next safety check-in</div>
            <div className="my-1 text-3xl font-bold text-plum-800"><Countdown to={journey.next_checkin_due} /></div>
            <button className="btn-success w-full" onClick={checkin} disabled={busy}><CircleCheck size={16} />I'm safe</button>
            {esc === 1 && <p className="mt-2 text-xs text-amber-700">Check-in missed – your contacts will be alerted soon.</p>}
            {esc === 2 && <p className="mt-2 text-xs text-blush-600">Contacts were alerted. An automatic SOS follows if you don't respond.</p>}
            {esc >= 3 && <p className="mt-2 text-xs text-blush-600">An SOS was created.</p>}
          </div>
          <button className="btn-outline btn-sm w-full" onClick={arrivalCheckin} disabled={busy}><Clock size={13} />Set arrival check-in (ETA + 10 min)</button>
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div className="rounded-2xl bg-lavender-50/70 p-2.5"><div className="text-plum-400">Off planned route</div><b>{journey.deviation_m != null ? `${Math.round(journey.deviation_m)} m` : "–"}</b> <span className="text-plum-400">/ {journey.deviation_threshold_m} m</span></div>
            <div className="rounded-2xl bg-lavender-50/70 p-2.5"><div className="text-plum-400">Last position</div><b>{timeAgo(journey.last_seen_at)}</b>{journey.last_accuracy_m != null && <span className="text-plum-400"> · ±{Math.round(journey.last_accuracy_m)} m</span>}</div>
          </div>
        </div>

        <div className="card space-y-3">
          <div className="card-title"><LocateFixed size={18} className="text-lavender-500" />Location source</div>
          {geo.loc?.source === "gps" && !sim ? <Note tone="green" icon={LocateFixed}>Live GPS is being shared (±{Math.round(geo.loc.accuracy || 0)} m) – keeps working while you use other pages.</Note>
            : !sim && <Note tone="amber" icon={TriangleAlert}>Live GPS is not active. {geo.loc?.source === "manual" ? "A manual location isn't tracked." : ""} Enable location in Settings so your contacts see you move.</Note>}
          {!sim && <div className="flex flex-wrap gap-1.5 text-[11px]">
            <span className={awake ? "chip-green" : "chip-gray"} title="On most phones GPS pauses when the screen locks">{awake ? "Screen kept awake for GPS" : "Screen may sleep – keep the app open"}</span>
            {queued > 0 && <span className="chip-amber">{queued} position(s) waiting for network – will be sent automatically</span>}
          </div>}
          <div className="rounded-2xl border border-dashed border-lavender-200 p-3">
            <div className="text-xs font-semibold text-plum-500">Demo simulator (for testing without walking)</div>
            <p className="text-[11px] text-plum-400">Sends simulated positions along the route; they are stored as journey positions, so use it only for demos.</p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <button className={sim ? "btn-soft btn-sm" : "btn-outline btn-sm"} onClick={() => setSim(!sim)}>{sim ? <><Square size={12} />Stop simulation</> : <><Play size={12} />Simulate walk</>}</button>
              <label className="flex items-center gap-1.5 text-xs text-plum-500"><input type="checkbox" className="accent-lavender-500" checked={deviate} onChange={(e) => setDeviate(e.target.checked)} />Simulate deviation</label>
            </div>
          </div>
        </div>

        <div className="card space-y-3">
          <div className="card-title"><Share2 size={18} className="text-lavender-500" />Follow-Me sharing</div>
          {link ? (
            <>
              <div className="break-all rounded-2xl bg-lavender-50 px-3 py-2 font-mono text-[11px] text-plum-600">{link}</div>
              <div className="flex flex-wrap gap-2">
                <button className="btn-outline btn-sm" onClick={() => { navigator.clipboard?.writeText(link); toast("Link copied"); }}><Copy size={12} />Copy</button>
                <a className="btn-outline btn-sm" href={link} target="_blank" rel="noreferrer"><ExternalLink size={12} />Contact view</a>
                <button className="btn-ghost btn-sm" onClick={() => act(() => api(`/journeys/${journey.id}/share/revoke`, { method: "POST" }), "Sharing stopped")}>Stop sharing</button>
              </div>
              <p className="text-[11px] text-plum-400">Expires automatically {fmtTime(journey.share_expires_at)} or when the journey ends.</p>
            </>
          ) : (
            <><Note tone="amber">Sharing is {journey.share_status === "expired" ? "expired" : "off"} – contacts can't see your location.</Note>
              <button className="btn-soft btn-sm" onClick={() => act(() => api(`/journeys/${journey.id}/share/enable`, { method: "POST" }), "New private link created")}>Resume sharing (new link)</button></>
          )}
          {journey.contacts && <div className="flex flex-wrap gap-1.5">{journey.contacts.map((c) => <span key={c.id} className="chip"><Users size={11} />{c.name}</span>)}</div>}
        </div>

        <div className="card">
          <div className="card-title mb-2"><Clock size={18} className="text-lavender-500" />Journey timeline</div>
          <div className="max-h-64 space-y-1.5 overflow-y-auto scrollbar-thin">
            {journey.alerts?.map((a) => (
              <div key={a.id} className={`rounded-2xl px-3 py-2 text-xs ${a.level >= 2 ? "bg-blush-50 text-blush-700" : a.level === 1 ? "bg-amber-50 text-amber-800" : "bg-lavender-50/60 text-plum-600"}`}>
                <span className="text-[10px] opacity-70">{fmtTime(a.created_at)}</span> · {a.message}
              </div>
            ))}
          </div>
        </div>

        <div className="flex gap-2">
          <button className="btn-primary grow" onClick={() => setConfirmEnd("completed")} disabled={busy}><Flag size={16} />I've arrived</button>
          <button className="btn-outline" onClick={() => setConfirmEnd("cancelled")} disabled={busy}>Cancel journey</button>
        </div>
      </div>

      <Modal open={!!confirmEnd} onClose={() => setConfirmEnd(null)} title={confirmEnd === "completed" ? "Confirm arrival" : "Cancel journey?"}>
        <p className="text-sm text-plum-600">{confirmEnd === "completed" ? "Your contacts will be told you arrived safely" : "Your contacts will be told you ended the journey"}, and live location sharing stops immediately.</p>
        <div className="mt-5 flex gap-2"><button className={confirmEnd === "completed" ? "btn-success grow" : "btn-danger grow"} onClick={() => end(confirmEnd)} disabled={busy}>{confirmEnd === "completed" ? "Yes, I've arrived" : "End journey"}</button><button className="btn-outline" onClick={() => setConfirmEnd(null)}>Back</button></div>
      </Modal>
    </div>
  );
}

export default function Journey() {
  const { refreshStatus } = useSafety();
  const [journey, setJourney] = useState(undefined);
  const [err, setErr] = useState("");
  const load = useCallback(() => api("/journeys/active").then((j) => { setJourney(j); setErr(""); }).catch((e) => { setErr(e.message); setJourney((x) => x ?? null); }), []);
  useEffect(() => { load(); const t = setInterval(load, 5000); return () => clearInterval(t); }, [load]);
  return (
    <div>
      <PageHeader icon={RouteIcon} art="journey" tone="lavender" eyebrow={journey ? "Walking with you" : "Every step, shared"} tips={TIPS.journey} title={journey ? "Journey in progress" : "Follow-Me Safe Journey"}
        subtitle={journey ? "Live tracking, deviation detection and automatic check-ins" : "Compare routes by predicted risk, then share your trip with people you trust"}
        actions={journey && <span className="chip-green"><ShieldCheck size={12} />Monitoring on</span>} />
      <ErrorNote onRetry={load}>{err}</ErrorNote>
      {journey === undefined ? <Loading /> : journey ? <Monitor journey={journey} reload={load} /> : <Planner onStarted={(j) => { setJourney(j); refreshStatus(); }} />}
      {journey?.delivery && <div className="mt-4"><DeliveryList items={journey.notifications} /></div>}
    </div>
  );
}
