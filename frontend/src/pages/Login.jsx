import { motion } from "framer-motion";
import { Eye, EyeOff, Lock, Mail, Phone, ShieldCheck, User } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, auth } from "../api";
import { useApp } from "../App.jsx";
import heroLarge from "../assets/aura-women.webp";
import heroSmall from "../assets/aura-women-720.webp";
import AnimatedButterflies from "../components/AnimatedButterflies.jsx";
import { ErrorNote } from "../components/ui.jsx";

const ALT = "Illustration of two confident women in profile – one in a safety helmet, one with glasses and a briefcase – surrounded by butterflies";
const FEATHER = "linear-gradient(to right, transparent 0, #000 13%, #000 87%, transparent 100%), linear-gradient(to bottom, transparent 0, #000 9%, #000 84%, transparent 100%)";

function IconInput({ icon: Icon, right, ...props }) {
  return (
    <div className="relative">
      <Icon size={17} className="pointer-events-none absolute left-4 top-1/2 -translate-y-1/2 text-plum-300" />
      <input {...props} className="input py-3.5 pl-11 pr-11" />
      {right && <div className="absolute right-2 top-1/2 -translate-y-1/2">{right}</div>}
    </div>
  );
}

/** Large calligraphic AURA-SHIELD wordmark with a prominent capital A. */
export function Wordmark({ className = "" }) {
  return (
    <h1 aria-label="AURA-SHIELD" className={`font-brand wordmark leading-none ${className}`}>
      <span aria-hidden="true"><span className="wordmark-cap">A</span>ura-Shield</span>
    </h1>
  );
}

/** The supplied illustration, shown whole (object-contain, faces never cropped) and feathered into the page. */
export function HeroIllustration({ className = "", butterflies = true }) {
  return (
    <div className={`relative ${className}`}>
      <div className="hero-glow absolute inset-[6%] rounded-full bg-[radial-gradient(circle,rgba(255,255,255,.9)_0%,rgba(245,208,254,.55)_45%,transparent_72%)] blur-2xl" />
      <picture>
        <source srcSet={`${heroSmall} 720w, ${heroLarge} 1254w`} sizes="(min-width: 1024px) 55vw, 90vw" type="image/webp" />
        <img src={heroLarge} alt={ALT} width="1254" height="1254" fetchpriority="high" draggable="false"
          className="relative h-full w-full select-none object-contain"
          style={{ maskImage: FEATHER, WebkitMaskImage: FEATHER, maskComposite: "intersect", WebkitMaskComposite: "source-in" }} />
      </picture>
      {butterflies && <AnimatedButterflies preset="login" />}
    </div>
  );
}

export default function Login({ initialMode = "login" }) {
  const { refreshUser } = useApp();
  const nav = useNavigate();
  const [sp] = useSearchParams();
  const [mode, setMode] = useState(initialMode);
  const [f, setF] = useState({ name: "", email: "", phone: "", password: "" });
  const [remember, setRemember] = useState(true);
  const [show, setShow] = useState(false);
  const [err, setErr] = useState(sp.get("expired") ? "Your session ended – please log in again." : "");
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const switchMode = (m) => { setMode(m); setErr(""); };

  const submit = async (e) => {
    e.preventDefault();
    setErr(""); setBusy(true);
    try {
      const body = mode === "login" ? { email: f.email, password: f.password }
        : { name: f.name, email: f.email, phone: f.phone || null, password: f.password };
      const r = await api(`/auth/${mode}`, { method: "POST", body });
      auth.set(r.token, remember);
      const u = await refreshUser();
      nav(u && !u.onboarding_done ? "/onboarding" : "/", { replace: true });
    } catch (ex) { setErr(ex.message); }
    setBusy(false);
  };

  return (
    <div className="min-h-screen bg-[#fbf5fd] lg:grid lg:grid-cols-[58fr_42fr]">
      {/* ============ LEFT · illustration + branding ============ */}
      <section className="relative overflow-hidden px-6 pb-4 pt-8 lg:flex lg:min-h-screen lg:flex-col lg:items-center lg:justify-center lg:px-10 lg:py-8"
        style={{ background: "radial-gradient(80% 60% at 30% 25%, #fbe3f1 0%, transparent 60%), radial-gradient(70% 60% at 80% 70%, #eadcff 0%, transparent 65%), linear-gradient(160deg, #fdf2f8 0%, #f5e8ff 55%, #fbeefa 100%)" }}>
        <div className="pointer-events-none absolute -left-24 top-1/4 h-96 w-96 rounded-full bg-blush-200/40 blur-3xl" />
        <div className="pointer-events-none absolute -right-16 bottom-10 h-80 w-80 rounded-full bg-lavender-200/50 blur-3xl" />
        <motion.div initial={{ opacity: 0, scale: .97 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: .8, ease: "easeOut" }}
          className="relative z-0 mx-auto mt-4 aspect-square w-full max-w-[min(92vw,420px)] lg:mt-6 lg:max-w-[min(54vw,68vh)]">
          <HeroIllustration className="h-full w-full" />
        </motion.div>

        <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: .25, duration: .6 }} className="relative z-10 -mt-6 text-center lg:-mt-10">
          <Wordmark className="text-[64px] sm:text-[80px] lg:text-[clamp(72px,7vw,108px)]" />
          <p className="mt-3 text-[11px] font-semibold uppercase tracking-[.24em] text-plum-500 sm:text-xs sm:tracking-[.42em]">Fearless steps, every single day.</p>
          <div className="mx-auto mt-4 flex max-w-md items-center gap-3">
            <span className="h-px grow bg-gradient-to-r from-transparent to-lavender-300" />
            <p className="whitespace-nowrap font-display text-sm italic text-lavender-700 sm:text-base">Your safety. Your strength. Your freedom.</p>
            <span className="h-px grow bg-gradient-to-l from-transparent to-lavender-300" />
          </div>
        </motion.div>
      </section>

      {/* ============ RIGHT · login card ============ */}
      <section className="relative flex flex-col items-center justify-center px-5 pb-12 pt-6 lg:min-h-screen lg:py-10"
        style={{ background: "linear-gradient(180deg, #fbf5fd 0%, #f6efff 100%)" }}>
        <motion.form onSubmit={submit} initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: .1 }}
          className="relative w-full max-w-[440px] rounded-[2.25rem] border border-white bg-white/90 p-7 shadow-[0_40px_90px_-40px_rgba(116,71,189,.55)] backdrop-blur-xl sm:p-10">
          <p className="text-[11px] font-bold uppercase tracking-[.3em] text-lavender-500">{mode === "login" ? "Good to see you" : "Join AURA-SHIELD"}</p>
          <h2 className="mt-2 font-display text-[34px] font-semibold leading-tight text-plum-800">{mode === "login" ? "Welcome back" : "Create your account"}</h2>
          <p className="mb-7 mt-1.5 text-sm text-plum-400">{mode === "login" ? "Log in to your personal safety companion." : "A minute to set up – then add the people you trust."}</p>

          <div className="mb-6 grid grid-cols-2 rounded-2xl bg-lavender-50 p-1">
            {[["login", "Log in"], ["register", "Sign up"]].map(([m, l]) => (
              <button key={m} type="button" aria-pressed={mode === m} onClick={() => switchMode(m)}
                className={`rounded-xl py-2.5 text-sm font-semibold transition ${mode === m ? "bg-white text-lavender-700 shadow-sm" : "text-plum-400 hover:text-plum-600"}`}>{l}</button>
            ))}
          </div>

          <div className="space-y-3.5">
            {mode === "register" && (
              <>
                <IconInput icon={User} placeholder="Full name" value={f.name} onChange={set("name")} required minLength={2} autoComplete="name" aria-label="Full name" />
                <IconInput icon={Phone} placeholder="Phone (optional)" value={f.phone} onChange={set("phone")} autoComplete="tel" aria-label="Phone" />
              </>
            )}
            <IconInput icon={Mail} type="email" placeholder="Email address" value={f.email} onChange={set("email")} required autoComplete="email" aria-label="E-mail" />
            <IconInput icon={Lock} type={show ? "text" : "password"} placeholder="Password" value={f.password} onChange={set("password")} required
              minLength={mode === "register" ? 8 : 1} autoComplete={mode === "login" ? "current-password" : "new-password"} aria-label="Password"
              right={<button type="button" className="btn-ghost p-2" onClick={() => setShow(!show)} aria-label={show ? "Hide password" : "Show password"}>{show ? <EyeOff size={16} /> : <Eye size={16} />}</button>} />
            {mode === "register" && <p className="text-xs text-plum-400">At least 8 characters with letters and digits.</p>}
          </div>

          <div className="mt-4 flex items-center justify-between">
            <label className="flex cursor-pointer items-center gap-2 text-sm text-plum-500">
              <input type="checkbox" className="h-4 w-4 accent-lavender-600" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
              Remember me
            </label>
            {mode === "login" && <Link to="/forgot-password" className="text-sm font-semibold text-lavender-600 hover:text-lavender-800">Forgot password?</Link>}
          </div>

          {err && <div className="mt-4"><ErrorNote>{err}</ErrorNote></div>}
          <button className="btn btn-lg mt-6 w-full bg-gradient-to-r from-lavender-700 via-lavender-600 to-lavender-400 text-white shadow-[0_14px_30px_-10px_rgba(116,71,189,.7)] hover:brightness-105" disabled={busy}>
            {busy ? "Please wait…" : mode === "login" ? "Log in" : "Create account"}
          </button>

          <p className="mt-6 text-center text-sm text-plum-400">
            {mode === "login"
              ? <>New to AURA-SHIELD? <button type="button" className="font-semibold text-lavender-600 hover:text-lavender-800" onClick={() => switchMode("register")}>Create an account</button></>
              : <>Already registered? <button type="button" className="font-semibold text-lavender-600 hover:text-lavender-800" onClick={() => switchMode("login")}>Back to login</button></>}
          </p>
          <p className="mt-5 flex items-center justify-center gap-1.5 border-t border-lavender-50 pt-5 text-center text-xs text-plum-400"><ShieldCheck size={14} className="text-lavender-500" />Your location is shared only when you choose.</p>
        </motion.form>
        <p className="mt-6 text-center text-xs text-plum-400">In an emergency call <b className="text-plum-600">112</b> · Women Helpline <b className="text-plum-600">1091</b></p>
      </section>
    </div>
  );
}
