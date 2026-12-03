/*
 * BaseMap - the single map component used by every page.
 *  - tile provider comes from the server (/api/config/map, keys from backend/.env - never hard-coded)
 *  - explicit states: loading, loaded, provider unavailable (with real HTTP status, tile requests stopped),
 *    API configuration missing, network disconnected
 *  - user location states: permission required, locating, unavailable, timeout, inaccurate, outdated
 *  - draws the user's real GPS position (marker + accuracy circle); never a fixed or default location
 */
import { CircleAlert, CloudOff, KeyRound, LoaderCircle, LocateFixed, MapPinOff, RefreshCw, Satellite, WifiOff } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Circle, MapContainer, Marker, Popup, TileLayer, useMap } from "react-leaflet";
import { CITY_CENTER, getMapConfig } from "../api";
import { useApp } from "../App.jsx";
import { dotIcon, InvalidateOnResize } from "./MapBits.jsx";
import { useNow } from "./ui.jsx";

const FAIL_THRESHOLD = 6;          // tile errors before we stop requesting and explain
const INACCURATE_M = 100;
const STALE_MS = 60_000;

function useOnline() {
  const [on, setOn] = useState(typeof navigator === "undefined" ? true : navigator.onLine);
  useEffect(() => {
    const up = () => setOn(true), down = () => setOn(false);
    window.addEventListener("online", up); window.addEventListener("offline", down);
    return () => { window.removeEventListener("online", up); window.removeEventListener("offline", down); };
  }, []);
  return on;
}

async function probeTile(url, sub) {
  // fetch one representative tile to learn the real HTTP status (img errors don't expose it)
  const u = url.replace("{s}", (sub || "a")[0]).replace("{z}", "12").replace("{x}", "2925").replace("{y}", "1898").replace("{r}", "");
  try {
    const r = await fetch(u, { mode: "cors", cache: "no-store", referrerPolicy: "strict-origin-when-cross-origin" });
    return r.ok ? { ok: true } : { ok: false, status: r.status };
  } catch {
    return { ok: false, status: null };
  }
}

function Panel({ icon: Icon, tone = "lavender", title, children, action }) {
  const tones = { lavender: "border-lavender-200 text-lavender-900", amber: "border-amber-200 text-amber-900", blush: "border-blush-200 text-blush-800" };
  return (
    <div role="status" className={`pointer-events-auto max-w-sm rounded-2xl border bg-white/95 px-4 py-3 text-xs shadow-soft backdrop-blur ${tones[tone]}`}>
      <div className="flex items-start gap-2">
        <Icon size={16} className="mt-0.5 shrink-0" />
        <div className="min-w-0"><div className="text-sm font-semibold">{title}</div><div className="mt-0.5 leading-relaxed opacity-90">{children}</div>
          {action && <div className="mt-2">{action}</div>}</div>
      </div>
    </div>
  );
}

export function useMapProvider() {
  const [cfg, setCfg] = useState(null);
  const [err, setErr] = useState(null);
  const load = useCallback(() => { setErr(null); getMapConfig().then(setCfg).catch((e) => setErr(e.message)); }, []);
  useEffect(() => { load(); }, [load]);
  return { cfg, err, reload: load };
}

export function UserLocationLayer() {
  const { geo } = useApp();
  const l = geo.loc;
  if (!l) return null;
  const gps = l.source === "gps";
  return (
    <>
      {gps && l.accuracy > 0 && <Circle center={[l.lat, l.lon]} radius={l.accuracy} pathOptions={{ color: "#7447bd", weight: 1, fillColor: "#9f7aea", fillOpacity: 0.1 }} interactive={false} />}
      <Marker position={[l.lat, l.lon]} icon={dotIcon(gps ? "#7447bd" : "#f59e0b", 18, "#fff", gps)} zIndexOffset={1000} title="Your location" alt="Your location">
        <Popup>
          <b>{gps ? "You are here (device GPS)" : "Manual location"}</b><br />
          {geo.area && <>{geo.area.detail}<br /></>}
          {l.lat.toFixed(5)}, {l.lon.toFixed(5)}
          {gps && <><br />Accuracy ±{Math.round(l.accuracy)} m<br />Fix at {new Date(l.at).toLocaleTimeString()}</>}
        </Popup>
      </Marker>
    </>
  );
}

/** Fly to the first location fix if the map opened before GPS was known (otherwise it would stay on the
 *  fallback city centre), and offer a "My location" button that re-centres on the live position. */
function FollowUser({ fixedCenter }) {
  const { geo } = useApp();
  const map = useMap();
  const done = useRef(false);
  const openedWithCenter = useRef(fixedCenter);         // only follow if the map opened without a real position
  useEffect(() => {
    if (done.current || openedWithCenter.current || !geo.loc) return;
    done.current = true;
    const c = map.getCenter();
    if (Math.hypot(c.lat - geo.loc.lat, c.lng - geo.loc.lon) > 0.002) map.flyTo([geo.loc.lat, geo.loc.lon], Math.max(map.getZoom(), 14), { duration: 0.8 });
  }, [geo.loc, map]);
  if (!geo.loc) return null;
  return (
    <div className="leaflet-bottom leaflet-right" style={{ marginBottom: 28 }}>
      <div className="leaflet-control">
        <button type="button" title="My location" aria-label="Centre map on my location"
          onClick={() => map.flyTo([geo.loc.lat, geo.loc.lon], Math.max(map.getZoom(), 16), { duration: 0.6 })}
          className="grid h-10 w-10 place-items-center rounded-xl bg-white text-lavender-700 shadow-soft ring-1 ring-lavender-100 hover:bg-lavender-50">
          <LocateFixed size={18} />
        </button>
      </div>
    </div>
  );
}

export default function BaseMap({ center, zoom = 13, className = "", children, preferCanvas = true, showUser = true, locationHint = showUser }) {
  const { geo } = useApp();
  const { cfg, err: cfgErr, reload } = useMapProvider();
  const online = useOnline();
  const now = useNow(5000);
  const [tiles, setTiles] = useState({ state: "loading", loaded: 0, errors: 0, status: null });
  const [attempt, setAttempt] = useState(0);
  const counters = useRef({ loaded: 0, errors: 0 });

  useEffect(() => { counters.current = { loaded: 0, errors: 0 }; setTiles({ state: "loading", loaded: 0, errors: 0, status: null }); }, [cfg?.tile_url, attempt]);

  const onTileLoad = () => {
    counters.current.loaded += 1;
    if (counters.current.loaded === 1) setTiles((t) => ({ ...t, state: "loaded" }));
  };
  const onTileError = async () => {
    counters.current.errors += 1;
    if (counters.current.loaded === 0 && counters.current.errors === FAIL_THRESHOLD) {
      const p = await probeTile(cfg.tile_url, cfg.subdomains);
      setTiles({ state: "failed", loaded: 0, errors: counters.current.errors, status: p.status });   // TileLayer unmounts -> no more requests
    }
  };

  // ---- provider state
  let providerPanel = null;
  if (!online) providerPanel = <Panel icon={WifiOff} tone="amber" title="Network disconnected">The map and live tracking need an internet connection. Reconnect and the map will reload.</Panel>;
  else if (cfgErr) providerPanel = <Panel icon={CloudOff} tone="blush" title="Map configuration unavailable" action={<button className="btn-outline btn-sm" onClick={reload}><RefreshCw size={12} />Retry</button>}>{cfgErr}</Panel>;
  else if (cfg && cfg.status !== "ok") providerPanel = (
    <Panel icon={KeyRound} tone="amber" title="Map API configuration missing">
      {cfg.message}{cfg.required_env && <> Example: <code className="rounded bg-amber-50 px-1">{cfg.required_env}=your_key</code></>}
    </Panel>);
  else if (tiles.state === "failed") providerPanel = (
    <Panel icon={CircleAlert} tone="blush" title={`Map provider unavailable${tiles.status ? ` (HTTP ${tiles.status})` : ""}`}
      action={<button className="btn-outline btn-sm" onClick={() => setAttempt((a) => a + 1)}><RefreshCw size={12} />Retry map tiles</button>}>
      {tiles.status === 403 ? `${cfg.label} refused the tile requests (access blocked). ` : tiles.status === 401 ? `${cfg.label} rejected the API key. ` : tiles.status === 429 ? `${cfg.label} is rate-limiting requests. ` : `${cfg.label} could not be reached. `}
      Tile requests were stopped. Overlays below still work. Administrators can switch provider with <code className="rounded bg-blush-50 px-1">AURA_MAP_PROVIDER</code> / <code className="rounded bg-blush-50 px-1">MAPTILER_API_KEY</code>.
    </Panel>);

  // ---- location state
  let locPanel = null;
  if (locationHint) {
    const l = geo.loc;
    if (geo.perm === "unsupported") locPanel = <Panel icon={MapPinOff} tone="amber" title="Location unavailable">This browser does not support geolocation.</Panel>;
    else if (geo.perm === "denied") locPanel = <Panel icon={MapPinOff} tone="amber" title="Location permission required">Location is blocked for this site. Allow it in the browser's site settings to show where you are.</Panel>;
    else if (!l && geo.errorCode === 3) locPanel = <Panel icon={Satellite} tone="amber" title="Location timed out">No GPS fix yet – move near a window or open sky. Retrying automatically.</Panel>;
    else if (!l && geo.errorCode === 2) locPanel = <Panel icon={Satellite} tone="amber" title="Location unavailable">The device could not determine its position.</Panel>;
    else if (!l) locPanel = <Panel icon={LocateFixed} title="Location permission required" action={<button className="btn-primary btn-sm" onClick={() => geo.request()}><LocateFixed size={12} />Use my location</button>}>Allow location to see your real position on the map.</Panel>;
    else if (l.source === "gps" && now - l.at > STALE_MS) locPanel = <Panel icon={Satellite} tone="amber" title="Location may be outdated">Last GPS fix {Math.round((now - l.at) / 1000)} s ago – waiting for a fresh reading.</Panel>;
    else if (l.source === "gps" && l.accuracy > INACCURATE_M) locPanel = <Panel icon={Satellite} tone="amber" title="Location is approximate">Accuracy is ±{Math.round(l.accuracy)} m, so the marker may be off. On a laptop or desktop the position comes from Wi-Fi; a phone with GPS is usually accurate to 5–15 m outdoors.</Panel>;
  }

  const showTiles = online && cfg?.status === "ok" && cfg.tile_url && tiles.state !== "failed";
  const c = center || (geo.loc ? [geo.loc.lat, geo.loc.lon] : CITY_CENTER);
  return (
    <div className={`relative overflow-hidden rounded-4xl bg-lavender-50 ${className}`}>
      <MapContainer center={c} zoom={zoom} maxZoom={cfg?.max_zoom || 19} className="aura-map h-full w-full" preferCanvas={preferCanvas} zoomControl>
        {showTiles && (
          <TileLayer key={`${cfg.tile_url}#${attempt}`} url={cfg.tile_url} attribution={cfg.attribution} subdomains={cfg.subdomains}
            maxZoom={cfg.max_zoom} referrerPolicy="strict-origin-when-cross-origin"
            eventHandlers={{ tileload: onTileLoad, tileerror: onTileError }} />
        )}
        {showUser && <UserLocationLayer />}
        {showUser && <FollowUser fixedCenter={!!center} />}
        {children}
        <InvalidateOnResize />
      </MapContainer>
      <div className="pointer-events-none absolute inset-x-3 top-3 z-[600] flex flex-col items-center gap-2">
        {showTiles && tiles.state === "loading" && (
          <div role="status" className="flex items-center gap-2 rounded-full bg-white/95 px-4 py-1.5 text-xs font-medium text-plum-600 shadow-soft"><LoaderCircle size={13} className="animate-spin text-lavender-500" />Loading map…</div>
        )}
        {!cfg && !cfgErr && online && <div role="status" className="rounded-full bg-white/95 px-4 py-1.5 text-xs text-plum-600 shadow-soft">Loading map configuration…</div>}
        {providerPanel}
        {locPanel}
      </div>
      {showTiles && tiles.state === "loaded" && <span className="sr-only" role="status">Map loaded</span>}
      {showTiles && tiles.state === "loaded" && !cfg.production_ready && cfg.note && (
        <div className="pointer-events-none absolute bottom-6 right-3 z-[500] hidden max-w-[220px] rounded-xl bg-white/85 px-2.5 py-1.5 text-[10px] text-plum-500 shadow-sm md:block" title={cfg.note}>
          Basemap: {cfg.label} (development tier)
        </div>
      )}
    </div>
  );
}
