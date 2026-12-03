import { BarChart3, Bell, Crosshair, Layers, Map as MapIcon } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { CircleMarker, Marker, Popup, Rectangle } from "react-leaflet";
import BaseMap from "../components/BaseMap.jsx";
import { Bar, BarChart, CartesianGrid, Cell, Legend as RLegend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { TIPS } from "../tips.js";
import { api, areaName, BUCKETS, CITY_CENTER, currentBucket, currentDayType, fmtDateTime, LEVEL_COLORS, LEVELS } from "../api";
import { useApp } from "../App.jsx";
import { PlaceSearch } from "../components/LocationTools.jsx";
import { ClickCatcher, dotIcon, FlyTo, HeatLayer, Legend, resourceIcon } from "../components/MapBits.jsx";
import RiskPanel from "../components/RiskPanel.jsx";
import { Empty, ErrorNote, Field, Loading, Note, PageHeader, RiskBadge, Seg, Spinner, Tabs, Toggle } from "../components/ui.jsx";

const PALETTE = ["#9f7aea", "#f98aa8", "#b99cf4", "#fdb3c7", "#7447bd", "#d93f6a", "#d2bffa", "#ffd3df"];
const tip = { contentStyle: { borderRadius: 16, border: "1px solid #e4d9fd", fontSize: 12 } };

function MapTab() {
  const { geo, toast } = useApp();
  const [bucket, setBucket] = useState(currentBucket());
  const [dayType, setDayType] = useState(currentDayType());
  const [heat, setHeat] = useState(null);
  const [heatErr, setHeatErr] = useState("");
  const [showLow, setShowLow] = useState(false);
  const [showInc, setShowInc] = useState(true);
  const [showRes, setShowRes] = useState(true);
  const [sel, setSel] = useState(null);
  const [risk, setRisk] = useState(null);
  const [inc, setInc] = useState(null);
  const [res, setRes] = useState([]);
  const [loading, setLoading] = useState(false);
  const [fly, setFly] = useState(null);

  // heatmap of the city you're in (or the city of the point you selected)
  const heatAt = sel || geo.loc;
  const heatKey = heatAt ? `${heatAt.lat.toFixed(1)},${heatAt.lon.toFixed(1)}` : "";
  const [heatTry, setHeatTry] = useState(0);
  useEffect(() => {
    setHeat(null); setHeatErr("");
    api("/risk/heatmap", { params: { time_bucket: bucket, day_type: dayType, ...(heatAt ? { lat: heatAt.lat, lon: heatAt.lon } : {}) } })
      .then(setHeat).catch((e) => {
        setHeatErr(e.message);
        if (/being prepared/.test(e.message)) setTimeout(() => setHeatTry((n) => n + 1), 10000);   // retry while the city is prepared
      });
  }, [bucket, dayType, heatKey, heatTry]); // eslint-disable-line

  const afterAssess = useCallback((r) => {
    setRisk(r);
    if (r.status === "ok") {
      api("/risk/nearby-incidents", { params: { lat: r.lat, lon: r.lon, radius_km: 1, limit: 400 } }).then(setInc).catch(() => setInc(null));
    } else setInc(null);
    api("/resources/nearby", { params: { lat: r.lat, lon: r.lon, radius_km: 3, limit: 12 } }).then((x) => setRes(x.items)).catch(() => setRes([]));
  }, []);

  const analyze = useCallback(async (lat, lon, label, source = "manual") => {
    setSel({ lat, lon }); setLoading(true);
    if (!label) {                                    // name the tapped point ("Ameerpet, Hyderabad") instead of raw numbers
      try { const a = await areaName(lat, lon); if (a.status === "ok") label = `${a.road ? `${a.road}, ` : ""}${a.label}`; } catch { /* keep coordinates */ }
    }
    try { afterAssess(await api("/risk/analyze", { method: "POST", body: { lat, lon, label, source, time_bucket: bucket, day_type: dayType } })); }
    catch (e) { toast(e.message, "danger"); }
    setLoading(false);
  }, [bucket, dayType, afterAssess, toast]);

  const assessMe = async () => {
    const g = geo.loc;
    if (!g) return toast("Location is off – enable GPS or set a location manually.", "warn");
    setSel({ lat: g.lat, lon: g.lon }); setFly([g.lat, g.lon]); setLoading(true);
    try {
      if (g.source === "gps") {
        const r = await api("/risk/current-location", { params: { lat: g.lat, lon: g.lon, accuracy_m: g.accuracy } });
        afterAssess({ ...r, label: `My location${geo.area?.label ? ` · ${geo.area.label}` : " (GPS)"}` });
        setBucket(r.time_bucket); setDayType(r.day_type);
      } else await analyze(g.lat, g.lon, `My location (manual)${geo.area?.label ? ` · ${geo.area.label}` : ""}`, "manual");
    } catch (e) { toast(e.message, "danger"); }
    setLoading(false);
  };

  useEffect(() => { if (sel && risk) analyze(sel.lat, sel.lon, risk.label, "manual"); }, [bucket, dayType]); // eslint-disable-line

  const cb = risk?.prediction?.cell?.bounds;
  return (
    <div className="grid gap-5 xl:grid-cols-[1fr_400px]">
      <div className="space-y-3">
        <div className="card flex flex-wrap items-center gap-3 p-3">
          <Seg value={bucket} onChange={setBucket} options={BUCKETS.map(([k, l]) => [k, l])} />
          <Seg value={dayType} onChange={setDayType} options={[["weekday", "Weekday"], ["weekend", "Weekend"]]} />
          <div className="grow" />
          <button className="btn-primary btn-sm" onClick={assessMe}><Crosshair size={14} />Assess my location</button>
        </div>
        <div className="grid gap-3 sm:grid-cols-[1fr_auto]">
          <PlaceSearch onPick={(r) => { setFly([r.lat, r.lon]); analyze(r.lat, r.lon, r.name, "search"); }} near={geo.loc} />
          <div className="flex flex-wrap gap-3 rounded-2xl bg-white/70 px-3 text-xs">
            {[["Low cells", showLow, setShowLow], ["Incident hotspots", showInc, setShowInc], ["Police & hospitals", showRes, setShowRes]].map(([l, v, s]) => (
              <label key={l} className="flex cursor-pointer items-center gap-1.5 py-2 font-medium text-plum-500"><input type="checkbox" className="accent-lavender-500" checked={v} onChange={(e) => s(e.target.checked)} />{l}</label>
            ))}
          </div>
        </div>
        {heatErr && (/being prepared/.test(heatErr)
          ? <Note tone="lavender" icon={Spinner}>Loading safety data… {heatErr}</Note>
          : <ErrorNote>{`Heatmap unavailable: ${heatErr}`}</ErrorNote>)}
        <div className="relative h-[460px] shadow-soft sm:h-[560px] rounded-4xl">
          <BaseMap zoom={12} className="h-full w-full">
            <HeatLayer data={heat} showLow={showLow} />
            <ClickCatcher onClick={({ lat, lng }) => analyze(lat, lng, null, "manual")} />
            {fly && <FlyTo center={fly} zoom={14} />}
            {cb && <Rectangle bounds={[[cb[0], cb[1]], [cb[2], cb[3]]]} pathOptions={{ color: "#7447bd", weight: 2, fill: false, dashArray: "4" }} />}
            {sel && <Marker position={[sel.lat, sel.lon]} icon={dotIcon("#f98aa8", 14)} />}
            {showInc && inc?.items?.map((i) => (
              <CircleMarker key={i.incident_id} center={[i.latitude, i.longitude]} radius={2 + i.severity}
                pathOptions={{ color: i.verification_status === "verified" ? "#b52d55" : "#a98aa6", weight: 1, fillOpacity: .45, dashArray: i.verification_status === "verified" ? null : "2" }}>
                <Popup><b>{i.incident_category}</b><br />Severity {i.severity}/5 · {i.incident_date} {i.incident_time}<br />{i.location}<br /><i>{i.verification_status}</i><div className="text-[10px] text-plum-400">{i.source}</div></Popup>
              </CircleMarker>
            ))}
            {showRes && res.map((r) => (
              <Marker key={r.id} position={[r.lat, r.lon]} icon={resourceIcon(r.type)}>
                <Popup><b>{r.name}</b><br />{r.type.replace("_", " ")} · {r.distance_km} km{r.phone && <><br /><a href={`tel:${r.phone}`}>{r.phone}</a></>}<div className="text-[10px] text-plum-400">{r.source}</div></Popup>
              </Marker>
            ))}
          </BaseMap>
          <Legend />
          {!heat && !heatErr && <div className="absolute inset-x-0 top-3 z-[500] mx-auto w-fit rounded-full bg-white/90 px-4 py-1.5 text-xs text-plum-500 shadow-soft">Loading predictions…</div>}
        </div>
        {heat && (
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {LEVELS.map((l) => (
              <div key={l} className="card flex items-center gap-2 p-3 text-sm"><span className="h-3 w-3 rounded" style={{ background: LEVEL_COLORS[l] }} />{l}<b className="ml-auto">{heat.counts[l]}</b><span className="text-[10px] text-plum-400">cells</span></div>
            ))}
          </div>
        )}
        <p className="text-[11px] text-plum-400">{heat?.city ? `Showing ${heat.city}. ` : ""}Uncoloured areas beyond ~{heat?.coverage_radius_km ?? 16} km from the city centre have Insufficient Data.{heat?.resource_status?.retrieval_status === "stale_cache" ? " Using previously cached OpenStreetMap facilities while refresh is unavailable." : ""}{/synthetic/i.test(heat?.data_source || "") ? " Predictions come from a model trained on SYNTHETIC demonstration incident data, not real crime records." : ""} Hotspot dots show historical records near the selected point (dashed = unverified).</p>
      </div>
      <aside className="xl:sticky xl:top-20 xl:max-h-[calc(100vh-6rem)] xl:overflow-y-auto xl:scrollbar-thin"><RiskPanel risk={risk} loading={loading} incidents={inc} /></aside>
    </div>
  );
}

function AlertsTab() {
  const { user, refreshUser, toast } = useApp();
  const [prefs, setPrefs] = useState(null);
  const [list, setList] = useState(null);
  useEffect(() => {
    api("/risk/alerts/preferences").then(setPrefs).catch((e) => toast(e.message, "danger"));
    api("/risk/alerts").then(setList).catch(() => setList([]));
  }, []);
  const save = async (p) => {
    setPrefs(p);
    try { await api("/risk/alerts/preferences", { method: "POST", body: p }); await refreshUser(); toast("Alert preferences saved", "ok"); }
    catch (e) { toast(e.message, "danger"); }
  };
  if (!prefs) return <Loading />;
  return (
    <div className="grid gap-5 lg:grid-cols-[380px_1fr]">
      <div className="card space-y-2">
        <div className="card-title"><Bell size={18} className="text-lavender-500" />Nearby risk alerts</div>
        <p className="text-sm text-plum-400">Get notified when you enter an area whose predicted risk is at or above your chosen level. Repeat alerts for the same area are suppressed during the cool-down.</p>
        {!user.location_consent && <Note tone="amber">Location permission is off, so zone monitoring is paused. Turn it on in Settings → Privacy.</Note>}
        <Toggle on={!!prefs.risk_alerts_enabled} onChange={(v) => save({ ...prefs, risk_alerts_enabled: v })} label="Enable risk-area alerts" />
        <Field label="Alert me from level">
          <select className="select" value={prefs.risk_alert_min_level} onChange={(e) => save({ ...prefs, risk_alert_min_level: e.target.value })}>
            {["Moderate", "High", "Critical"].map((l) => <option key={l}>{l}</option>)}
          </select>
        </Field>
        <Field label="Cool-down per area (minutes)">
          <select className="select" value={prefs.risk_alert_cooldown_min} onChange={(e) => save({ ...prefs, risk_alert_cooldown_min: +e.target.value })}>
            {[10, 15, 30, 60, 120, 240].map((m) => <option key={m} value={m}>{m} min</option>)}
          </select>
        </Field>
        <Toggle on={!!prefs.risk_alert_notify_contacts} onChange={(v) => save({ ...prefs, risk_alert_notify_contacts: !!v })} label="Tell contacts when I enter a Critical area" hint="Only contacts with 'critical-risk alerts' turned on" />
      </div>
      <div className="card">
        <div className="card-title mb-3">Alert history</div>
        {!list ? <Loading /> : list.length === 0 ? <Empty art="risk" title="No risk alerts yet" text="Alerts appear here when you enter a higher-risk area." /> : (
          <div className="overflow-x-auto"><table className="table-soft"><thead><tr><th>When</th><th>Level</th><th>Message</th><th>Context</th></tr></thead>
            <tbody>{list.map((a) => <tr key={a.id}><td className="whitespace-nowrap">{fmtDateTime(a.created_at)}</td><td><RiskBadge level={a.level} score={a.score} /></td><td>{a.message}</td><td><span className="chip-gray">{a.context}</span></td></tr>)}</tbody></table></div>
        )}
      </div>
    </div>
  );
}

function InsightsTab() {
  const [s, setS] = useState(null);
  const [err, setErr] = useState("");
  const { geo } = useApp();
  const near = geo.loc ? { lat: geo.loc.lat.toFixed(3), lon: geo.loc.lon.toFixed(3) } : {};
  useEffect(() => { api("/analytics/summary", { params: near }).then(setS).catch((e) => setErr(e.message)); }, [near.lat, near.lon]); // eslint-disable-line
  if (err) return <ErrorNote>{err}</ErrorNote>;
  if (!s) return <Loading />;
  const pred = Object.entries(s.predicted_cells_by_level).map(([b, v]) => ({ bucket: b, ...v }));
  return (
    <div className="space-y-5">
      <Note icon={BarChart3}>{s.data_note}</Note>
      <div className="grid gap-3 sm:grid-cols-4">
        {[["Incidents", s.totals.incidents], ["Verified", s.totals.verified], ["Police stations", s.totals.police_stations], ["Hospitals", s.totals.hospitals]].map(([l, v]) => (
          <div key={l} className="card p-4"><div className="text-xs text-plum-400">{l}</div><div className="text-2xl font-bold">{v.toLocaleString()}</div></div>
        ))}
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <div className="card"><div className="card-title mb-2">Monthly trend</div>
          <ResponsiveContainer height={230}><LineChart data={s.monthly}><CartesianGrid stroke="#f1ebff" /><XAxis dataKey="month" tick={{ fontSize: 10 }} interval={3} /><YAxis tick={{ fontSize: 10 }} /><Tooltip {...tip} /><Line dataKey="count" stroke="#9f7aea" strokeWidth={2.5} dot={false} /></LineChart></ResponsiveContainer></div>
        <div className="card"><div className="card-title mb-2">By hour of day</div>
          <ResponsiveContainer height={230}><BarChart data={s.by_hour}><CartesianGrid stroke="#f1ebff" vertical={false} /><XAxis dataKey="hour" tick={{ fontSize: 10 }} /><YAxis tick={{ fontSize: 10 }} /><Tooltip {...tip} /><Bar dataKey="count" fill="#f98aa8" radius={[6, 6, 0, 0]} /></BarChart></ResponsiveContainer></div>
        <div className="card"><div className="card-title mb-2">By category</div>
          <ResponsiveContainer height={260}><BarChart data={s.by_category} layout="vertical" margin={{ left: 40 }}><XAxis type="number" tick={{ fontSize: 10 }} /><YAxis type="category" dataKey="category" width={170} tick={{ fontSize: 10 }} /><Tooltip {...tip} />
            <Bar dataKey="count" radius={[0, 6, 6, 0]}>{s.by_category.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}</Bar></BarChart></ResponsiveContainer></div>
        <div className="card"><div className="card-title mb-2">Predicted cells by level (weekday)</div>
          <ResponsiveContainer height={260}><BarChart data={pred}><CartesianGrid stroke="#f1ebff" vertical={false} /><XAxis dataKey="bucket" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 10 }} /><Tooltip {...tip} /><RLegend wrapperStyle={{ fontSize: 11 }} />
            {LEVELS.map((l) => <Bar key={l} dataKey={l} stackId="a" fill={LEVEL_COLORS[l]} />)}</BarChart></ResponsiveContainer></div>
      </div>
      <div className="card"><div className="card-title mb-2">Areas with most records</div>
        <div className="overflow-x-auto"><table className="table-soft"><thead><tr><th>Area</th><th>Records</th><th>Avg severity</th><th>Year-on-year</th></tr></thead>
          <tbody>{s.top_areas.map((a) => <tr key={a.area}><td>{a.area}</td><td>{a.count}</td><td>{a.avg_severity}</td><td className={a.yoy_change_pct > 0 ? "text-blush-600" : "text-emerald-600"}>{a.yoy_change_pct > 0 ? "+" : ""}{a.yoy_change_pct}%</td></tr>)}</tbody></table></div></div>
    </div>
  );
}

export default function RiskIntel() {
  const [tab, setTab] = useState("map");
  return (
    <div>
      <PageHeader icon={MapIcon} art="risk" tone="lilac" eyebrow="Know before you go" tips={TIPS.risk} title="Predictive Location Intelligence" subtitle="ML-predicted geographical risk by place, time of day and day of week" />
      <Tabs value={tab} onChange={setTab} tabs={[["map", "Heatmap & assessment", Layers], ["alerts", "Risk alerts", Bell], ["insights", "Area insights", BarChart3]]} />
      {tab === "map" && <MapTab />}
      {tab === "alerts" && <AlertsTab />}
      {tab === "insights" && <InsightsTab />}
    </div>
  );
}

