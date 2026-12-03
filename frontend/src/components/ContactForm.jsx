import { useState } from "react";
import { api } from "../api";
import { ErrorNote, Field, Toggle } from "./ui.jsx";

export const EMPTY_CONTACT = {
  name: "", phone: "", email: "", relation: "", can_view_location: true, notify_on_sos: true,
  notify_on_journey: true, notify_on_checkin: true, notify_on_risk: false, preferred_channel: "auto",
};

export function toForm(c) {
  return { ...EMPTY_CONTACT, ...c, phone: c.phone || "", email: c.email || "", relation: c.relation || "",
    ...Object.fromEntries(["can_view_location", "notify_on_sos", "notify_on_journey", "notify_on_checkin", "notify_on_risk"].map((k) => [k, !!c[k]])) };
}

export default function ContactForm({ initial, onSaved, onCancel, compact = false }) {
  const [f, setF] = useState(initial ? toForm(initial) : EMPTY_CONTACT);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v?.target ? v.target.value : v }));

  const save = async (e) => {
    e.preventDefault(); setErr("");
    if (!f.phone && !f.email) return setErr("Add a phone number or an e-mail so alerts can reach this person.");
    setBusy(true);
    const body = { ...f, phone: f.phone || null, email: f.email || null, relation: f.relation || null };
    delete body.id; delete body.user_id; delete body.created_at; delete body.updated_at; delete body.recent_notifications;
    try {
      const r = initial?.id ? await api(`/contacts/${initial.id}`, { method: "PUT", body }) : await api("/contacts", { method: "POST", body });
      onSaved?.(r);
      if (!initial) setF(EMPTY_CONTACT);
    } catch (ex) { setErr(ex.message); }
    setBusy(false);
  };

  return (
    <form onSubmit={save} className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name"><input className="input" value={f.name} onChange={set("name")} required minLength={2} placeholder="e.g. Asha Rao" /></Field>
        <Field label="Relation"><input className="input" value={f.relation} onChange={set("relation")} placeholder="Mother, friend, roommate…" /></Field>
        <Field label="Phone"><input className="input" value={f.phone} onChange={set("phone")} placeholder="+91 98xxxxxxxx" inputMode="tel" /></Field>
        <Field label="E-mail"><input className="input" type="email" value={f.email} onChange={set("email")} placeholder="name@example.com" /></Field>
      </div>
      {!compact && (
        <>
          <Field label="Preferred channel">
            <select className="select" value={f.preferred_channel} onChange={set("preferred_channel")}>
              <option value="auto">Automatic (SMS, then e-mail)</option><option value="sms">SMS only</option><option value="email">E-mail only</option>
            </select>
          </Field>
          <div className="rounded-2xl bg-lavender-50/60 px-4 py-1">
            <Toggle on={f.notify_on_sos} onChange={set("notify_on_sos")} label="Emergency SOS alerts" hint="Always recommended" />
            <Toggle on={f.can_view_location} onChange={set("can_view_location")} label="Can follow my live journeys" hint="Receives private Follow-Me links" />
            <Toggle on={f.notify_on_journey} onChange={set("notify_on_journey")} label="Journey updates & route deviations" />
            <Toggle on={f.notify_on_checkin} onChange={set("notify_on_checkin")} label="Missed check-in alerts" />
            <Toggle on={f.notify_on_risk} onChange={set("notify_on_risk")} label="Critical-risk area alerts" hint="Only if you enable this in risk-alert settings" />
          </div>
        </>
      )}
      <ErrorNote>{err}</ErrorNote>
      <div className="flex gap-2">
        <button className="btn-primary" disabled={busy}>{busy ? "Saving…" : initial?.id ? "Save changes" : "Add contact"}</button>
        {onCancel && <button type="button" className="btn-outline" onClick={onCancel}>Cancel</button>}
      </div>
    </form>
  );
}
