import { AnimatePresence, motion } from "framer-motion";
import { BookOpen, Bot, EyeOff, MapPin, MessageCircleHeart, Phone, Plus, Route, Send, Siren, TimerReset, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, timeAgo } from "../api";
import { useApp } from "../App.jsx";
import { useSafety } from "../components/Shell.jsx";
import { Modal, PageHeader, RiskBadge, Spinner } from "../components/ui.jsx";
import { TIPS } from "../tips.js";
import { AssistantArt, Butterfly } from "../components/Illustrations.jsx";

const QUICK = ["I feel unsafe.", "Someone is following me.", "I am travelling alone.", "Find a safe place nearby.",
  "Is my current location safe?", "Find a safer route.", "I need emergency assistance."];

function Md({ text }) {
  return text.split("\n").map((line, i) => (
    <p key={i} className="min-h-[0.5rem]">{line.split(/(\*\*[^*]+\*\*|_[^_]+_)/).map((p, j) =>
      p.startsWith("**") ? <b key={j}>{p.slice(2, -2)}</b> : p.startsWith("_") && p.endsWith("_") ? <i key={j} className="text-plum-400">{p.slice(1, -1)}</i> : p)}</p>
  ));
}

function Bubble({ m, discreet, onAction }) {
  const mine = m.role === "user";
  const meta = m.meta;
  return (
    <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className={`flex ${mine ? "justify-end" : "justify-start"}`}>
      <div className={`max-w-[85%] rounded-3xl px-4 py-3 text-sm leading-relaxed ${mine ? "rounded-br-lg bg-gradient-to-br from-lavender-500 to-lavender-600 text-white" : "rounded-bl-lg border border-lavender-100 bg-white text-plum-700 shadow-sm"}`}>
        <div className="space-y-1"><Md text={m.content} /></div>
        {meta && !discreet && (
          <div className="mt-3 space-y-2 border-t border-lavender-100 pt-2">
            {meta.risk?.level && <div className="flex items-center gap-2 text-[11px] text-plum-400">Area now: <RiskBadge level={meta.risk.level} score={meta.risk.score} /></div>}
            {meta.sources?.length > 0 && (
              <div className="flex flex-wrap items-center gap-1 text-[11px] text-plum-400"><BookOpen size={11} />Retrieved:{meta.sources.map((s) => <span key={s.id} className="chip-gray">{s.title}</span>)}</div>
            )}
            {meta.retrieval_status === "no_match" && <div className="text-[11px] text-plum-400">No matching guidance found in the safety knowledge base.</div>}
            {meta.suggestions?.length > 0 && (
              <div className="flex flex-wrap gap-1.5">{meta.suggestions.map((t) =>
                <button key={t} className="rounded-full border border-lavender-200 bg-lavender-50 px-2.5 py-1 text-[11px] font-medium text-lavender-700 hover:bg-lavender-100" onClick={() => onAction({ ask: t })}>{t}</button>)}</div>
            )}
            <div className="flex flex-wrap gap-1.5">
              {meta.actions?.includes("call_112") && <a href="tel:112" className="btn-danger btn-sm"><Phone size={12} />Call 112</a>}
              {meta.actions?.includes("offer_sos") && <button className="btn-danger btn-sm" onClick={() => onAction("sos")}><Siren size={12} />SOS</button>}
              {meta.actions?.includes("start_checkin") && <button className="btn-soft btn-sm" onClick={() => onAction("/checkin")}><TimerReset size={12} />Check-in timer</button>}
              {(meta.actions?.includes("open_planner") || meta.actions?.includes("start_journey")) && <button className="btn-soft btn-sm" onClick={() => onAction("/journey")}><Route size={12} />Plan journey</button>}
              {meta.actions?.includes("open_risk_map") && <button className="btn-soft btn-sm" onClick={() => onAction("/risk")}><MapPin size={12} />Risk map</button>}
            </div>
            <div className="text-[10px] text-plum-300">{meta.engine === "claude" ? "Anthropic (LLM) grounded in retrieved context" : meta.engine === "nvidia" ? "NVIDIA NIM (LLM) grounded in retrieved context" : `Built-in NLP · intent ${meta.intent} ${Math.round((meta.confidence || 0) * 100)}%`}{meta.llm_status && meta.llm_status.startsWith("error") ? " · LLM unavailable, used fallback" : ""}</div>
          </div>
        )}
      </div>
    </motion.div>
  );
}

export default function Assistant() {
  const { geo, toast } = useApp();
  const { openSOS, refreshStatus } = useSafety();
  const nav = useNavigate();
  const [convs, setConvs] = useState([]);
  const [cid, setCid] = useState(null);
  const [msgs, setMsgs] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [discreet, setDiscreet] = useState(false);
  const [del, setDel] = useState(null);
  const [cfg, setCfg] = useState(null);
  const [intel, setIntel] = useState(null);
  const end = useRef(null);

  const loadConvs = useCallback(() => api("/assistant/conversations").then(setConvs).catch(() => {}), []);
  useEffect(() => {
    loadConvs();
    api("/config/status").then(setCfg).catch(() => {});
    api("/assistant/intelligence").then(setIntel).catch(() => {});
  }, [loadConvs]);
  const body = useRef(null);
  useEffect(() => {            // scroll only the chat panel, never the whole page
    const el = body.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [msgs, busy]);

  const openConv = async (id) => {
    try { const c = await api(`/assistant/conversations/${id}`); setCid(id); setMsgs(c.messages); } catch (e) { toast(e.message, "danger"); }
  };
  const newConv = () => { setCid(null); setMsgs([]); };

  const send = async (t) => {
    const m = (t ?? text).trim();
    if (!m || busy) return;
    setText("");
    setMsgs((x) => [...x, { role: "user", content: m, id: `tmp${Date.now()}` }]);
    setBusy(true);
    try {
      const l = geo.loc;
      const r = await api("/assistant/chat", { method: "POST", body: { message: m, conversation_id: cid, lat: l?.lat ?? null, lon: l?.lon ?? null } });
      setCid(r.conversation_id);
      setMsgs((x) => [...x, { role: "assistant", content: r.reply, meta: r.discreet ? null : r, id: `a${Date.now()}` }]);
      if (r.actions?.includes("sos_sent")) { toast(`Emergency alert created – contacts: ${r.emergency?.delivery?.reached ?? 0} handed to the provider.`, "danger", 10000); refreshStatus(); }
      loadConvs();
    } catch (e) {
      setMsgs((x) => [...x, { role: "assistant", content: `I couldn't reach the assistant service (${e.message}). If you are in danger, press SOS or call 112.`, id: `e${Date.now()}` }]);
    }
    setBusy(false);
  };
  const action = (a) => (a === "sos" ? openSOS() : a?.ask ? send(a.ask) : nav(a));
  const remove = async () => {
    try {
      if (del === "all") await api("/assistant/conversations", { method: "DELETE" });
      else await api(`/assistant/conversations/${del}`, { method: "DELETE" });
      if (del === "all" || del === cid) newConv();
      toast("Conversation deleted", "ok"); loadConvs();
    } catch (e) { toast(e.message, "danger"); }
    setDel(null);
  };

  return (
    <div className={discreet ? "discreet rounded-2xl" : ""}>
      {discreet ? (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h1 className="font-display text-2xl font-semibold">Notes</h1>
          <button className="btn-outline btn-sm" onClick={() => setDiscreet(false)}><EyeOff size={14} />Exit discreet mode</button>
        </div>
      ) : (
        <PageHeader icon={MessageCircleHeart} art="assistant" tone="lavender" eyebrow="Always here, always discreet" tips={TIPS.assistant}
          title="Aura – AI Safety Assistant" subtitle="Understands your situation, retrieves safety guidance and nearby help, and can escalate to SOS."
          actions={<button className="btn-soft btn-sm" onClick={() => setDiscreet(true)} title="Plain text-only view that doesn't look like a safety app"><EyeOff size={14} />Discreet mode</button>} />
      )}
      {!discreet && cfg && !cfg.llm.configured && (
        <p className="mb-3 rounded-2xl bg-lavender-50 px-4 py-2 text-xs text-lavender-800">Replies come from the built-in NLP model with retrieval. Configure the selected server-side LLM provider to enable grounded generation.</p>
      )}
      {!discreet && intel && (
        <div className="mb-3 grid gap-2 rounded-2xl border border-lavender-100 bg-white/70 p-3 text-[11px] text-plum-500 sm:grid-cols-3">
          <div><span className="font-semibold text-plum-700">RAG:</span> {intel.rag.backend} · {intel.rag.chunks} chunks</div>
          <div><span className="font-semibold text-plum-700">Retrieval MRR:</span> {intel.retrieval.mrr} · {intel.retrieval.latency_ms_mean} ms</div>
          <div><span className="font-semibold text-plum-700">Agents:</span> approval-gated · SOS autonomous: no</div>
        </div>
      )}
      <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
        {!discreet && (
          <aside className="card hidden h-[calc(100vh-15rem)] flex-col p-3 lg:flex">
            <button className="btn-primary btn-sm mb-3 w-full" onClick={newConv}><Plus size={14} />New conversation</button>
            <div className="grow space-y-1 overflow-y-auto scrollbar-thin">
              {convs.length === 0 && <p className="px-2 py-6 text-center text-xs text-plum-400">No saved conversations.</p>}
              {convs.map((c) => (
                <div key={c.id} className={`group flex items-center gap-1 rounded-2xl px-3 py-2 text-sm ${c.id === cid ? "bg-lavender-100" : "hover:bg-lavender-50"}`}>
                  <button className="min-w-0 grow text-left" onClick={() => openConv(c.id)}><div className="truncate font-medium text-plum-700">{c.title}</div><div className="text-[10px] text-plum-400">{timeAgo(c.updated_at)} · {c.messages} msgs</div></button>
                  <button className="rounded-lg p-1 text-plum-300 opacity-0 hover:text-blush-600 group-hover:opacity-100" onClick={() => setDel(c.id)} aria-label="Delete conversation"><Trash2 size={14} /></button>
                </div>
              ))}
            </div>
            {convs.length > 0 && <button className="btn-ghost btn-sm mt-2" onClick={() => setDel("all")}><Trash2 size={12} />Delete all history</button>}
          </aside>
        )}
        <section className="card flex h-[calc(100vh-15rem)] min-h-[480px] min-w-0 flex-col p-0">
          <div ref={body} className="grow space-y-3 overflow-y-auto p-4 scrollbar-thin sm:p-5">
            {msgs.length === 0 && (
              <div className="flex h-full flex-col items-center justify-center text-center">
                {!discreet && <AssistantArt className="mb-2 h-32 w-40" />}
                <p className="font-semibold text-plum-700">{discreet ? "Type a note." : "Hi, I'm Aura. How can I help you stay safe?"}</p>
                {!discreet && <p className="mt-1 max-w-sm text-xs text-plum-400">{geo.loc ? `Using your ${geo.loc.source === "gps" ? "GPS" : "manual"} location for local risk and nearby help.` : "Location is off – answers won't include local risk or nearby places."}</p>}
              </div>
            )}
            {msgs.map((m) => <Bubble key={m.id} m={m} discreet={discreet} onAction={action} />)}
            <AnimatePresence>{busy && <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="flex items-center gap-2 text-xs text-plum-400"><Spinner size={14} />{discreet ? "…" : "Aura is checking safety guidance and your area…"}</motion.div>}</AnimatePresence>
            <div ref={end} />
          </div>
          {!discreet && (
            <div className="flex gap-1.5 overflow-x-auto border-t border-lavender-50 px-4 py-2.5 scrollbar-thin">
              {QUICK.map((q) => <button key={q} onClick={() => send(q)} disabled={busy} className={`shrink-0 rounded-full border px-3 py-1.5 text-xs font-medium transition ${q.includes("emergency") ? "border-blush-200 bg-blush-50 text-blush-700 hover:bg-blush-100" : "border-lavender-100 bg-lavender-50/50 text-plum-600 hover:bg-lavender-100"}`}>{q}</button>)}
            </div>
          )}
          <form className="flex gap-2 border-t border-lavender-100 p-3" onSubmit={(e) => { e.preventDefault(); send(); }}>
            <input className="input" value={text} onChange={(e) => setText(e.target.value)} placeholder={discreet ? "Type…" : "Describe your situation…"} maxLength={1000} aria-label="Message" />
            <button className="btn-primary px-4" disabled={busy || !text.trim()} aria-label="Send"><Send size={16} /></button>
          </form>
        </section>
      </div>
      <Modal open={!!del} onClose={() => setDel(null)} title={del === "all" ? "Delete all conversations?" : "Delete this conversation?"}>
        <p className="text-sm text-plum-600">This permanently removes the messages from AURA-SHIELD.</p>
        <div className="mt-5 flex gap-2"><button className="btn-danger grow" onClick={remove}><Trash2 size={14} />Delete</button><button className="btn-outline" onClick={() => setDel(null)}>Cancel</button></div>
      </Modal>
    </div>
  );
}
