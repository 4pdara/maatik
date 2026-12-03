"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { PERMISSIONS, SCRIPT_TYPES } from "@/lib/labels";

export { PERMISSIONS, SCRIPT_TYPES };

async function saveMeta(slug: string, patch: Record<string, unknown>): Promise<string | null> {
  const r = await fetch(`/api/engine/v1/manuscripts/${slug}/meta`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch),
  });
  if (r.ok) return null;
  const data = await r.json().catch(() => ({}));
  return typeof data.detail === "string" ? data.detail : `שגיאה ${r.status}`;
}

/** The manuscript's display name (from its ⋮ menu). The address, pages and models stay. */
export function RenameForm({ slug, name, onDone }: { slug: string; name: string; onDone: () => void }) {
  const router = useRouter();
  const [draft, setDraft] = useState(name);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const clean = draft.trim().replace(/\s+/g, " ");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!clean || clean === name) return;
    setBusy(true); setError(null);
    const err = await saveMeta(slug, { name: clean });
    setBusy(false);
    if (err) { setError(err); return; }
    router.refresh();
    onDone();
  }
  return (
    <form className="grid gap-3" onSubmit={submit}>
      <label className="grid gap-1.5">
        <span className="font-medium">השם שמופיע ברשימה, בראש הדף ובייצוא</span>
        <input className="min-h-12 border border-line-strong bg-white px-3 text-[17px]" value={draft} maxLength={200} dir="auto" autoFocus
               onChange={(e) => setDraft(e.target.value)} disabled={busy} />
        <span className="eyebrow">הכתובת של כתב היד, העמודים והמודלים לא משתנים.</span>
      </label>
      {error && <p className="m-0 text-danger" role="alert">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <button type="submit" className="btn btn-primary phone:flex-1" disabled={!clean || clean === name || busy}>{busy ? "שומר…" : "שמור"}</button>
        <button type="button" className="btn phone:flex-1" onClick={onDone} disabled={busy}>ביטול</button>
      </div>
    </form>
  );
}

/** Script type (which shared model reads it) and whether it may teach the shared models.
 *  Each change is saved at once. */
export function ScriptForm({ slug, scriptType, permission, isAdmin }: {
  slug: string; scriptType: string | null; permission: string; isAdmin: boolean;
}) {
  const router = useRouter();
  const [st, setSt] = useState(scriptType ?? "");
  const [perm, setPerm] = useState(permission);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  async function save(patch: Record<string, unknown>) {
    const err = await saveMeta(slug, patch);
    setMsg(err ? { ok: false, text: err } : { ok: true, text: "נשמר." });
    if (!err) router.refresh();
    return !err;
  }
  return (
    <div className="grid gap-4">
      <label className="grid gap-1.5">
        <span className="font-medium">סוג הכתב</span>
        <select className="min-h-12 border border-line-strong bg-white px-3" value={st}
                onChange={async (e) => { const v = e.target.value; if (await save({ script_type: v || null })) setSt(v); }}>
          <option value="">לא נקבע</option>
          {Object.entries(SCRIPT_TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <span className="eyebrow">קובע איזה מודל קורא את כתב היד כל עוד אין לו מודל מכויל משלו.</span>
      </label>
      <label className="grid gap-1.5">
        <span className="font-medium">מותר ללמד ממנו את המודל הכללי ואת מודל סוג הכתב?</span>
        <select className="min-h-12 border border-line-strong bg-white px-3 disabled:opacity-60" value={perm} disabled={!isAdmin}
                onChange={async (e) => { const v = e.target.value; if (await save({ training_permission: v })) setPerm(v); }}>
          {Object.entries(PERMISSIONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <span className="eyebrow">
          {isAdmin ? "רק מנהל קובע. הטקסט עצמו לא מוצג לאף לקוח אחר: רק המודל לומד ממנו." : "רק מנהל יכול לשנות."}
        </span>
      </label>
      {msg && <p className={`m-0 ${msg.ok ? "text-muted" : "text-danger"}`} role="status">{msg.text}</p>}
    </div>
  );
}
