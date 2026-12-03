import { BrainCircuit, Database, FlaskConical, Gauge, Layers, Target, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { TIPS } from "../tips.js";
import { useApp } from "../App.jsx";
import { api, fmtDateTime, LEVEL_COLORS } from "../api";
import { Empty, ErrorNote, Loading, Note, PageHeader, RiskBadge, StatTile } from "../components/ui.jsx";

const tip = { contentStyle: { borderRadius: 16, border: "1px solid #e4d9fd", fontSize: 12 } };
const pct = (v) => (v == null ? "–" : `${(v * 100).toFixed(1)}%`);
const f3 = (v) => (v == null ? "–" : v.toFixed(3));

function ConfusionMatrix({ cm, levels }) {
  const max = Math.max(...cm.flat());
  return (
    <div className="overflow-x-auto">
      <table className="mx-auto text-center text-xs">
        <thead><tr><th className="p-1" /><th colSpan={levels.length} className="pb-2 text-[10px] font-semibold uppercase tracking-wide text-plum-400">Predicted</th></tr>
          <tr><th className="p-1 text-[10px] text-plum-400">Actual ↓</th>{levels.map((l) => <th key={l} className="px-2 pb-1 font-semibold text-plum-500">{l}</th>)}</tr></thead>
        <tbody>
          {cm.map((rowv, i) => (
            <tr key={i}><th className="pr-2 text-right font-semibold text-plum-500">{levels[i]}</th>
              {rowv.map((v, j) => {
                const a = v / max;
                return <td key={j} className="p-0.5"><div className="grid h-14 w-16 place-items-center rounded-xl text-sm font-bold sm:w-20"
                  style={{ background: i === j ? `rgba(116,71,189,${0.12 + a * 0.85})` : `rgba(249,138,168,${0.06 + a * 0.7})`, color: a > 0.5 ? "#fff" : "#472c46" }}>{v}</div></td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-center text-[11px] text-plum-400">Purple diagonal = correct predictions on held-out test cells.</p>
    </div>
  );
}

export default function ModelReport() {
  const { geo } = useApp();
  const [m, setM] = useState(null);
  const [err, setErr] = useState("");
  const [city, setCity] = useState(null);          // null = the city you are in
  useEffect(() => {
    setM(null); setErr("");
    const params = city ? { city } : geo.loc ? { lat: geo.loc.lat.toFixed(3), lon: geo.loc.lon.toFixed(3) } : {};
    api("/model/report", { params }).then(setM).catch((e) => setErr(e.message));
  }, [city, geo.loc ? geo.loc.lat.toFixed(1) : ""]); // eslint-disable-line
  const picker = m?.cities?.length > 1 && (
    <div className="mb-4 flex flex-wrap items-center gap-2 text-sm"><span className="text-plum-500">City model:</span>
      {m.cities.map((c) => <button key={c.key} className={(city || m.city_key) === c.key ? "chip" : "chip-gray"} onClick={() => setCity(c.key)}>
        {c.name}{c.status !== "ready" ? ` (${c.status.replace("_", " ")})` : ""}</button>)}</div>
  );
  if (err) return <ErrorNote>{err}</ErrorNote>;
  if (!m) return <Loading text="Loading model report…" />;
  if (m.status !== "trained")
    return (<div><PageHeader icon={BrainCircuit} art="model" tone="lilac" title="ML Model Report" />{picker}<Empty art="model" title={`${m.city || "Model"} – not trained or evaluated yet`} text={m.message} /></div>);

  const d = m.models[m.deployed];
  const levels = m.levels || ["Low", "Moderate", "High", "Critical"];
  const comparison = Object.entries(m.models).map(([name, r]) => ({ name: name.replace(" (history only)", ""), Accuracy: +(r.accuracy * 100).toFixed(1), "Macro F1": +(r.macro_f1 * 100).toFixed(1), "CV macro F1": m.cross_validation?.[name] ? +(m.cross_validation[name].macro_f1_mean * 100).toFixed(1) : null }));
  const imp = m.feature_importance.slice(0, 12).map((x) => ({ label: x.label, value: +x.mean_abs_shap.toFixed(4) })).reverse();
  const perClass = levels.map((l) => ({ level: l, Precision: +(m.deployed_classification_report[l].precision * 100).toFixed(1), Recall: +(m.deployed_classification_report[l].recall * 100).toFixed(1), F1: +(m.deployed_classification_report[l]["f1-score"] * 100).toFixed(1), support: m.deployed_classification_report[l].support }));
  const ds = m.dataset || {};

  return (
    <div className="space-y-5">
      <PageHeader icon={BrainCircuit} art="model" tone="lilac" eyebrow="Transparent AI" tips={TIPS.model} title="ML Model Report" subtitle="Live results from the trained model and its evaluation pipeline" actions={<span className="chip-green">Status: {m.engine_ready ? "trained & loaded" : "trained, not loaded"}</span>} />
      {picker}
      {m.warning && <Note tone="amber" icon={TriangleAlert}>{m.warning}</Note>}
      <Note tone={/SYNTHETIC/i.test(m.setup.data_note) ? "amber" : "lavender"} icon={Database}>{m.setup.data_note}{/SYNTHETIC/i.test(m.setup.data_note) && " Metrics show that the pipeline works on this dataset – they are not evidence of real-world accuracy."}</Note>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile icon={Layers} label="Model algorithm" value={m.deployed} hint={`best macro-F1: ${m.best_by_macro_f1}`} />
        <StatTile icon={Database} label="Dataset" value={`${(ds.incidents_total ?? 0).toLocaleString()} incidents`} hint={`${ds.rows_total?.toLocaleString()} cell×slot rows · ${ds.date_range?.join(" → ")}`} tone="blush" />
        <StatTile icon={FlaskConical} label="Features" value={ds.n_features} hint={`${m.setup.n_train.toLocaleString()} train / ${m.setup.n_test.toLocaleString()} test rows`} tone="cream" />
        <StatTile icon={Gauge} label="Model version" value={<span className="text-sm">{m.model_version}</span>} hint={`trained ${fmtDateTime(m.trained_at)} · ${m.training_seconds}s`} tone="green" />
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {[["Accuracy", d.accuracy], ["Precision (macro)", d.precision_macro], ["Recall (macro)", d.recall_macro], ["F1-score (macro)", d.macro_f1], ["ROC-AUC (OvR)", d.roc_auc_ovr]].map(([l, v]) => (
          <div key={l} className="card-tint p-4 text-center"><div className="text-xs font-medium text-plum-400">{l}</div><div className="text-3xl font-bold text-lavender-700">{pct(v)}</div><div className="text-[10px] text-plum-400">held-out test cells</div></div>
        ))}
      </div>

      <div className="card">
        <div className="card-title mb-2"><Target size={18} className="text-lavender-500" />Training & evaluation setup</div>
        <div className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
          <div><span className="text-plum-400">Task: </span>{m.setup.task}</div>
          <div><span className="text-plum-400">Features from: </span>{m.setup.features_window} · <span className="text-plum-400">label period: </span>{m.setup.label_period}</div>
          <div><span className="text-plum-400">Test split: </span>{m.setup.split}</div>
          <div><span className="text-plum-400">Validation: </span>{m.setup.validation}</div>
          <div><span className="text-plum-400">Class counts: </span>{Object.entries(m.setup.class_counts).map(([k, v]) => `${k} ${v}`).join(" · ")}</div>
          <div><span className="text-plum-400">Quadratic kappa: </span>{f3(d.kappa_quadratic)} · <span className="text-plum-400">weighted F1: </span>{f3(d.weighted_f1)}</div>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <div className="card"><div className="card-title mb-2">Model comparison</div>
          <ResponsiveContainer height={260}><BarChart data={comparison}><CartesianGrid stroke="#f1ebff" vertical={false} /><XAxis dataKey="name" tick={{ fontSize: 10 }} /><YAxis domain={[0, 100]} tick={{ fontSize: 10 }} unit="%" /><Tooltip {...tip} /><Legend wrapperStyle={{ fontSize: 11 }} />
            <Bar dataKey="Accuracy" fill="#d2bffa" radius={[6, 6, 0, 0]} /><Bar dataKey="Macro F1" fill="#7447bd" radius={[6, 6, 0, 0]} /><Bar dataKey="CV macro F1" fill="#f98aa8" radius={[6, 6, 0, 0]} /></BarChart></ResponsiveContainer>
          <div className="overflow-x-auto"><table className="table-soft mt-2 text-xs"><thead><tr><th>Model</th><th>Acc</th><th>Prec</th><th>Rec</th><th>F1</th><th>AUC</th><th>CV F1 (±sd)</th></tr></thead>
            <tbody>{Object.entries(m.models).map(([n, r]) => <tr key={n} className={n === m.deployed ? "font-semibold text-lavender-800" : ""}><td>{n}{n === m.deployed && " ★"}</td><td>{f3(r.accuracy)}</td><td>{f3(r.precision_macro)}</td><td>{f3(r.recall_macro)}</td><td>{f3(r.macro_f1)}</td><td>{f3(r.roc_auc_ovr)}</td>
              <td>{m.cross_validation?.[n] ? `${f3(m.cross_validation[n].macro_f1_mean)} ±${f3(m.cross_validation[n].macro_f1_std)}` : "–"}</td></tr>)}</tbody></table></div>
        </div>
        <div className="card"><div className="card-title mb-3">Confusion matrix – {m.deployed}</div><ConfusionMatrix cm={m.deployed_confusion_matrix} levels={levels} /></div>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <div className="card"><div className="card-title mb-2">Feature importance (mean |SHAP|)</div>
          <ResponsiveContainer height={380}><BarChart data={imp} layout="vertical" margin={{ left: 10 }}><XAxis type="number" tick={{ fontSize: 10 }} /><YAxis type="category" dataKey="label" width={220} tick={{ fontSize: 10 }} /><Tooltip {...tip} />
            <Bar dataKey="value" radius={[0, 6, 6, 0]}>{imp.map((_, i) => <Cell key={i} fill={i > imp.length - 4 ? "#7447bd" : "#b99cf4"} />)}</Bar></BarChart></ResponsiveContainer></div>
        <div className="card"><div className="card-title mb-2">Per-class performance</div>
          <ResponsiveContainer height={240}><BarChart data={perClass}><CartesianGrid stroke="#f1ebff" vertical={false} /><XAxis dataKey="level" tick={{ fontSize: 11 }} /><YAxis domain={[0, 100]} tick={{ fontSize: 10 }} unit="%" /><Tooltip {...tip} /><Legend wrapperStyle={{ fontSize: 11 }} />
            <Bar dataKey="Precision" fill="#d2bffa" radius={[6, 6, 0, 0]} /><Bar dataKey="Recall" fill="#f98aa8" radius={[6, 6, 0, 0]} /><Bar dataKey="F1" fill="#7447bd" radius={[6, 6, 0, 0]} /></BarChart></ResponsiveContainer>
          <table className="table-soft text-xs"><thead><tr><th>Class</th><th>Precision</th><th>Recall</th><th>F1</th><th>Support</th></tr></thead>
            <tbody>{perClass.map((r) => <tr key={r.level}><td><RiskBadge level={r.level} /></td><td>{r.Precision}%</td><td>{r.Recall}%</td><td>{r.F1}%</td><td>{r.support}</td></tr>)}</tbody></table></div>
      </div>

      <div className="card"><div className="card-title mb-2">Prediction examples (held-out test cells)</div>
        <div className="overflow-x-auto"><table className="table-soft text-xs"><thead><tr><th>Location</th><th>Slot</th><th>Past incidents ~800 m</th><th>Actual</th><th>Predicted</th><th>Confidence</th><th>Probabilities</th></tr></thead>
          <tbody>{(m.prediction_examples || []).map((e, i) => (
            <tr key={i}><td>{e.lat}, {e.lon}</td><td className="capitalize">{e.time_of_day} / {e.day_type}</td><td>{e.past_incidents_800m}</td><td><RiskBadge level={e.actual} /></td><td><RiskBadge level={e.predicted} />{e.actual === e.predicted ? " ✓" : ""}</td><td>{pct(e.confidence)}</td>
              <td><div className="flex h-2 w-28 overflow-hidden rounded-full">{Object.entries(e.probabilities).map(([k, v]) => <div key={k} style={{ width: `${v * 100}%`, background: LEVEL_COLORS[k] }} />)}</div></td></tr>
          ))}</tbody></table></div></div>

      <div className="card"><div className="card-title mb-2">Features used ({ds.n_features})</div>
        <div className="flex flex-wrap gap-1.5">{(ds.features || []).map((f) => <span key={f.feature} className="chip-gray" title={f.feature}>{f.label}</span>)}</div></div>
    </div>
  );
}
