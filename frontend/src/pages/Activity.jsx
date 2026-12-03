import { CalendarDays, Filter, History, Map as MapIcon, Phone, Route, Search, Share2, Siren, TimerReset, TriangleAlert, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { TIPS } from "../tips.js";
import { api, fmtDateTime, LEVEL_COLORS, USER_TZ } from "../api";
import { useApp } from "../App.jsx";
import { DeliveryList, Empty, ErrorNote, Loading, Modal, PageHeader, Seg } from "../components/ui.jsx";

const CATS = {
  journey: ["Journeys", Route, "#9f7aea"], checkin_completed: ["Completed check-ins", TimerReset, "#34d399"],
  checkin_missed: ["Missed check-ins", TimerReset, "#f59e0b"], sos: ["SOS events", Siren, "#d93f6a"],
  sharing: ["Sharing sessions", Share2, "#b99cf4"], notification: ["Notifications", Phone, "#fdb3c7"],
  deviation: ["Route deviations", TriangleAlert, "#fb7185"], risk_alert: ["Risk alerts", TriangleAlert, "#be123c"],
  assessment: ["Risk assessments", MapIcon, "#7447bd"], report: ["Incident reports", TriangleAlert, "#a98aa6"],
};
const tip = { contentStyle: { borderRadius: 16, border: "1px solid #e4d9fd", fontSize: 12 } };
const NOTIF_COLORS = { delivered: "#34d399", accepted: "#86efac", sent: "#86efac", failed: "#d93f6a", undelivered: "#fb7185", no_provider: "#fbbf24", no_channel: "#a98aa6" };

function Value({ v }) {
  if (v === null || v === undefined || v === "") return <span className="text-plum-300">–</span>;
  if (typeof v === "object") return <code className="break-all text-[11px]">{JSON.stringify(v)}</code>;
  if (typeof v === "string" && /^\d{4}-\d\d-\d\dT/.test(v)) return <>{fmtDateTime(v)}</>;
  return <>{String(v)}</>;
}

export default function Activity() {
  const { toast } = useApp();
  const [cats, setCats] = useState([]);
  const [q, setQ] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [data, setData] = useState(null);
  const [stats, setStats] = useState(null);
  const [days, setDays] = useState(30);
  const [err, setErr] = useState("");
  const [detail, setDetail] = useState(null);

  const load = useCallback(async () => {
    try {
      setData(await api("/activity", { params: { category: cats.join(",") || undefined, q: q || undefined, from: from || undefined, to: to || undefined, limit: 300, tz: USER_TZ } }));
      setErr("");
    } catch (e) { setErr(e.message); }
  }, [cats, q, from, to]);
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);
  useEffect(() => { api("/activity/stats", { params: { days, tz: USER_TZ } }).then(setStats).catch(() => {}); }, [days]);

  const toggle = (c) => setCats((x) => (x.includes(c) ? x.filter((y) => y !== c) : [...x, c]));
  const open = async (key) => { try { setDetail(await api(`/activity/${encodeURIComponent(key)}`)); } catch (e) { toast(e.message, "danger"); } };
  const series = stats?.series.map((d) => ({ ...d, date: d.date.slice(5) }));
  const active = stats ? Object.keys(CATS).filter((c) => stats.totals[c] > 0 && c !== "notification") : [];

  return (
    <div>
      <PageHeader icon={History} art="activity" tone="cream" eyebrow="Your safety journal" tips={TIPS.activity} title="Safety Activity & History" subtitle="Everything AURA-SHIELD has done for you – stored securely, filterable and searchable" />
      <ErrorNote onRetry={load}>{err}</ErrorNote>

      {stats && (
        <div className="mb-5 grid gap-5 lg:grid-cols-3">
          <div className="card lg:col-span-2">
            <div className="mb-2 flex items-center justify-between"><div className="card-title">Activity over time</div><Seg value={days} onChange={setDays} options={[[7, "7d"], [30, "30d"], [90, "90d"]]} /></div>
            {active.length === 0 ? <Empty art="activity" title="No activity in this period" /> : (
              <ResponsiveContainer height={230}><BarChart data={series}><CartesianGrid stroke="#f1ebff" vertical={false} /><XAxis dataKey="date" tick={{ fontSize: 10 }} interval={Math.ceil(days / 10)} /><YAxis allowDecimals={false} tick={{ fontSize: 10 }} /><Tooltip {...tip} /><Legend wrapperStyle={{ fontSize: 11 }} />
                {active.map((c) => <Bar key={c} dataKey={c} name={CATS[c][0]} stackId="a" fill={CATS[c][2]} />)}</BarChart></ResponsiveContainer>
            )}
          </div>
          <div className="card space-y-4">
            <div><div className="card-title mb-1">Historical risk assessments</div>
              {stats.assessment_levels.every((x) => !x.count) ? <p className="text-sm text-plum-400">No assessments yet.</p> : (
                <ResponsiveContainer height={130}><PieChart><Pie data={stats.assessment_levels.filter((x) => x.count)} dataKey="count" nameKey="level" innerRadius={32} outerRadius={55} paddingAngle={3}>
                  {stats.assessment_levels.filter((x) => x.count).map((x) => <Cell key={x.level} fill={LEVEL_COLORS[x.level] || "#d2bffa"} />)}</Pie><Tooltip {...tip} /><Legend wrapperStyle={{ fontSize: 10 }} layout="vertical" align="right" verticalAlign="middle" /></PieChart></ResponsiveContainer>
              )}</div>
            <div><div className="card-title mb-1">Notification delivery</div>
              {stats.notification_status.length === 0 ? <p className="text-sm text-plum-400">No notifications yet.</p> : (
                <ResponsiveContainer height={110}><BarChart data={stats.notification_status} layout="vertical"><XAxis type="number" hide allowDecimals={false} /><YAxis type="category" dataKey="status" width={80} tick={{ fontSize: 10 }} /><Tooltip {...tip} />
                  <Bar dataKey="count" radius={[0, 6, 6, 0]}>{stats.notification_status.map((x) => <Cell key={x.status} fill={NOTIF_COLORS[x.status] || "#d2bffa"} />)}</Bar></BarChart></ResponsiveContainer>
              )}</div>
          </div>
        </div>
      )}

      <div className="card mb-5 space-y-3">
        <div className="flex flex-wrap items-end gap-3">
          <div className="relative min-w-[200px] grow"><Search size={15} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-plum-300" /><input className="input pl-10" placeholder="Search activity…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search activity" /></div>
          <label className="text-xs"><span className="label">From</span><input type="date" className="input py-2" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
          <label className="text-xs"><span className="label">To</span><input type="date" className="input py-2" value={to} onChange={(e) => setTo(e.target.value)} /></label>
          {(cats.length > 0 || q || from || to) && <button className="btn-ghost btn-sm" onClick={() => { setCats([]); setQ(""); setFrom(""); setTo(""); }}><X size={13} />Clear</button>}
        </div>
        <div className="flex flex-wrap items-center gap-1.5"><Filter size={14} className="text-plum-300" />
          {Object.entries(CATS).map(([k, [l, Icon]]) => (
            <button key={k} onClick={() => toggle(k)} aria-pressed={cats.includes(k)} className={`flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold transition ${cats.includes(k) ? "border-lavender-400 bg-lavender-100 text-lavender-800" : "border-lavender-100 bg-white text-plum-400"}`}>
              <Icon size={11} />{l}{stats ? ` (${stats.totals[k]})` : ""}
            </button>
          ))}
        </div>
      </div>

      <div className="card">
        {!data ? <Loading /> : data.items.length === 0 ? <Empty art="activity" title="Nothing found" text="Try other filters or dates." /> : (
          <>
            <div className="mb-2 text-xs text-plum-400">{data.total} event(s){data.total > data.items.length ? ` · showing ${data.items.length}` : ""}</div>
            <ul className="divide-y divide-lavender-50">
              {data.items.map((e) => {
                const [, Icon, color] = CATS[e.category] || ["", History, "#9f7aea"];
                return (
                  <li key={e.key}><button className="flex w-full items-center gap-3 py-3 text-left hover:bg-lavender-50/40" onClick={() => open(e.key.replace(/^(checkin_completed|checkin_missed)/, "checkin"))}>
                    <div className="grid h-9 w-9 shrink-0 place-items-center rounded-xl" style={{ background: `${color}22`, color }}><Icon size={16} /></div>
                    <div className="min-w-0 grow"><div className="truncate text-sm font-medium text-plum-700">{e.title}</div><div className="truncate text-xs text-plum-400">{e.description}</div></div>
                    <div className="shrink-0 text-right"><div className="text-[11px] text-plum-400">{fmtDateTime(e.at)}</div><span className="chip-gray mt-0.5">{CATS[e.category]?.[0]}</span></div>
                  </button></li>
                );
              })}
            </ul>
          </>
        )}
      </div>

      <Modal open={!!detail} onClose={() => setDetail(null)} title="Event details" wide>
        {detail && (
          <div className="space-y-4 text-sm">
            <div className="grid gap-x-4 gap-y-2 sm:grid-cols-2">
              {Object.entries(detail.record).filter(([k]) => !["notifications", "alerts", "delivery", "user_id"].includes(k)).map(([k, v]) => (
                <div key={k} className="min-w-0"><div className="text-[10px] font-semibold uppercase tracking-wide text-plum-400">{k.replace(/_/g, " ")}</div><div className="text-plum-700"><Value v={v} /></div></div>
              ))}
            </div>
            {detail.record.notifications && <><div className="label">Notifications</div><DeliveryList items={detail.record.notifications} /></>}
            {detail.record.alerts?.length > 0 && <><div className="label">Timeline</div><ul className="space-y-1">{detail.record.alerts.map((a, i) => <li key={i} className="rounded-xl bg-lavender-50/60 px-3 py-1.5 text-xs">{fmtDateTime(a.created_at)} · {a.message}</li>)}</ul></>}
          </div>
        )}
      </Modal>
    </div>
  );
}
