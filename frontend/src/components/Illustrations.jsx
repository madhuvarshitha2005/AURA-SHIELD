/*
 * AURA-SHIELD illustration library - original, hand-built flat SVG artwork.
 * Palette: violet / lavender / blush / lilac / cream with a warm gold accent.
 * Every component uses React useId() so gradients never collide when the same art appears twice.
 */
import { useId } from "react";

const uid = () => useId().replace(/:/g, ""); // eslint-disable-line react-hooks/rules-of-hooks

/* ------------------------------------------------------------------ motifs */
export function Butterfly({ size = 28, className = "", color = "#f98aa8", accent = "#fff", style }) {
  return (
    <svg viewBox="0 0 40 32" width={size} height={size * 0.8} className={className} style={style} aria-hidden="true">
      <path d="M19 15C14 4 4 1 2 6c-2 5 5 9 11 9.5C7 17 3 22 6 26c3 4 9 0 13-9z" fill={color} />
      <path d="M21 15C26 4 36 1 38 6c2 5-5 9-11 9.5 6 1.5 10 6.5 7 10.5-3 4-9 0-13-9z" fill={color} opacity=".85" />
      <circle cx="9" cy="8.5" r="2.2" fill={accent} opacity=".7" /><circle cx="31" cy="8.5" r="2.2" fill={accent} opacity=".7" />
      <rect x="19.1" y="9" width="1.8" height="15" rx=".9" fill="#4b2f78" />
      <path d="M20 9c-1-3-3-5-5-6M20 9c1-3 3-5 5-6" stroke="#4b2f78" strokeWidth=".9" fill="none" strokeLinecap="round" />
    </svg>
  );
}

export function Flower({ size = 26, className = "", petal = "#fdb3c7", center = "#f6c97a", style }) {
  return (
    <svg viewBox="0 0 40 40" width={size} height={size} className={className} style={style} aria-hidden="true">
      {[0, 72, 144, 216, 288].map((a) => <ellipse key={a} cx="20" cy="10" rx="6.5" ry="9.5" fill={petal} transform={`rotate(${a} 20 20)`} />)}
      <circle cx="20" cy="20" r="5.5" fill={center} /><circle cx="18.5" cy="18.5" r="1.6" fill="#fff" opacity=".7" />
    </svg>
  );
}

export function Sprig({ className = "", color = "#b99cf4", style, width, height }) {
  return (
    <svg viewBox="0 0 120 60" width={width} height={height} className={className} style={style} aria-hidden="true">
      <path d="M4 54C30 46 60 30 116 6" stroke={color} strokeWidth="2" fill="none" strokeLinecap="round" />
      {[[22, 46, -30], [40, 38, -40], [58, 30, -35], [76, 22, -45], [94, 14, -40]].map(([x, y, r], i) => (
        <g key={i}>
          <ellipse cx={x} cy={y - 7} rx="4" ry="9" fill={color} opacity=".75" transform={`rotate(${r} ${x} ${y})`} />
          <ellipse cx={x + 4} cy={y + 6} rx="3.5" ry="8" fill={color} opacity=".5" transform={`rotate(${r + 100} ${x} ${y})`} />
        </g>
      ))}
    </svg>
  );
}

export function Sparkle({ size = 12, color = "#fff", className = "", style }) {
  return <svg viewBox="0 0 20 20" width={size} height={size} className={className} style={style} aria-hidden="true"><path d="M10 0l2.4 7.6L20 10l-7.6 2.4L10 20l-2.4-7.6L0 10l7.6-2.4z" fill={color} /></svg>;
}

/* ------------------------------------------------------------------ adult figures */
/** Elegant adult woman profile bust (facing right), flat style. */
export function ProfileBust({ x = 0, y = 0, scale = 1, skin = "#f6d3c4", hair = "#4b2f78", top = "#9f7aea" }) {
  return (
    <g transform={`translate(${x} ${y}) scale(${scale})`}>
      <path d="M14 10c4-9 22-10 28 2 3 7 1 16-4 22l-2 30c-8 2-18 0-24-6 6-12 2-30 2-48z" fill={hair} />
      <path d="M22 40l-2 12h14l-2-12z" fill={skin} />
      <path d="M0 80c2-16 12-26 27-28 15 2 25 12 27 28z" fill={top} />
      <path d="M24 6c11-1 20 6 21 16l3 7c1 2 0 3-2 3l-2 1 1 4-1 2 1 3c0 3-3 4-6 4h-4c-2 4-6 6-10 5-6-1-9-8-9-16 0-15 1-27 8-29z" fill={skin} />
      <path d="M22 6c12-6 26 2 26 14-8-6-18-7-26-3-2 8-2 14-1 20l-6 4c-3-14-1-30 7-35z" fill={hair} />
      <path d="M36 21c2 1.5 4 1.5 6 0" stroke="#2a1729" strokeWidth="1.4" fill="none" strokeLinecap="round" />
      <path d="M43 37c1.5-.6 3-.3 3.6.8-.9 1.3-2.6 1.8-4 1.2z" fill="#d93f6a" />
    </g>
  );
}

/** Adult woman walking (full figure, long coat, tote) - line-art with soft fills. */
export function WalkingFigure({ x = 0, y = 0, scale = 1, coat = "#7447bd" }) {
  return (
    <g transform={`translate(${x} ${y}) scale(${scale})`}>
      <path d="M14 4c4-4 11-3 13 2 1 4 0 7-2 9 2 6 1 12-3 15-3-5-6-14-8-26z" fill="#2a1729" />
      <circle cx="19" cy="9" r="5.5" fill="#f6d3c4" />
      <path d="M14 18c-3 4-5 12-6 22l-4 34h26l-3-34c-1-10-3-18-6-22z" fill={coat} />
      <path d="M17 18l2 10 3-10" fill="#fdf8f0" />
      <path d="M9 30c-3 8-4 16-3 22" stroke="#f6d3c4" strokeWidth="3" strokeLinecap="round" />
      <path d="M26 30c4 6 6 12 7 18" stroke="#f6d3c4" strokeWidth="3" strokeLinecap="round" />
      <rect x="29" y="44" width="10" height="11" rx="2" fill="#f6c97a" /><path d="M31 44c0-4 6-4 6 0" stroke="#f6c97a" strokeWidth="1.5" fill="none" />
      <path d="M12 74l-4 26M22 74l7 25" stroke="#4b2f78" strokeWidth="3.5" strokeLinecap="round" />
      <path d="M4 100h6M27 99l6 1" stroke="#2a1729" strokeWidth="3" strokeLinecap="round" />
    </g>
  );
}

/* ------------------------------------------------------------------ module art (used in banners + empty states) */
function Frame({ children, className, bg = "#fff" }) {
  return (
    <svg viewBox="0 0 200 160" className={className} aria-hidden="true">
      <ellipse cx="100" cy="138" rx="78" ry="10" fill="#4b2f78" opacity=".08" />
      <circle cx="100" cy="76" r="64" fill={bg} opacity=".7" />
      {children}
    </svg>
  );
}

export function JourneyArt({ className = "" }) {
  return (
    <Frame className={className}>
      <path d="M30 128c30-6 30-40 70-44s38-40 70-46" fill="none" stroke="#9f7aea" strokeWidth="4" strokeDasharray="2 9" strokeLinecap="round" />
      <path d="M168 18c-11 0-19 8-19 18 0 14 19 32 19 32s19-18 19-32c0-10-8-18-19-18z" fill="#f98aa8" /><circle cx="168" cy="36" r="7" fill="#fff" />
      <circle cx="32" cy="128" r="7" fill="#7447bd" /><circle cx="32" cy="128" r="13" fill="#7447bd" opacity=".2" />
      <WalkingFigure x={84} y={22} scale={0.95} />
      <g transform="translate(130 100)"><Flower size={22} /></g><g transform="translate(44 70)"><Flower size={16} petal="#d2bffa" /></g>
      <g transform="translate(140 64) rotate(10)"><Butterfly size={22} /></g>
    </Frame>
  );
}

export function CheckinArt({ className = "" }) {
  return (
    <Frame className={className} bg="#ffe9ef">
      {Array.from({ length: 12 }).map((_, i) => <ellipse key={i} cx="100" cy="30" rx="7" ry="11" fill={i % 3 ? "#fdb3c7" : "#d2bffa"} transform={`rotate(${i * 30} 100 76)`} />)}
      <circle cx="100" cy="76" r="38" fill="#fff" stroke="#9f7aea" strokeWidth="4" />
      <path d="M100 76V52M100 76l18 10" stroke="#4b2f78" strokeWidth="5" strokeLinecap="round" /><circle cx="100" cy="76" r="5" fill="#f98aa8" />
      <path d="M84 106l10 8 20-18" stroke="#34d399" strokeWidth="5" fill="none" strokeLinecap="round" strokeLinejoin="round" opacity="0" />
      <g transform="translate(146 22) rotate(18)"><Butterfly size={26} color="#9f7aea" /></g>
    </Frame>
  );
}

export function SOSArt({ className = "" }) {
  return (
    <Frame className={className} bg="#ffe9ef">
      {[58, 46, 34].map((r, i) => <circle key={r} cx="100" cy="74" r={r} fill="none" stroke="#f98aa8" strokeWidth="2" opacity={0.25 + i * 0.25} />)}
      <path d="M100 30 66 43v24c0 24 14 41 34 48 20-7 34-24 34-48V43z" fill="#d93f6a" />
      <path d="M100 92s-16-10-16-21c0-5 4-9 9-9 3 0 6 2 7 4 1-2 4-4 7-4 5 0 9 4 9 9 0 11-16 21-16 21z" fill="#fff" />
      <g transform="translate(150 24)"><Sparkle size={14} color="#f6c97a" /></g><g transform="translate(36 100)"><Sparkle size={10} color="#9f7aea" /></g>
    </Frame>
  );
}

export function ContactsArt({ className = "" }) {
  return (
    <Frame className={className}>
      <ProfileBust x={34} y={44} scale={0.92} hair="#2a1729" skin="#e8b49d" top="#f98aa8" />
      <ProfileBust x={98} y={40} scale={0.92} hair="#7447bd" skin="#f6d3c4" top="#b99cf4" />
      <ProfileBust x={64} y={30} scale={1.05} hair="#4b2f78" skin="#f2c2ae" top="#7447bd" />
      <g transform="translate(150 20) rotate(14)"><Butterfly size={24} /></g>
    </Frame>
  );
}

export function AssistantArt({ className = "" }) {
  return (
    <Frame className={className}>
      <rect x="40" y="36" width="92" height="56" rx="20" fill="#9f7aea" /><path d="M64 92l-6 18 22-18z" fill="#9f7aea" />
      <circle cx="68" cy="64" r="5" fill="#fff" /><circle cx="86" cy="64" r="5" fill="#fff" /><circle cx="104" cy="64" r="5" fill="#fff" />
      <rect x="96" y="80" width="70" height="40" rx="16" fill="#fdb3c7" /><path d="M150 120l6 14-18-14z" fill="#fdb3c7" />
      <path d="M110 96h40M110 106h26" stroke="#fff" strokeWidth="4" strokeLinecap="round" />
      <g transform="translate(150 26)"><Sparkle size={16} color="#f6c97a" /></g><g transform="translate(28 110)"><Flower size={20} petal="#d2bffa" /></g>
    </Frame>
  );
}

export function ActivityArt({ className = "" }) {
  return (
    <Frame className={className}>
      <rect x="46" y="30" width="108" height="92" rx="12" fill="#fff" stroke="#d2bffa" strokeWidth="3" />
      <path d="M100 30v92" stroke="#e4d9fd" strokeWidth="3" />
      {[50, 70, 90].map((y, i) => <g key={y}><circle cx="62" cy={y} r="5" fill={["#9f7aea", "#f98aa8", "#34d399"][i]} /><rect x="72" y={y - 3} width="20" height="6" rx="3" fill="#e4d9fd" /><rect x="110" y={y - 3} width="32" height="6" rx="3" fill="#f1ebff" /></g>)}
      <path d="M132 24v34l8-7 8 7V24z" fill="#f98aa8" />
      <g transform="translate(26 100) rotate(-14)"><Butterfly size={26} color="#b99cf4" /></g>
    </Frame>
  );
}

export function RiskArt({ className = "" }) {
  return (
    <Frame className={className} bg="#f1ebff">
      <path d="M40 46l40-14 40 14 40-14v80l-40 14-40-14-40 14z" fill="#fff" stroke="#d2bffa" strokeWidth="3" strokeLinejoin="round" />
      <path d="M80 32v80M120 46v80" stroke="#e4d9fd" strokeWidth="3" />
      <circle cx="62" cy="78" r="16" fill="#fbbf24" opacity=".45" /><circle cx="104" cy="66" r="20" fill="#fb7185" opacity=".45" /><circle cx="104" cy="66" r="9" fill="#be123c" opacity=".55" /><circle cx="140" cy="92" r="12" fill="#34d399" opacity=".45" />
      <path d="M104 38c-8 0-14 6-14 13 0 10 14 23 14 23s14-13 14-23c0-7-6-13-14-13z" fill="#7447bd" /><circle cx="104" cy="51" r="5" fill="#fff" />
      <g transform="translate(150 14)"><Flower size={22} /></g>
    </Frame>
  );
}

export function ModelArt({ className = "" }) {
  const n = [[100, 40], [62, 64], [138, 64], [76, 106], [124, 106], [100, 78]];
  return (
    <Frame className={className}>
      {[[0, 1], [0, 2], [1, 3], [2, 4], [1, 5], [2, 5], [3, 5], [4, 5], [3, 4]].map(([a, b], i) => <line key={i} x1={n[a][0]} y1={n[a][1]} x2={n[b][0]} y2={n[b][1]} stroke="#d2bffa" strokeWidth="3" />)}
      {n.map(([x, y], i) => <circle key={i} cx={x} cy={y} r={i === 5 ? 12 : 9} fill={i === 5 ? "#7447bd" : i % 2 ? "#f98aa8" : "#b99cf4"} />)}
      <g transform="translate(88 66)"><Flower size={24} petal="#fdf8f0" center="#f6c97a" /></g>
      <g transform="translate(146 18)"><Sparkle size={16} color="#f6c97a" /></g>
    </Frame>
  );
}

export function SettingsArt({ className = "" }) {
  return (
    <Frame className={className}>
      <path d="M100 26 64 40v26c0 26 16 44 36 52 20-8 36-26 36-52V40z" fill="#b99cf4" />
      <rect x="84" y="64" width="32" height="26" rx="6" fill="#fff" /><path d="M90 64v-8a10 10 0 0 1 20 0v8" stroke="#fff" strokeWidth="5" fill="none" />
      <circle cx="100" cy="77" r="4" fill="#7447bd" />
      <g transform="translate(18 92)"><Sprig width={70} height={35} color="#fdb3c7" /></g>
      <g transform="translate(146 30) rotate(10)"><Butterfly size={22} /></g>
    </Frame>
  );
}

export function ShieldHeart({ className = "" }) {
  const id = uid();
  return (
    <svg viewBox="0 0 120 120" className={className} aria-hidden="true">
      <defs><linearGradient id={`sh${id}`} x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#d2bffa" /><stop offset="1" stopColor="#fdb3c7" /></linearGradient></defs>
      <path d="M60 10 22 24v26c0 25 16 43 38 50 22-7 38-25 38-50V24L60 10z" fill={`url(#sh${id})`} />
      <path d="M60 78s-20-12-20-26c0-7 5-12 11-12 4 0 7 2 9 5 2-3 5-5 9-5 6 0 11 5 11 12 0 14-20 26-20 26z" fill="#fff" />
    </svg>
  );
}

export function SoftBlobs() {
  return (
    <svg className="pointer-events-none absolute inset-0 h-full w-full" preserveAspectRatio="none" viewBox="0 0 400 400" aria-hidden="true">
      <circle cx="40" cy="60" r="90" fill="#ffffff" opacity=".12" />
      <circle cx="380" cy="340" r="120" fill="#ffffff" opacity=".1" />
      <circle cx="330" cy="40" r="40" fill="#ffffff" opacity=".14" />
    </svg>
  );
}

export const MODULE_ART = {
  journey: JourneyArt, checkin: CheckinArt, sos: SOSArt, contacts: ContactsArt, assistant: AssistantArt,
  activity: ActivityArt, risk: RiskArt, model: ModelArt, settings: SettingsArt,
};
