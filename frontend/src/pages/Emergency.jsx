import { CircleCheck, Clock, Copy, ExternalLink, History, MapPin, Phone, ShieldAlert, Siren } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { TIPS } from "../tips.js";
import { api, fmtDateTime } from "../api";
import { useApp } from "../App.jsx";
import { useSafety } from "../components/Shell.jsx";
import { QuickTools } from "../components/SafetyTools.jsx";
import { DeliveryList, Empty, ErrorNote, Loading, Modal, Note, PageHeader } from "../components/ui.jsx";

export default function Emergency() {
  const { toast, geo } = useApp();
  const { openSOS, refreshStatus, startFakeCall } = useSafety();
  const [active, setActive] = useState(undefined);
  const [hist, setHist] = useState([]);
  const [helplines, setHelplines] = useState([]);
  const [detail, setDetail] = useState(null);
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    try {
      const [a, h] = await Promise.all([api("/emergency/active"), api("/emergency/history")]);
      setActive(a); setHist(h); setErr("");
    } catch (e) { setErr(e.message); setActive((x) => x ?? null); }
  }, []);
  useEffect(() => { load(); api("/helplines").then(setHelplines).catch(() => {}); const t = setInterval(load, 8000); return () => clearInterval(t); }, [load]);

  // keep the emergency link's location live while the emergency is active
  useEffect(() => {
    if (!active || !geo.loc || geo.loc.source !== "gps" || Date.now() - geo.loc.at > 60000) return;
    api(`/emergency/${active.id}/location`, { method: "POST", body: { lat: geo.loc.lat, lon: geo.loc.lon, accuracy_m: geo.loc.accuracy } }).catch(() => {});
  }, [active?.id, geo.loc?.lat, geo.loc?.lon]); // eslint-disable-line

  const resolve = async () => {
    try { const r = await api(`/emergency/${active.id}/resolve`, { method: "POST" }); toast(`Emergency closed. Contacts: ${r.delivery_text}.`, "ok"); load(); refreshStatus(); }
    catch (e) { toast(e.message, "danger"); }
  };
  const open = async (id) => { try { setDetail(await api(`/emergency/${id}/status`)); } catch (e) { toast(e.message, "danger"); } };

  return (
    <div>
      <PageHeader icon={Siren} art="sos" tone="serious" eyebrow="Help, in seconds" tips={TIPS.sos} title="Emergency SOS" subtitle="Alert trusted contacts with your live location and reach emergency services fast" />
      <ErrorNote onRetry={load}>{err}</ErrorNote>
      {active === undefined ? <Loading /> : (
        <div className="grid gap-5 lg:grid-cols-[1.1fr_1fr]">
          {active ? (
            <div className="card space-y-4 ring-4 ring-blush-200">
              <div className="flex items-center justify-between"><div className="card-title text-blush-700"><Siren size={20} />Emergency active</div><span className="chip-blush">#{active.id} · {active.trigger.replace("_", " ")}</span></div>
              <div className="grid grid-cols-2 gap-2 text-xs">
                <div className="rounded-2xl bg-blush-50 p-3"><div className="text-plum-400"><Clock size={11} className="inline" /> Started</div><b>{fmtDateTime(active.created_at)}</b></div>
                <div className="rounded-2xl bg-blush-50 p-3"><div className="text-plum-400"><MapPin size={11} className="inline" /> Location</div><b>{active.lat != null ? (geo.area?.label && geo.loc && Math.hypot((geo.loc.lat - active.lat) * 111000, (geo.loc.lon - active.lon) * 108000) < 300 ? geo.area.label : `${active.lat.toFixed(4)}, ${active.lon.toFixed(4)}`) : "unavailable"}</b><div className="text-[10px] text-plum-400">{active.location_source}</div></div>
              </div>
              <Note tone={active.delivery.reached ? "green" : "amber"} icon={active.delivery.reached ? CircleCheck : ShieldAlert}>
                Contacts: <b>{active.delivery_text}</b>.{!active.delivery.reached && " Nobody was reached automatically – call 112 or a trusted person now."}
              </Note>
              <a href="tel:112" className="btn-danger btn-lg w-full"><Phone size={18} />Call 112</a>
              {active.share_url && (
                <div>
                  <div className="label">Secure live emergency link (expires {fmtDateTime(active.share_expires_at)})</div>
                  <div className="break-all rounded-2xl bg-lavender-50 px-3 py-2 font-mono text-[11px]">{active.share_url}</div>
                  <div className="mt-2 flex gap-2"><button className="btn-outline btn-sm" onClick={() => { navigator.clipboard?.writeText(active.share_url); toast("Link copied"); }}><Copy size={12} />Copy</button>
                    <a href={active.share_url} target="_blank" rel="noreferrer" className="btn-outline btn-sm"><ExternalLink size={12} />Open</a></div>
                  {geo.loc?.source === "gps" && <p className="mt-1 text-[11px] text-emerald-700">Your live GPS position is updating this link.</p>}
                </div>
              )}
              <div className="label">Delivery status</div>
              <DeliveryList items={active.notifications} empty="No trusted contacts receive SOS alerts – add one in Trusted Contacts." />
              <button className="btn-success w-full" onClick={resolve}><CircleCheck size={16} />I'm safe – close the emergency</button>
            </div>
          ) : (
            <div className="card-tint flex flex-col items-center py-10 text-center">
              <p className="text-sm font-semibold text-plum-500">Press and hold to send an SOS</p>
              <button onClick={openSOS} aria-label="Open SOS" className="relative my-6 grid h-48 w-48 place-items-center rounded-full bg-gradient-to-br from-blush-500 to-blush-700 text-white shadow-sos transition hover:scale-105">
                <span className="absolute inset-0 animate-pulsering rounded-full bg-blush-400/40" />
                <span className="relative"><Siren className="mx-auto mb-1" size={36} /><span className="text-3xl font-black tracking-wider">SOS</span></span>
              </button>
              <ul className="max-w-sm space-y-1 text-left text-sm text-plum-600">
                <li>✿ Creates an emergency event with a timestamp</li>
                <li>✿ Shares your current GPS location via a secure, expiring link</li>
                <li>✿ Notifies your SOS contacts and shows real delivery status</li>
              </ul>
              <a href="tel:112" className="btn-outline mt-6"><Phone size={16} />Call 112 directly</a>
            </div>
          )}

          <div className="space-y-5">
            <QuickTools startFakeCall={startFakeCall} />
            <div className="card">
              <div className="card-title mb-3"><Phone size={18} className="text-lavender-500" />Emergency helplines</div>
              <div className="grid grid-cols-2 gap-2">
                {helplines.map((h) => (
                  <a key={h.number} href={`tel:${h.number}`} className="rounded-2xl bg-lavender-50 p-3 transition hover:bg-lavender-100">
                    <div className="text-xl font-bold text-lavender-700">{h.number}</div><div className="text-xs text-plum-500">{h.name}</div>
                  </a>
                ))}
              </div>
            </div>
            <div className="card">
              <div className="card-title mb-3"><History size={18} className="text-lavender-500" />Emergency history</div>
              {hist.length === 0 ? <Empty art="sos" title="No emergencies" text="Your SOS events will appear here." /> : (
                <ul className="divide-y divide-lavender-50">
                  {hist.map((e) => (
                    <li key={e.id}><button className="flex w-full items-center justify-between gap-2 py-2.5 text-left text-sm" onClick={() => open(e.id)}>
                      <div><div className="font-medium">#{e.id} · {e.trigger.replace("_", " ")}</div><div className="text-xs text-plum-400">{fmtDateTime(e.created_at)} · {e.delivery.delivered} confirmed · {e.delivery.reached}/{e.delivery.total} handed to provider</div></div>
                      <span className={e.status === "active" ? "chip-blush" : "chip-gray"}>{e.status}</span>
                    </button></li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      )}
      <Modal open={!!detail} onClose={() => setDetail(null)} title={detail ? `Emergency #${detail.id}` : ""} wide>
        {detail && (
          <div className="space-y-3 text-sm">
            <div className="grid grid-cols-2 gap-2 text-xs">
              <div><span className="text-plum-400">Created</span><br /><b>{fmtDateTime(detail.created_at)}</b></div>
              <div><span className="text-plum-400">Resolved</span><br /><b>{detail.resolved_at ? fmtDateTime(detail.resolved_at) : "–"}</b></div>
              <div><span className="text-plum-400">Trigger</span><br /><b>{detail.trigger}</b></div>
              <div><span className="text-plum-400">Location</span><br /><b>{detail.lat != null ? `${detail.lat.toFixed(4)}, ${detail.lon.toFixed(4)}` : "unavailable / purged"}</b></div>
            </div>
            <div className="rounded-2xl bg-lavender-50 p-3 text-xs text-plum-600">{detail.message}</div>
            <DeliveryList items={detail.notifications} />
          </div>
        )}
      </Modal>
    </div>
  );
}
