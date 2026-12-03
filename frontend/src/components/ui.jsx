import { createPortal } from "react-dom";
import { AnimatePresence, motion } from "framer-motion";
import { CircleAlert, CircleCheck, Hourglass, Lightbulb, LoaderCircle, X } from "lucide-react";
import { Butterfly, Flower, MODULE_ART, Sprig } from "./Illustrations.jsx";
import { useEffect, useId, useState } from "react";
import { DELIVERY_LABEL, LEVEL_BG, LEVEL_COLORS, serverNow } from "../api";

/* ------------------------------------------------------------------ brand */
export function LogoMark({ size = 44, className = "" }) {
  const uid = useId().replace(/:/g, "");          // unique gradient ids: several logos can be on one page
  const g1 = `lg-shield-${uid}`, g2 = `lg-shine-${uid}`;
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" className={className} aria-hidden="true">
      <defs>
        <linearGradient id={g1} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#8a5fd8" /><stop offset=".55" stopColor="#b99cf4" /><stop offset="1" stopColor="#f98aa8" />
        </linearGradient>
        <linearGradient id={g2} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fff" stopOpacity=".55" /><stop offset="1" stopColor="#fff" stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d="M32 3 7 12.5v17.2C7 45.6 17.8 57.3 32 61c14.2-3.7 25-15.4 25-31.3V12.5L32 3z" fill={`url(#${g1})`} />
      <path d="M32 6.5 10.5 14.6v8C17 18 25 15.5 32 15.5s15 2.5 21.5 7.1v-8L32 6.5z" fill={`url(#${g2})`} />
      {/* female silhouette: head, flowing hair, shoulders */}
      <circle cx="32" cy="23.5" r="6.6" fill="#fff" />
      <path d="M25.6 22.6c-.9 5.4.4 9.6 3.4 11.4-2.9-.6-5.4-2.6-6.2-6 .9 1.2 2 1.8 2.8 1.6-.6-2-.6-4.4 0-7z" fill="#fff" opacity=".9" />
      <path d="M38.4 22.6c.9 5.4-.4 9.6-3.4 11.4 2.9-.6 5.4-2.6 6.2-6-.9 1.2-2 1.8-2.8 1.6.6-2 .6-4.4 0-7z" fill="#fff" opacity=".9" />
      <path d="M32 33c-7.8 0-12.6 5.3-13.6 12.4 3.6 4.6 8.4 8 13.6 9.6 5.2-1.6 10-5 13.6-9.6C44.6 38.3 39.8 33 32 33z" fill="#fff" />
      <path d="M32 37.5l1.6 3.3 3.6.5-2.6 2.5.6 3.6-3.2-1.7-3.2 1.7.6-3.6-2.6-2.5 3.6-.5z" fill="#f98aa8" />
    </svg>
  );
}

export function Brand({ size = "text-3xl", sub = false, light = false }) {
  return (
    <div className="flex items-center gap-2.5">
      <LogoMark size={size === "text-3xl" ? 40 : 56} />
      <div className="leading-none">
        <div aria-label="AURA-SHIELD" className={`font-brand ${size} ${light ? "text-white" : "wordmark [-webkit-text-stroke-width:.5px]"} pr-2`}>
          <span aria-hidden="true"><span className="wordmark-cap">A</span>ura-Shield</span>
        </div>
        {sub && <div className={`mt-1 text-[10px] font-semibold uppercase tracking-[.25em] ${light ? "text-white/80" : "text-plum-400"}`}>Fearless steps, every single day</div>}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ layout */
const TONES = {
  lavender: { bg: "from-lavender-100 via-white to-blush-50", chip: "from-lavender-500 to-lavender-400", text: "text-plum-800", sub: "text-plum-500", eyebrow: "text-lavender-600" },
  blush: { bg: "from-blush-100 via-white to-lavender-50", chip: "from-blush-500 to-blush-400", text: "text-plum-800", sub: "text-plum-500", eyebrow: "text-blush-600" },
  cream: { bg: "from-cream-200 via-white to-lavender-50", chip: "from-lavender-600 to-blush-400", text: "text-plum-800", sub: "text-plum-500", eyebrow: "text-plum-500" },
  lilac: { bg: "from-lilac-200 via-white to-lavender-100", chip: "from-lavender-700 to-lavender-500", text: "text-plum-800", sub: "text-plum-500", eyebrow: "text-lavender-700" },
  serious: { bg: "from-plum-800 via-lavender-900 to-blush-700", chip: "from-blush-500 to-blush-600", text: "text-white", sub: "text-white/80", eyebrow: "text-blush-200" },
};

export function SafetyTip({ tips, dark = false }) {
  const [i, setI] = useState(() => new Date().getDate() % (tips?.length || 1));
  if (!tips?.length) return null;
  return (
    <button type="button" onClick={() => setI((i + 1) % tips.length)} title="Next tip"
      className={`group mt-4 flex max-w-xl items-start gap-2 rounded-2xl px-3.5 py-2.5 text-left text-xs transition ${dark ? "bg-white/10 text-white/90 ring-1 ring-white/20 hover:bg-white/15" : "bg-white/75 text-plum-600 ring-1 ring-lavender-100 hover:bg-white"}`}>
      <Lightbulb size={14} className={`mt-0.5 shrink-0 ${dark ? "text-blush-200" : "text-lavender-500"}`} />
      <span><b className={dark ? "text-white" : "text-plum-700"}>Safety tip · </b>{tips[i]}</span>
      <span className={`ml-1 shrink-0 opacity-0 transition group-hover:opacity-100 ${dark ? "text-white/60" : "text-plum-300"}`}>↻</span>
    </button>
  );
}

/** Illustrated module banner - each module has its own art + accent within one brand system. */
export function PageHeader({ icon: Icon, title, subtitle, actions, art, tone = "lavender", eyebrow, tips, children }) {
  const t = TONES[tone] || TONES.lavender;
  const Art = art ? MODULE_ART[art] : null;
  const dark = tone === "serious";
  return (
    <motion.section initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
      className={`relative mb-6 overflow-hidden rounded-[2rem] border ${dark ? "border-plum-700" : "border-white"} bg-gradient-to-br ${t.bg} px-5 py-5 shadow-soft sm:px-8 sm:py-6`}>
      <Sprig width={220} height={110} color={dark ? "#ffffff" : "#d2bffa"} className={`pointer-events-none absolute -left-10 -top-8 ${dark ? "opacity-10" : "opacity-50"}`} />
      <Butterfly size={26} color={dark ? "#fdb3c7" : "#f98aa8"} className="pointer-events-none absolute right-1/3 top-4 hidden opacity-70 md:block" style={{ transform: "rotate(14deg)" }} />
      <div className="relative flex items-center gap-4">
        <div className="min-w-0 grow">
          <div className="flex items-center gap-3">
            {Icon && <div className={`grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-gradient-to-br ${t.chip} text-white shadow-glow`}><Icon size={21} /></div>}
            <div className="min-w-0">
              {eyebrow && <div className={`text-[10px] font-bold uppercase tracking-[.25em] ${t.eyebrow}`}>{eyebrow}</div>}
              <h1 className={`font-display text-2xl font-semibold leading-tight sm:text-[30px] ${t.text}`}>{title}</h1>
            </div>
          </div>
          {subtitle && <p className={`mt-2 max-w-2xl text-sm ${t.sub}`}>{subtitle}</p>}
          {tips && <SafetyTip tips={tips} dark={dark} />}
          {(actions || children) && <div className="mt-4 flex flex-wrap items-center gap-2">{actions}{children}</div>}
        </div>
        {Art && <Art className="hidden h-36 w-44 shrink-0 drop-shadow-sm sm:block lg:h-40 lg:w-52" />}
      </div>
    </motion.section>
  );
}

export function Spinner({ size = 18, className = "" }) {
  return <LoaderCircle size={size} className={`animate-spin text-lavender-500 ${className}`} />;
}

export function Loading({ text = "Loading…" }) {
  return <div className="flex items-center justify-center gap-2 py-16 text-sm text-plum-400"><Spinner />{text}</div>;
}

export function Empty({ icon: Icon, title, text, action, art }) {
  const Art = art ? MODULE_ART[art] : null;
  return (
    <div className="relative flex flex-col items-center justify-center overflow-hidden rounded-3xl border border-dashed border-lavender-200 bg-gradient-to-b from-lavender-50/60 to-white px-6 py-8 text-center">
      <Flower size={18} className="pointer-events-none absolute left-4 top-4 opacity-60" />
      <Butterfly size={20} color="#d2bffa" className="pointer-events-none absolute right-5 top-5 opacity-80" />
      {Art ? <Art className="mb-2 h-28 w-36" /> : Icon && <div className="mb-3 grid h-12 w-12 place-items-center rounded-2xl bg-white text-lavender-500 shadow-soft"><Icon size={22} /></div>}
      <div className="font-semibold text-plum-700">{title}</div>
      {text && <p className="mt-1 max-w-sm text-sm text-plum-400">{text}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorNote({ children, onRetry }) {
  if (!children) return null;
  return (
    <div className="flex items-start gap-2 rounded-2xl border border-blush-200 bg-blush-50 px-4 py-3 text-sm text-blush-700">
      <CircleAlert size={18} className="mt-0.5 shrink-0" /><div className="grow">{children}</div>
      {onRetry && <button className="btn-sm btn-outline" onClick={onRetry}>Retry</button>}
    </div>
  );
}

export function Note({ children, tone = "lavender", icon: Icon }) {
  const tones = { lavender: "border-lavender-200 bg-lavender-50 text-lavender-800", amber: "border-amber-200 bg-amber-50 text-amber-800", blush: "border-blush-200 bg-blush-50 text-blush-700", green: "border-emerald-200 bg-emerald-50 text-emerald-800" };
  return <div className={`flex items-start gap-2 rounded-2xl border px-4 py-3 text-sm ${tones[tone]}`}>{Icon && <Icon size={17} className="mt-0.5 shrink-0" />}<div>{children}</div></div>;
}

export function Toggle({ on, onChange, label, hint, disabled }) {
  return (
    <label className={`flex items-start justify-between gap-4 py-2 ${disabled ? "opacity-50" : "cursor-pointer"}`}>
      <span><span className="block text-sm font-medium text-plum-700">{label}</span>{hint && <span className="block text-xs text-plum-400">{hint}</span>}</span>
      <button type="button" role="switch" aria-checked={!!on} aria-label={label} className="toggle mt-0.5" data-on={!!on} disabled={disabled} onClick={() => onChange(!on)}><span /></button>
    </label>
  );
}

export function Seg({ value, onChange, options }) {
  return (
    <div className="seg" role="tablist">
      {options.map(([v, l]) => <button key={v} type="button" role="tab" aria-selected={value === v} data-on={value === v} onClick={() => onChange(v)}>{l}</button>)}
    </div>
  );
}

export function Tabs({ value, onChange, tabs }) {
  return (
    <div className="mb-5 flex gap-1 overflow-x-auto rounded-2xl bg-white/70 p-1 shadow-soft scrollbar-thin">
      {tabs.map(([v, l, Icon]) => (
        <button key={v} onClick={() => onChange(v)} data-on={value === v}
          className="flex shrink-0 items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold text-plum-400 transition data-[on=true]:bg-gradient-to-r data-[on=true]:from-lavender-100 data-[on=true]:to-blush-50 data-[on=true]:text-lavender-800">
          {Icon && <Icon size={16} />}{l}
        </button>
      ))}
    </div>
  );
}

export function Modal({ open, onClose, title, children, wide = false, tone }) {
  useEffect(() => {
    if (!open) return;
    const k = (e) => e.key === "Escape" && onClose?.();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open, onClose]);
  // portal to <body>: a parent with transform / backdrop-filter would otherwise trap the fixed overlay inside it
  return createPortal(
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-[1200] flex items-end justify-center bg-plum-900/30 p-0 backdrop-blur-sm sm:items-center sm:p-4"
          initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={onClose}>
          <motion.div role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : undefined}
            className={`max-h-[92vh] w-full overflow-y-auto rounded-t-4xl bg-white p-6 shadow-2xl sm:rounded-4xl ${wide ? "sm:max-w-2xl" : "sm:max-w-md"} ${tone === "danger" ? "ring-4 ring-blush-200" : ""}`}
            initial={{ y: 40, opacity: 0, scale: .98 }} animate={{ y: 0, opacity: 1, scale: 1 }} exit={{ y: 30, opacity: 0 }}
            transition={{ type: "spring", damping: 26, stiffness: 320 }} onMouseDown={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-start justify-between gap-3">
              <h2 className="font-display text-xl font-semibold text-plum-800">{title}</h2>
              {onClose && <button className="btn-ghost -mr-2 -mt-1 p-2" onClick={onClose} aria-label="Close"><X size={18} /></button>}
            </div>
            {children}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>,
    document.body
  );
}

/* ------------------------------------------------------------------ data display */
export function StatTile({ icon: Icon, label, value, hint, tone = "lavender" }) {
  const tones = { lavender: "from-lavender-100 to-lavender-50 text-lavender-700", blush: "from-blush-100 to-blush-50 text-blush-600", cream: "from-cream-200 to-cream-100 text-plum-600", green: "from-emerald-100 to-emerald-50 text-emerald-700" };
  return (
    <div className="card flex items-center gap-3 p-4">
      {Icon && <div className={`grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-gradient-to-br ${tones[tone]}`}><Icon size={20} /></div>}
      <div className="min-w-0">
        <div className="text-xs font-medium text-plum-400">{label}</div>
        <div className="truncate text-xl font-bold text-plum-800">{value}</div>
        {hint && <div className="truncate text-[11px] text-plum-400">{hint}</div>}
      </div>
    </div>
  );
}

export function RiskBadge({ level, score, size = "sm" }) {
  if (!level) return <span className="chip-gray">Insufficient Data</span>;
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-semibold ${size === "lg" ? "text-sm" : "text-[11px]"} ${LEVEL_BG[level]}`}>
      <span className="h-2 w-2 rounded-full" style={{ background: LEVEL_COLORS[level] }} />
      {level}{score != null ? ` · ${Math.round(score)}` : ""}
    </span>
  );
}

export function RiskGauge({ score, level, size = 150 }) {
  const gid = `gauge-${useId().replace(/:/g, "")}`;
  const r = 52, c = Math.PI * r;
  const pct = score == null ? 0 : Math.max(0, Math.min(100, score)) / 100;
  const color = level ? LEVEL_COLORS[level] : "#d2bffa";
  return (
    <div className="relative" style={{ width: size, height: size * 0.62 }}>
      <svg viewBox="0 0 128 76" width={size} height={size * 0.6}>
        <defs><linearGradient id={gid} x1="0" x2="1"><stop offset="0" stopColor="#34d399" /><stop offset=".45" stopColor="#fbbf24" /><stop offset=".75" stopColor="#fb7185" /><stop offset="1" stopColor="#be123c" /></linearGradient></defs>
        <path d="M12 66a52 52 0 0 1 104 0" fill="none" stroke="#f1ebff" strokeWidth="12" strokeLinecap="round" />
        <motion.path d="M12 66a52 52 0 0 1 104 0" fill="none" stroke={`url(#${gid})`} strokeWidth="12" strokeLinecap="round"
          strokeDasharray={c} initial={{ strokeDashoffset: c }} animate={{ strokeDashoffset: c * (1 - pct) }} transition={{ duration: 1.1, ease: "easeOut" }} />
      </svg>
      <div className="absolute inset-x-0 bottom-0 text-center">
        <div className="text-3xl font-bold" style={{ color: level ? color : "#a98aa6" }}>{score == null ? "–" : Math.round(score)}</div>
        <div className="text-[10px] font-semibold uppercase tracking-widest text-plum-400">risk score</div>
      </div>
    </div>
  );
}

export function ProbBar({ probabilities }) {
  return (
    <div className="flex h-2.5 overflow-hidden rounded-full bg-lavender-50">
      {Object.entries(probabilities).map(([lv, v]) => (
        <div key={lv} style={{ width: `${v * 100}%`, background: LEVEL_COLORS[lv] }} title={`${lv}: ${(v * 100).toFixed(1)}%`} />
      ))}
    </div>
  );
}

export function DeliveryStatus({ status }) {
  const map = {
    delivered: ["chip-green", CircleCheck, "Delivered"], accepted: ["chip", Hourglass, "Accepted by provider"],
    sent: ["chip", Hourglass, "Sent · not confirmed"], failed: ["chip-blush", CircleAlert, "Failed"],
    undelivered: ["chip-blush", CircleAlert, "Undelivered"], no_provider: ["chip-amber", Hourglass, "Not delivered (no provider)"],
    no_channel: ["chip-gray", CircleAlert, "No phone/e-mail"],
  };
  const [cls, Icon, label] = map[status] || ["chip-gray", CircleAlert, status];
  return <span className={cls} title={DELIVERY_LABEL[status]}><Icon size={12} />{label}</span>;
}

export function DeliveryList({ items, empty = "No notifications were sent." }) {
  if (!items?.length) return <p className="text-sm text-plum-400">{empty}</p>;
  return (
    <ul className="space-y-2">
      {items.map((n, i) => (
        <li key={n.id ?? i} className="flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-lavender-50/60 px-3 py-2 text-sm">
          <span className="font-medium text-plum-700">{n.contact_name}<span className="ml-2 text-xs text-plum-400">{n.channel || "no channel"}{n.recipient ? ` · ${n.recipient}` : ""}</span></span>
          <DeliveryStatus status={n.status} />
          {n.error && <span className="w-full text-xs text-blush-600">{n.error}{n.attempts > 1 ? ` · attempt ${n.attempts}` : ""}{(n.will_retry || n.next_retry_at) ? " · will retry automatically" : ""}</span>}
        </li>
      ))}
    </ul>
  );
}

export function useNow(ms = 1000, server = false) {
  const read = server ? serverNow : Date.now;
  const [now, setNow] = useState(read());
  useEffect(() => { const t = setInterval(() => setNow(read()), ms); return () => clearInterval(t); }, [ms, server]); // eslint-disable-line
  return now;
}

export function Countdown({ to, className = "" }) {
  const now = useNow(1000, true);          // server-synchronised clock
  if (!to) return null;
  const s = Math.round((new Date(to).getTime() - now) / 1000);
  const a = Math.abs(s);
  const h = Math.floor(a / 3600), m = Math.floor((a % 3600) / 60), sec = a % 60;
  const txt = `${h ? `${h}:` : ""}${String(m).padStart(h ? 2 : 1, "0")}:${String(sec).padStart(2, "0")}`;
  return <span className={`tabular-nums ${s < 0 ? "text-blush-600" : ""} ${className}`}>{s < 0 ? `+${txt}` : txt}</span>;
}

export function Field({ label, children, hint }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-plum-400">{hint}</span>}
    </label>
  );
}
