import { Clock, MapPin, Phone, Siren } from "lucide-react";
import { useEffect, useState } from "react";
import { Marker, Polyline } from "react-leaflet";
import BaseMap from "../components/BaseMap.jsx";
import { useParams } from "react-router-dom";
import { fmtTime, timeAgo } from "../api";
import { dotIcon, FitBounds, FlyTo, pinIcon } from "../components/MapBits.jsx";
import { Brand, Loading, RiskBadge } from "../components/ui.jsx";

/** Public, token-gated live view for trusted contacts (no login). */
export default function Share() {
  const { token } = useParams();
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    const load = async () => {
      try {
        const r = await fetch(`/api/share/${encodeURIComponent(token)}`);
        const j = await r.json().catch(() => ({}));
        if (!r.ok) { setErr(j.detail || "This link is no longer available."); setD(null); return; }
        setD(j); setErr("");
      } catch { setErr("Could not reach AURA-SHIELD."); }
    };
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [token]);

  if (err) return (
    <div className="grid min-h-screen place-items-center bg-aura-gradient p-6 text-center">
      <div className="max-w-sm rounded-4xl bg-white/90 p-8 shadow-glow"><Brand /><p className="mt-5 text-plum-600">{err}</p><p className="mt-2 text-xs text-plum-400">Live links stop working when the journey or emergency ends, when they expire, or when the person turns sharing off.</p></div>
    </div>
  );
  if (!d) return <div className="min-h-screen bg-aura-gradient"><Loading /></div>;
  const pos = d.last_location?.lat != null ? [d.last_location.lat, d.last_location.lon] : null;
  const emergency = d.kind === "emergency" || d.escalation_level >= 3;

  return (
    <div className="min-h-screen bg-aura-gradient">
      <header className="flex items-center justify-between px-5 py-4"><Brand /><span className="chip-gray">Contact view</span></header>
      <div className="mx-auto grid max-w-6xl gap-5 px-4 pb-10 lg:grid-cols-[1fr_360px]">
        <div className="h-[60vh] overflow-hidden rounded-4xl shadow-soft lg:h-[75vh]">
          {pos ? (
            <BaseMap center={pos} zoom={15} className="h-full w-full" showUser={false} preferCanvas={false}>
              {d.route?.length > 1 && <Polyline positions={d.route} pathOptions={{ color: "#7447bd", weight: 5, opacity: .7 }} />}
              {d.destination_point && <Marker position={d.destination_point} icon={pinIcon("🏁", "#ffe9ef", 32)} />}
              <Marker position={pos} icon={dotIcon(emergency ? "#d93f6a" : "#7447bd", 22, "#fff", true)} />
              {d.route?.length > 1 ? <FitBounds points={[d.route[0], d.route[d.route.length - 1], pos]} deps={token} /> : <FlyTo center={pos} zoom={16} />}
            </BaseMap>
          ) : <div className="grid h-full place-items-center bg-white/70 text-plum-400">Location not available</div>}
        </div>
        <aside className="space-y-4">
          <div className={`card ${emergency ? "ring-4 ring-blush-200" : ""}`}>
            {emergency ? <div className="mb-2 flex items-center gap-2 text-lg font-bold text-blush-600"><Siren />{d.name} needs help</div>
              : <div className="mb-2 font-display text-xl font-semibold">{d.name} is on the way{d.destination ? ` to ${d.destination}` : ""}</div>}
            <div className="space-y-2 text-sm text-plum-600">
              {d.last_location && <div className="flex items-center gap-2"><MapPin size={15} className="text-lavender-500" /><span>{d.area && <b className="text-plum-800">Near {d.area} · </b>}Last update {timeAgo(d.last_location.at)} ({d.precision} location)</span></div>}
              {d.location_source && d.location_source !== "gps" && <div className="rounded-2xl bg-amber-50 p-2 text-xs text-amber-800">⚠ This position is a {d.location_source === "simulated" ? "TEST / simulated" : "manually chosen"} location, not a live GPS fix.</div>}
              {d.eta_at && !emergency && <div className="flex items-center gap-2"><Clock size={15} className="text-lavender-500" />ETA {fmtTime(d.eta_at)} · {Math.round(d.progress_pct || 0)}% of the way</div>}
              {d.risk_level && <div className="flex items-center gap-2">Current area: <RiskBadge level={d.risk_level} /></div>}
              {d.next_checkin_due && <div>Next check-in due {fmtTime(d.next_checkin_due)}</div>}
              {d.note && <div className="rounded-2xl bg-blush-50 p-2">Note: {d.note}</div>}
              {d.expires_at && <div className="text-xs text-plum-400">This link expires {fmtTime(d.expires_at)}.</div>}
            </div>
          </div>
          {d.alerts?.length > 0 && <div className="card"><div className="label">Recent alerts</div>{d.alerts.map((a, i) => <div key={i} className="mb-1.5 rounded-2xl bg-blush-50 px-3 py-2 text-xs text-blush-700">{fmtTime(a.created_at)} · {a.message}</div>)}</div>}
          <div className="card"><div className="label">If you're worried</div>
            <div className="grid grid-cols-2 gap-2">{d.helplines.slice(0, 4).map((h) => <a key={h.number} href={`tel:${h.number}`} className="rounded-2xl bg-lavender-50 p-2.5 text-center"><div className="font-bold text-lavender-700"><Phone size={12} className="mr-1 inline" />{h.number}</div><div className="text-[10px] text-plum-500">{h.name}</div></a>)}</div></div>
        </aside>
      </div>
    </div>
  );
}
