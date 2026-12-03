import { useEffect } from "react";
import L from "leaflet";
import { useMap, useMapEvents } from "react-leaflet";
import { LEVEL_COLORS } from "../api";

// Tile provider is configured on the server (/api/config/map) and rendered by BaseMap.jsx.

export const dotIcon = (color, size = 16, ring = "#fff", pulse = false) =>
  L.divIcon({
    className: "",
    html: `<div style="position:relative;width:${size}px;height:${size}px">${pulse ? `<div style="position:absolute;inset:-8px;border-radius:50%;background:${color}33;animation:pulsering 1.8s infinite"></div>` : ""}<div style="position:absolute;inset:0;border-radius:50%;background:${color};border:3px solid ${ring};box-shadow:0 0 0 2px ${color}55,0 2px 6px #4b2f7855"></div></div>`,
    iconSize: [size, size], iconAnchor: [size / 2, size / 2],
  });

export const pinIcon = (emoji, bg = "#fff", size = 30) =>
  L.divIcon({
    className: "emoji-icon",
    html: `<div style="width:${size}px;height:${size}px;border-radius:50% 50% 50% 4px;transform:rotate(-45deg);background:${bg};box-shadow:0 3px 10px #4b2f7840;display:grid;place-items:center;border:2px solid #fff"><span style="transform:rotate(45deg);font-size:${size * 0.5}px">${emoji}</span></div>`,
    iconSize: [size, size], iconAnchor: [size / 2, size],
  });

export const resourceIcon = (type) => pinIcon(type === "police" ? "👮" : type === "hospital" ? "🏥" : "🚒", type === "police" ? "#e4d9fd" : type === "hospital" ? "#ffe9ef" : "#fdf8f0", 28);

/** Predicted risk grid drawn on a canvas renderer (thousands of cells stay fast). */
export function HeatLayer({ data, showLow = false, opacity = 0.5 }) {
  const map = useMap();
  useEffect(() => {
    if (!data) return;
    const renderer = L.canvas({ padding: 0.3 });
    const group = L.layerGroup();
    const [s0, w0] = data.origin;
    const cs = data.cell_size_deg;
    for (const [r, c, lv, sc] of data.cells) {
      if (!Number.isFinite(r) || !Number.isFinite(c) || !Number.isFinite(lv) || !Number.isFinite(sc) ||
          !Number.isFinite(s0 + r * cs) || !Number.isFinite(w0 + c * cs) ||
          s0 + r * cs < -90 || s0 + r * cs > 90 || w0 + c * cs < -180 || w0 + c * cs > 180) continue;
      if (lv === 0 && !showLow) continue;
      const s = s0 + r * cs, w = w0 + c * cs;
      L.rectangle([[s, w], [s + cs, w + cs]], {
        renderer, stroke: false, fillColor: data.colors[lv],
        fillOpacity: lv === 0 ? 0.12 : Math.min(0.8, opacity * (0.5 + sc / 100)), interactive: false,
      }).addTo(group);
    }
    group.addTo(map);
    return () => { group.remove(); };
  }, [data, showLow, opacity, map]);
  return null;
}

export function ClickCatcher({ onClick }) {
  useMapEvents({ click: (e) => onClick(e.latlng) });
  return null;
}

export function FlyTo({ center, zoom }) {
  const map = useMap();
  useEffect(() => { if (center) map.flyTo(center, zoom ?? map.getZoom(), { duration: 0.6 }); }, [center?.[0], center?.[1]]); // eslint-disable-line
  return null;
}

export function FitBounds({ points, deps }) {
  const map = useMap();
  useEffect(() => {
    if (points && points.length > 1) map.fitBounds(L.latLngBounds(points), { padding: [40, 40] });
  }, [deps ?? JSON.stringify(points?.slice(0, 2)), points?.length]); // eslint-disable-line
  return null;
}

export function InvalidateOnResize() {
  const map = useMap();
  useEffect(() => {
    const t = setTimeout(() => map.invalidateSize(), 250);
    const ro = new ResizeObserver(() => map.invalidateSize());
    ro.observe(map.getContainer());
    return () => { clearTimeout(t); ro.disconnect(); };
  }, [map]);
  return null;
}

export function Legend({ title = "Predicted risk", note = "AI prediction · ~550 m cells" }) {
  return (
    <div className="pointer-events-auto absolute bottom-3 left-3 z-[500] rounded-2xl bg-white/90 px-3 py-2 text-[11px] shadow-soft backdrop-blur">
      <div className="mb-1 font-semibold text-plum-700">{title}</div>
      {Object.entries(LEVEL_COLORS).map(([l, c]) => (
        <div key={l} className="flex items-center gap-2 text-plum-600"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: c }} />{l}</div>
      ))}
      <div className="mt-1 text-[10px] text-plum-400">{note}</div>
    </div>
  );
}
