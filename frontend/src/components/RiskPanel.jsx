import { Building2, CalendarDays, Clock, Database, Hospital, Lightbulb, ShieldCheck, TriangleAlert } from "lucide-react";
import { fmtDateTime, LEVEL_COLORS } from "../api";
import { Note, ProbBar, RiskBadge, RiskGauge, Spinner } from "./ui.jsx";

export default function RiskPanel({ risk, loading, title = "Location risk", incidents }) {
  if (loading) return <div className="card flex items-center gap-2 text-sm text-plum-400"><Spinner />Assessing location…</div>;
  if (!risk) return <div className="card text-sm text-plum-400">Tap the map, search a place or assess your current location to see its predicted risk.</div>;
  if (risk.status !== "ok")
    return (
      <div className="card space-y-3">
        <div className="card-title">{risk.label || title}</div>
        {risk.status === "city_preparing" ? <Note tone="lavender" icon={Spinner}>{risk.message}</Note>
          : <><RiskBadge level={null} /><Note tone="amber" icon={TriangleAlert}>{risk.message}</Note></>}
        {risk.location_quality?.message && <p className="text-xs text-plum-500">{risk.location_quality.message}</p>}
        {risk.resource_status && <p className="text-xs text-plum-400">Geospatial data: {risk.resource_status.retrieval_status || "available"} · {risk.resource_status.police || 0} police · {risk.resource_status.hospitals || 0} hospitals</p>}
        <p className="text-xs text-plum-400">Assessed {fmtDateTime(risk.assessed_at)} · {risk.time_bucket} / {risk.day_type}</p>
      </div>
    );
  const p = risk.prediction, h = risk.historical, cov = risk.coverage;
  const maxImpact = Math.max(...risk.explanation.map((e) => Math.abs(e.impact)), 0.01);
  return (
    <div className="card space-y-5">
      <div className="flex items-start justify-between gap-2">
        <div><div className="card-title">{risk.label || title}</div><div className="text-xs text-plum-400">{risk.lat.toFixed(4)}, {risk.lon.toFixed(4)}{risk.accuracy_m != null ? ` · GPS ±${Math.round(risk.accuracy_m)} m` : ""}</div></div>
        <RiskBadge level={p.level} score={p.score} size="lg" />
      </div>
      <div className="flex flex-wrap items-center gap-5">
        <RiskGauge score={p.score} level={p.level} size={140} />
        <div className="grid grow grid-cols-2 gap-2 text-xs">
          <div className="rounded-2xl bg-lavender-50 p-2.5"><div className="text-plum-400">Confidence</div><div className="text-base font-bold">{Math.round(p.confidence * 100)}%</div></div>
          <div className="rounded-2xl bg-lavender-50 p-2.5"><div className="text-plum-400">Data coverage</div><div className="text-base font-bold">{cov.level}</div></div>
          <div className="col-span-2 rounded-2xl bg-lavender-50 p-2.5"><div className="flex items-center gap-1 text-plum-400"><Clock size={11} />Assessed</div><div className="font-semibold">{fmtDateTime(risk.assessed_at)} · {risk.time_bucket} / {risk.day_type}</div></div>
        </div>
      </div>
      <div><div className="label">Probability by level</div><ProbBar probabilities={p.probabilities} />
        <div className="mt-1 flex justify-between text-[10px] text-plum-400">{Object.entries(p.probabilities).map(([k, v]) => <span key={k}>{k} {Math.round(v * 100)}%</span>)}</div></div>
      {cov.level !== "Good" && <Note tone="amber" icon={Database}>{cov.message}</Note>}

      <div>
        <div className="label flex items-center gap-1"><Clock size={11} />Through the day ({risk.day_type})</div>
        <div className="grid grid-cols-4 gap-1.5">
          {Object.entries(risk.by_time_of_day).map(([b, v]) => (
            <div key={b} className={`rounded-xl p-2 text-center text-[11px] ${b === risk.time_bucket ? "bg-lavender-100 ring-2 ring-lavender-300" : "bg-lavender-50/60"}`}>
              <div className="capitalize text-plum-500">{b}</div><div className="mx-auto my-1 h-2 w-2 rounded-full" style={{ background: LEVEL_COLORS[v.level] }} /><div className="font-semibold">{v.level}</div>
            </div>
          ))}
        </div>
        <div className="mt-2 flex gap-2 text-[11px]">
          <CalendarDays size={13} className="text-plum-400" />
          {Object.entries(risk.by_day_type).map(([k, v]) => <span key={k} className={k === risk.day_type ? "font-semibold" : "text-plum-400"}>{k}: {v.level} ({Math.round(v.score)})</span>)}
        </div>
      </div>

      <div>
        <div className="label">Why? Contributing factors (explainable AI)</div>
        <div className="space-y-2">
          {risk.explanation.map((e) => (
            <div key={e.feature} className="text-xs">
              <div className="flex justify-between gap-2"><span className="text-plum-600">{e.label}<span className="text-plum-400"> · {e.value}</span></span>
                <span className={e.impact > 0 ? "font-semibold text-blush-600" : "font-semibold text-emerald-600"}>{e.impact > 0 ? "+" : "−"}{Math.abs(e.impact).toFixed(1)}</span></div>
              <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-lavender-50"><div className={`h-full rounded-full ${e.impact > 0 ? "bg-blush-400" : "bg-emerald-400"}`} style={{ width: `${(Math.abs(e.impact) / maxImpact) * 100}%` }} /></div>
            </div>
          ))}
          <p className="text-[10px] text-plum-400">TreeSHAP contribution to the 0–100 score · {p.model} · model {p.model_version} · history {p.history_window}</p>
        </div>
      </div>

      <div>
        <div className="label">Historical records within {h.radius_km * 1000} m</div>
        {h.insufficient ? <p className="text-sm text-plum-400">Insufficient historical data here ({h.total} records).</p> : (
          <>
            <p className="text-sm">{h.verified} verified · {h.unverified} unverified · latest {h.most_recent}</p>
            <div className="mt-2 flex flex-wrap gap-1.5">{Object.entries(h.by_category).map(([k, v]) => <span key={k} className="chip-gray">{k}: {v}</span>)}</div>
          </>
        )}
        {incidents && <p className="mt-2 text-xs text-plum-400">{incidents.total} records within 1 km shown on the map.</p>}
        <p className="mt-1 text-[10px] text-plum-400">Source: {h.data_source}{/synthetic/i.test(h.data_source || "") ? " – demonstration data, not real crime records" : ""}</p>
      </div>

      <div>
        <div className="label">Nearby safety resources</div>
        {[...risk.nearby.police, ...risk.nearby.hospital].map((r) => (
          <div key={r.id} className="flex items-center gap-2 py-1 text-sm">{r.type === "police" ? <ShieldCheck size={15} className="text-lavender-500" /> : <Hospital size={15} className="text-blush-500" />}<span className="grow truncate">{r.name}</span><span className="text-xs text-plum-400">{r.distance_km} km</span></div>
        ))}
        {risk.nearby.police.length + risk.nearby.hospital.length === 0 && <p className="text-sm text-plum-400"><Building2 size={14} className="inline" /> None within 10 km.</p>}
        {risk.resource_status && <p className="mt-1 text-[10px] text-plum-400">Source: {risk.resource_status.source} · last updated {fmtDateTime(risk.resource_status.last_updated)}{risk.resource_status.retrieval_status === "stale_cache" ? " · using previously cached data" : ""}</p>}
      </div>

      <div>
        <div className="label flex items-center gap-1"><Lightbulb size={11} />Advice</div>
        <ul className="space-y-1 text-sm text-plum-600">{risk.advice.map((a) => <li key={a} className="flex gap-2"><span className="text-blush-400">✿</span>{a}</li>)}</ul>
      </div>
      <p className="text-[10px] text-plum-400">{p.kind}. Risk levels are statistical estimates from past reports, never a guarantee of safety.</p>
    </div>
  );
}
