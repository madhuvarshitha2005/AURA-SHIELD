import { LocateFixed, MapPin, Search, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Marker } from "react-leaflet";
import BaseMap from "./BaseMap.jsx";
import { api, areaName, CITY_CENTER, searchPlaces } from "../api";
import { useApp } from "../App.jsx";
import { ClickCatcher, dotIcon } from "./MapBits.jsx";
import { Modal, Note, Spinner } from "./ui.jsx";

/**
 * Type-ahead place search (MapTiler / Photon, limited to India, ranked around your position).
 * A preset value such as "My location · Kukatpally" is only a label: it is never sent as a search query –
 * searching starts when you type.
 */
export function PlaceSearch({ placeholder = "Search an area, street or landmark…", onPick, near, autoFocus, value, onUseMyLocation }) {
  const [q, setQ] = useState(value || "");
  const [typed, setTyped] = useState(false);
  const [res, setRes] = useState([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(false);
  const ctrl = useRef(null);
  const input = useRef(null);

  useEffect(() => { setQ(value || ""); setTyped(false); }, [value]);
  useEffect(() => {
    if (!open || !typed || q.trim().length < 3) { setRes([]); setErr(""); return; }
    const t = setTimeout(async () => {
      ctrl.current?.abort();
      ctrl.current = new AbortController();
      setBusy(true); setErr("");
      try {
        const r = await searchPlaces(q.trim(), near, ctrl.current.signal);
        setRes(r);
        if (!r.length) setErr(`No places in India match "${q.trim()}". Try an area, street or landmark name.`);
      } catch (e) { if (e.name !== "AbortError") { setErr(e.message); setRes([]); } }
      setBusy(false);
    }, 350);
    return () => clearTimeout(t);
  }, [q, open, typed]); // eslint-disable-line

  const showMine = open && onUseMyLocation && near;
  return (
    <div className="relative">
      <Search size={16} className="pointer-events-none absolute left-4 top-1/2 -translate-y-1/2 text-plum-300" />
      <input ref={input} className="input pl-10 pr-9" value={q} placeholder={placeholder} autoFocus={autoFocus} aria-label={placeholder}
        onChange={(e) => { setQ(e.target.value); setTyped(true); setOpen(true); }}
        onFocus={(e) => { setOpen(true); if (!typed && value) e.target.select(); }}      // typing replaces the preset label
        onBlur={() => setTimeout(() => setOpen(false), 200)} />
      <div className="absolute right-3 top-1/2 -translate-y-1/2">{busy ? <Spinner size={15} /> : q && <button type="button" onClick={() => { setQ(""); setRes([]); setTyped(true); input.current?.focus(); }} aria-label="Clear"><X size={15} className="text-plum-300" /></button>}</div>
      {open && (res.length > 0 || err || showMine) && (
        <div className="absolute z-[1000] mt-1.5 max-h-80 w-full overflow-y-auto rounded-2xl border border-lavender-100 bg-white shadow-soft">
          {showMine && (
            <button type="button" className="flex w-full items-center gap-2 border-b border-lavender-50 px-4 py-2.5 text-left hover:bg-lavender-50"
              onMouseDown={(e) => e.preventDefault()} onClick={() => { onUseMyLocation(); setOpen(false); setTyped(false); }}>
              <LocateFixed size={15} className="shrink-0 text-emerald-600" /><span className="text-sm font-semibold text-emerald-700">Use my current location</span>
            </button>
          )}
          {err && <div className="px-4 py-3 text-xs text-blush-600">{err}</div>}
          {res.map((r) => (
            <button type="button" key={`${r.lat},${r.lon}`} className="flex w-full items-start gap-2 px-4 py-2.5 text-left hover:bg-lavender-50"
              onMouseDown={(e) => e.preventDefault()} onClick={() => { onPick(r); setQ(r.name); setTyped(false); setOpen(false); }}>
              <MapPin size={15} className="mt-0.5 shrink-0 text-lavender-500" />
              <span className="grow"><span className="block text-sm font-medium text-plum-700">{r.name}</span><span className="block text-xs text-plum-400">{r.sub}</span></span>
              {r.distance_km != null && <span className="shrink-0 text-[11px] text-plum-400">{r.distance_km < 1 ? `${Math.round(r.distance_km * 1000)} m` : `${r.distance_km.toFixed(r.distance_km < 10 ? 1 : 0)} km`}</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Pick a location manually (clearly labelled as manual, never presented as GPS). */
export function ManualPicker({ open, onClose }) {
  const { geo } = useApp();
  const [p, setP] = useState(geo.manual || null);
  return (
    <Modal open={open} onClose={onClose} title="Set location manually" wide>
      <p className="mb-3 text-sm text-plum-500">Search for a place or tap the map. This is labelled "manual" everywhere and is not treated as GPS.</p>
      <PlaceSearch onPick={(r) => setP({ lat: r.lat, lon: r.lon, label: r.name })} near={geo.gps || geo.loc} />
      <div className="mt-3 h-72">
        <BaseMap center={p ? [p.lat, p.lon] : geo.loc ? [geo.loc.lat, geo.loc.lon] : CITY_CENTER} zoom={13} className="h-full w-full" showUser={false} preferCanvas={false}>
          <ClickCatcher onClick={({ lat, lng }) => {
            setP({ lat, lon: lng, label: `${lat.toFixed(4)}, ${lng.toFixed(4)}` });
            areaName(lat, lng).then((a) => { if (a.status === "ok") setP((x) => (x && x.lat === lat ? { ...x, label: a.label } : x)); }).catch(() => {});
          }} />
          {p && <Marker position={[p.lat, p.lon]} icon={dotIcon("#9f7aea", 18)} />}
        </BaseMap>
      </div>
      {p && <p className="mt-2 text-sm text-plum-600"><MapPin size={13} className="mr-1 inline text-lavender-500" />{p.label}</p>}
      <div className="mt-4 flex flex-wrap gap-2">
        <button className="btn-primary" disabled={!p} onClick={() => { geo.setManual(p); onClose(); }}>Use this location</button>
        {geo.manual && <button className="btn-outline" onClick={() => { geo.setManual(null); onClose(); }}>Clear manual location</button>}
      </div>
    </Modal>
  );
}

/** Inline prompt shown when no location is available. */
export function LocationPrompt({ compact = false }) {
  const { user, geo, refreshUser, toast } = useApp();
  const [picker, setPicker] = useState(false);
  const enable = async () => {
    const ok = await geo.request();
    if (ok && !user.location_consent) {
      try { await api("/me/settings", { method: "PATCH", body: { location_consent: true } }); await refreshUser(); }
      catch (e) { toast(`Could not save location permission: ${e.message}`, "danger"); }
    }
    if (!ok) toast("Location access was blocked. Allow it in your browser's site settings, or set a location manually.", "warn", 9000);
  };
  return (
    <div className={compact ? "" : "card-tint"}>
      {!compact && <div className="card-title mb-1"><LocateFixed size={18} className="text-lavender-500" />Location is off</div>}
      <p className="text-sm text-plum-500">Allow location to see the predicted risk around you, nearby police & hospitals, and to share it in an emergency.</p>
      {geo.perm === "denied" && <div className="mt-2"><Note tone="amber">Location is blocked in your browser settings for this site.</Note></div>}
      <div className="mt-3 flex flex-wrap gap-2">
        <button className="btn-primary btn-sm" onClick={enable}><LocateFixed size={14} />Use my GPS</button>
        <button className="btn-outline btn-sm" onClick={() => setPicker(true)}><MapPin size={14} />Set manually</button>
      </div>
      <ManualPicker open={picker} onClose={() => setPicker(false)} />
    </div>
  );
}
