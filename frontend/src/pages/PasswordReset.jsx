import { KeyRound, Mail } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { ErrorNote, LogoMark, Note } from "../components/ui.jsx";

function Frame({ title, subtitle, children }) {
  return (
    <div className="grid min-h-screen place-items-center bg-aura-gradient px-5">
      <div className="w-full max-w-md rounded-4xl bg-white/90 p-8 shadow-glow">
        <LogoMark size={52} />
        <h1 className="mt-4 font-display text-2xl font-semibold text-plum-800">{title}</h1>
        <p className="mb-6 mt-1 text-sm text-plum-400">{subtitle}</p>
        {children}
        <Link to="/login" className="mt-6 block text-center text-sm font-semibold text-lavender-600 hover:underline">Back to log in</Link>
      </div>
    </div>
  );
}

export function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [res, setRes] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { setRes(await api("/auth/forgot-password", { method: "POST", body: { email } })); } catch (ex) { setErr(ex.message); }
    setBusy(false);
  };
  return (
    <Frame title="Forgot your password?" subtitle="We'll e-mail you a link to choose a new one.">
      {res ? (
        <div className="space-y-3">
          <Note tone={res.delivery ? "amber" : "green"} icon={Mail}>{res.message}</Note>
          {res.dev_reset_token && <Link className="btn-primary w-full" to={`/reset-password?token=${encodeURIComponent(res.dev_reset_token)}`}>Continue to reset (dev mode)</Link>}
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          <input className="input" type="email" required placeholder="Your e-mail" value={email} onChange={(e) => setEmail(e.target.value)} aria-label="E-mail" />
          <ErrorNote>{err}</ErrorNote>
          <button className="btn-primary w-full" disabled={busy}>{busy ? "Sending…" : "Send reset link"}</button>
        </form>
      )}
    </Frame>
  );
}

export function ResetPassword() {
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [err, setErr] = useState("");
  const [done, setDone] = useState(false);
  const token = sp.get("token") || "";
  const submit = async (e) => {
    e.preventDefault(); setErr("");
    if (pw !== pw2) return setErr("Passwords don't match");
    try { await api("/auth/reset-password", { method: "POST", body: { token, password: pw } }); setDone(true); setTimeout(() => nav("/login"), 1800); }
    catch (ex) { setErr(ex.message); }
  };
  return (
    <Frame title="Choose a new password" subtitle="At least 8 characters with letters and digits.">
      {done ? <Note tone="green" icon={KeyRound}>Password updated. Redirecting to log in…</Note> : (
        <form onSubmit={submit} className="space-y-4">
          {!token && <ErrorNote>This reset link is missing its token.</ErrorNote>}
          <input className="input" type="password" required minLength={8} placeholder="New password" value={pw} onChange={(e) => setPw(e.target.value)} aria-label="New password" />
          <input className="input" type="password" required minLength={8} placeholder="Repeat new password" value={pw2} onChange={(e) => setPw2(e.target.value)} aria-label="Repeat new password" />
          <ErrorNote>{err}</ErrorNote>
          <button className="btn-primary w-full" disabled={!token}>Update password</button>
        </form>
      )}
    </Frame>
  );
}
