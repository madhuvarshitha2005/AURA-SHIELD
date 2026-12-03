/*
 * Decorative animated butterflies layered over (never inside) an illustration.
 * - wings flap with a slow scaleX on each wing (pure CSS, GPU friendly)
 * - each butterfly drifts along its own gentle looping path and softly glows / fades
 * - fully disabled when the OS "reduce motion" setting is on (see index.css)
 */
const PRESETS = {
  login: [
    { top: "8%", left: "74%", size: 48, color: "#c084fc", path: "float-a", dur: 11, delay: 0, flap: .9 },
    { top: "20%", left: "86%", size: 30, color: "#e9a8f5", path: "float-b", dur: 13, delay: -4, flap: .75 },
    { top: "34%", left: "68%", size: 22, color: "#f0abfc", path: "float-c", dur: 9, delay: -2, flap: .65 },
    { top: "68%", left: "24%", size: 38, color: "#f5d0fe", path: "float-b", dur: 12, delay: -6, flap: 1 },
    { top: "48%", left: "8%", size: 24, color: "#d8b4fe", path: "float-a", dur: 14, delay: -8, flap: .8 },
    { top: "4%", left: "4%", size: 20, color: "#e9d5ff", path: "float-c", dur: 10, delay: -3, flap: .7 },
    { top: "56%", left: "84%", size: 26, color: "#f0abfc", path: "float-a", dur: 15, delay: -10, flap: .85 },
  ],
  hero: [
    { top: "14%", left: "70%", size: 26, color: "#f5d0fe", path: "float-a", dur: 18, delay: 0, flap: 1.4 },
    { top: "58%", left: "88%", size: 18, color: "#e9d5ff", path: "float-c", dur: 16, delay: -5, flap: 1.1 },
  ],
};

function Wing({ side, color }) {
  const left = side === "l";
  return (
    <g className={`bf-wing bf-wing-${side}`} style={{ transformOrigin: "20px 16px" }}>
      <path d={left ? "M19 15C14 4 4 1 2 6c-2 5 5 9 11 9.5C7 17 3 22 6 26c3 4 9 0 13-9z" : "M21 15C26 4 36 1 38 6c2 5-5 9-11 9.5 6 1.5 10 6.5 7 10.5-3 4-9 0-13-9z"}
        fill={color} opacity={left ? 0.95 : 0.85} />
      <path d={left ? "M18 14C14 7 8 5 6 8" : "M22 14c4-7 10-9 12-6"} stroke="#fff" strokeOpacity=".55" strokeWidth=".8" fill="none" />
      <circle cx={left ? 9 : 31} cy="8.5" r="1.8" fill="#fff" opacity=".6" />
    </g>
  );
}

export function AnimatedButterfly({ size = 30, color = "#c084fc", flap = 1.4 }) {
  return (
    <svg viewBox="0 0 40 32" width={size} height={size * 0.8} aria-hidden="true" style={{ "--flap": `${flap}s`, overflow: "visible" }}>
      <Wing side="l" color={color} /><Wing side="r" color={color} />
      <rect x="19.2" y="9" width="1.6" height="14" rx=".8" fill="#5e3a98" />
      <path d="M20 9c-1-3-3-5-5-6M20 9c1-3 3-5 5-6" stroke="#5e3a98" strokeWidth=".8" fill="none" strokeLinecap="round" />
    </svg>
  );
}

export default function AnimatedButterflies({ preset = "login", className = "" }) {
  return (
    <div className={`pointer-events-none absolute inset-0 ${className}`} aria-hidden="true">
      {PRESETS[preset].map((b, i) => (
        <div key={i} className={`bf-float ${b.path}`} style={{ top: b.top, left: b.left, animationDuration: `${b.dur}s`, animationDelay: `${b.delay}s`, position: "absolute" }}>
          <div className="bf-glow" style={{ "--blink": `${2.2 + (i % 3) * 0.6}s`, "--blink-delay": `${-(i * 0.85)}s`, filter: `drop-shadow(0 0 8px ${b.color}aa)` }}>
            <AnimatedButterfly size={b.size} color={b.color} flap={b.flap} />
          </div>
        </div>
      ))}
    </div>
  );
}
