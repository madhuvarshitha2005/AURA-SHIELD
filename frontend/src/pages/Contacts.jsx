import { BellRing, Eye, Mail, Pencil, Phone, Plus, Send, Trash2, UserPlus, Users } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { TIPS } from "../tips.js";
import { api, fmtDateTime } from "../api";
import { useApp } from "../App.jsx";
import ContactForm from "../components/ContactForm.jsx";
import { DeliveryStatus, Empty, ErrorNote, Loading, Modal, Note, PageHeader } from "../components/ui.jsx";

const PREFS = [["notify_on_sos", "SOS", "chip-blush"], ["can_view_location", "Live journeys", "chip"], ["notify_on_journey", "Journey updates", "chip-gray"], ["notify_on_checkin", "Missed check-ins", "chip-amber"], ["notify_on_risk", "Critical-risk", "chip-gray"]];

export default function Contacts() {
  const { toast, user } = useApp();
  const [list, setList] = useState(null);
  const [err, setErr] = useState("");
  const [edit, setEdit] = useState(null);         // null | "new" | contact
  const [view, setView] = useState(null);
  const [del, setDel] = useState(null);
  const [testing, setTesting] = useState(null);
  const [outbox, setOutbox] = useState([]);
  const providers = user.notification_providers || {};

  const load = useCallback(async () => {
    try { const [c, n] = await Promise.all([api("/contacts"), api("/notifications")]); setList(c); setOutbox(n); setErr(""); }
    catch (e) { setErr(e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const test = async (c) => {
    setTesting(c.id);
    try {
      const r = await api(`/contacts/${c.id}/test`, { method: "POST" });
      const s = r.notification.status;
      toast(s === "delivered" ? `Test message delivered to ${c.name} via ${r.notification.channel}.` : (s === "accepted" || s === "sent") ? `Test message handed to the ${r.notification.channel === "email" ? "e-mail" : "SMS"} provider for ${c.name} – delivery not yet confirmed.` : s === "no_provider" ? `Not delivered: no ${r.notification.channel === "email" ? "e-mail" : "SMS"} provider is configured on the server.` : s === "failed" ? `Delivery failed: ${r.notification.error}` : "This contact has no phone/e-mail for the chosen channel.", ["delivered", "accepted", "sent"].includes(s) ? "ok" : "warn", 9000);
      load();
    } catch (e) { toast(e.message, "danger"); }
    setTesting(null);
  };
  const remove = async () => {
    try { await api(`/contacts/${del.id}`, { method: "DELETE" }); toast(`${del.name} removed`, "ok"); load(); } catch (e) { toast(e.message, "danger"); }
    setDel(null);
  };
  const openView = async (c) => { try { setView(await api(`/contacts/${c.id}`)); } catch (e) { toast(e.message, "danger"); } };

  return (
    <div>
      <PageHeader icon={Users} art="contacts" tone="blush" eyebrow="Your circle of care" tips={TIPS.contacts} title="Trusted Contacts" subtitle="The people who are alerted when you need help" actions={<button className="btn-primary" onClick={() => setEdit("new")} disabled={list?.length >= 10}><UserPlus size={16} />Add contact</button>} />
      <ErrorNote onRetry={load}>{err}</ErrorNote>
      {!providers.sms && !providers.email && <div className="mb-5"><Note tone="amber" icon={BellRing}>No SMS or e-mail provider is configured on this server, so alerts are recorded in the outbox below but <b>not delivered</b>. Configure Twilio (SMS) or SMTP (e-mail) to deliver them.</Note></div>}
      {!list ? <Loading /> : list.length === 0 ? (
        <Empty art="contacts" title="No trusted contacts yet" text="Add at least one person so SOS, missed check-ins and Follow-Me links can reach someone." action={<button className="btn-primary" onClick={() => setEdit("new")}><Plus size={16} />Add your first contact</button>} />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {list.map((c) => (
            <div key={c.id} className="card flex flex-col">
              <div className="flex items-start gap-3">
                <div className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-gradient-to-br from-lavender-200 to-blush-200 text-lg font-bold text-lavender-800">{c.name[0]}</div>
                <div className="min-w-0 grow"><div className="truncate font-semibold text-plum-800">{c.name}</div><div className="text-xs text-plum-400">{c.relation || "Trusted contact"} · prefers {c.preferred_channel}</div></div>
              </div>
              <div className="mt-3 space-y-1 text-sm text-plum-600">
                {c.phone && <div className="flex items-center gap-2"><Phone size={14} className="text-plum-300" />{c.phone}</div>}
                {c.email && <div className="flex items-center gap-2 truncate"><Mail size={14} className="text-plum-300" />{c.email}</div>}
              </div>
              <div className="mt-3 flex flex-wrap gap-1">{PREFS.filter(([k]) => c[k]).map(([k, l, cls]) => <span key={k} className={cls}>{l}</span>)}</div>
              <div className="mt-4 flex flex-wrap gap-1.5 border-t border-lavender-50 pt-3">
                <button className="btn-ghost btn-sm" onClick={() => openView(c)}><Eye size={13} />Details</button>
                <button className="btn-ghost btn-sm" onClick={() => setEdit(c)}><Pencil size={13} />Edit</button>
                <button className="btn-ghost btn-sm" onClick={() => test(c)} disabled={testing === c.id}><Send size={13} />{testing === c.id ? "Sending…" : "Test"}</button>
                <button className="btn-ghost btn-sm ml-auto text-blush-600" onClick={() => setDel(c)} aria-label={`Delete ${c.name}`}><Trash2 size={13} /></button>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="card mt-6">
        <div className="card-title mb-1"><BellRing size={18} className="text-lavender-500" />Notification outbox</div>
        <p className="mb-3 text-xs text-plum-400">Every alert AURA-SHIELD tried to send, with its real delivery status.</p>
        {outbox.length === 0 ? <p className="text-sm text-plum-400">No notifications yet.</p> : (
          <div className="max-h-96 space-y-2 overflow-y-auto scrollbar-thin">
            {outbox.map((n) => (
              <div key={n.id} className="rounded-2xl bg-lavender-50/50 px-3 py-2 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-plum-400"><span>{fmtDateTime(n.created_at)} · to <b className="text-plum-600">{n.contact_name}</b> · {n.channel || "no channel"} · {n.kind}</span><DeliveryStatus status={n.status} /></div>
                <div className="mt-1 text-plum-600">{n.message}</div>
                {n.error && <div className="mt-1 text-xs text-blush-600">{n.error}</div>}
              </div>
            ))}
          </div>
        )}
      </div>

      <Modal open={!!edit} onClose={() => setEdit(null)} title={edit === "new" ? "Add trusted contact" : `Edit ${edit?.name}`} wide>
        <ContactForm initial={edit === "new" ? null : edit} onCancel={() => setEdit(null)} onSaved={(c) => { toast(`${c.name} saved`, "ok"); setEdit(null); load(); }} />
      </Modal>
      <Modal open={!!view} onClose={() => setView(null)} title={view?.name} wide>
        {view && (
          <div className="space-y-3 text-sm">
            <div className="grid grid-cols-2 gap-2 text-xs">
              <div><span className="text-plum-400">Phone</span><br /><b>{view.phone || "–"}</b></div><div><span className="text-plum-400">E-mail</span><br /><b>{view.email || "–"}</b></div>
              <div><span className="text-plum-400">Relation</span><br /><b>{view.relation || "–"}</b></div><div><span className="text-plum-400">Added</span><br /><b>{fmtDateTime(view.created_at)}</b></div>
            </div>
            <div className="flex flex-wrap gap-1">{PREFS.map(([k, l]) => <span key={k} className={view[k] ? "chip-green" : "chip-gray"}>{view[k] ? "✓" : "✗"} {l}</span>)}</div>
            <div className="label">Recent notifications</div>
            {view.recent_notifications.length === 0 ? <p className="text-plum-400">None yet.</p> : view.recent_notifications.map((n) => (
              <div key={n.id} className="rounded-2xl bg-lavender-50/60 px-3 py-2 text-xs"><div className="flex justify-between"><span>{fmtDateTime(n.created_at)} · {n.kind}</span><DeliveryStatus status={n.status} /></div><div className="mt-1 text-plum-600">{n.message}</div></div>
            ))}
          </div>
        )}
      </Modal>
      <Modal open={!!del} onClose={() => setDel(null)} title={`Remove ${del?.name}?`}>
        <p className="text-sm text-plum-600">They will no longer receive any alerts from you.</p>
        <div className="mt-5 flex gap-2"><button className="btn-danger grow" onClick={remove}><Trash2 size={14} />Remove</button><button className="btn-outline" onClick={() => setDel(null)}>Cancel</button></div>
      </Modal>
    </div>
  );
}
