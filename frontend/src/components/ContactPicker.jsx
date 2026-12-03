import { Check, UserPlus } from "lucide-react";
import { Link } from "react-router-dom";

/** Multi-select of trusted contacts. `value` = array of ids. */
export default function ContactPicker({ contacts, value, onChange, filter, emptyText = "No trusted contacts yet." }) {
  const list = filter ? contacts.filter(filter) : contacts;
  if (!contacts.length)
    return <div className="flex items-center justify-between gap-2 rounded-2xl bg-amber-50 px-3 py-2 text-xs text-amber-800">{emptyText}<Link to="/contacts" className="btn-sm btn-outline"><UserPlus size={12} />Add</Link></div>;
  const toggle = (id) => onChange(value.includes(id) ? value.filter((x) => x !== id) : [...value, id]);
  return (
    <div className="flex flex-wrap gap-2">
      {list.map((c) => {
        const on = value.includes(c.id);
        return (
          <button type="button" key={c.id} onClick={() => toggle(c.id)} aria-pressed={on}
            className={`flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-semibold transition ${on ? "border-lavender-400 bg-lavender-100 text-lavender-800" : "border-lavender-100 bg-white text-plum-400"}`}>
            <span className={`grid h-4 w-4 place-items-center rounded-full ${on ? "bg-lavender-500 text-white" : "bg-lilac-100"}`}>{on && <Check size={10} />}</span>{c.name}
          </button>
        );
      })}
      {list.length === 0 && <span className="text-xs text-plum-400">No contacts match this setting.</span>}
    </div>
  );
}
