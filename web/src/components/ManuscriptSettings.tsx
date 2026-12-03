"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { PERMISSIONS, SCRIPT_TYPES } from "@/lib/labels";

export { PERMISSIONS, SCRIPT_TYPES };

/** Display name, script type (which shared model reads it) and whether it may teach the shared models. */
export function ManuscriptSettings({ slug, name, scriptType, permission, isAdmin }: {
  slug: string; name: string; scriptType: string | null; permission: string; isAdmin: boolean;
}) {
  const router = useRouter();
  const [saved, setSaved] = useState(name);
  const [draft, setDraft] = useState(name);
  const [st, setSt] = useState(scriptType ?? "");
  const [perm, setPerm] = useState(permission);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function save(patch: Record<string, unknown>) {
    const r = await fetch(`/api/engine/v1/manuscripts/${slug}/meta`, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) { setMsg({ ok: false, text: typeof data.detail === "string" ? data.detail : `שגיאה ${r.status}` }); return false; }
    setMsg({ ok: true, text: "נשמר." });
    return true;
  }

  const clean = draft.trim().replace(/\s+/g, " ");
  async function rename() {
    if (!clean || clean === saved) return;
    if (await save({ name: clean })) { setSaved(clean); setDraft(clean); router.refresh(); }
  }

  return (
    <details className="border border-line bg-surface px-4 py-3">
      <summary className="cursor-pointer">
        <span className="font-medium">הגדרות כתב היד</span>{" "}
        <span className="eyebrow">· סוג כתב: {st ? SCRIPT_TYPES[st] : "לא נקבע"} · לימוד המודל הכללי: {perm === "none" ? "לא" : "כן"}</span>
      </summary>
      <div className="mt-3 grid max-w-[620px] gap-4">
        <form className="grid gap-1" onSubmit={(e) => { e.preventDefault(); rename(); }}>
          <label htmlFor="ms-name">שם התצוגה</label>
          <div className="flex flex-wrap gap-2">
            <input id="ms-name" className="min-w-0 flex-1 basis-[240px] border border-line bg-paper px-2 py-1"
                   value={draft} maxLength={200} onChange={(e) => setDraft(e.target.value)} />
            <button type="submit" className="btn" disabled={!clean || clean === saved}>שמור שם</button>
          </div>
          <span className="eyebrow">השם שמופיע ברשימה ובראש הדף. הכתובת של כתב היד, הדפים והמודלים לא משתנים.</span>
        </form>
        <label className="grid gap-1">
          <span>סוג הכתב</span>
          <select className="border border-line bg-paper px-2 py-1" value={st}
                  onChange={async (e) => { const v = e.target.value; if (await save({ script_type: v || null })) setSt(v); }}>
            <option value="">לא נקבע</option>
            {Object.entries(SCRIPT_TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <span className="eyebrow">קובע איזה מודל קורא את כתב היד כל עוד אין לו מודל מכויל משלו.</span>
        </label>
        <label className="grid gap-1">
          <span>האם כתב היד הזה יכול ללמד את המודל הכללי ואת מודל סוג הכתב?</span>
          <select className="border border-line bg-paper px-2 py-1" value={perm} disabled={!isAdmin}
                  onChange={async (e) => { const v = e.target.value; if (await save({ training_permission: v })) setPerm(v); }}>
            {Object.entries(PERMISSIONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <span className="eyebrow">
            {isAdmin ? "רק מנהל קובע. הטקסט עצמו לא מוצג לאף לקוח אחר: רק המודל לומד ממנו." : "רק מנהל יכול לשנות."}
          </span>
        </label>
        {msg && <p className={`m-0 ${msg.ok ? "text-muted" : "text-danger"}`} role="status">{msg.text}</p>}
      </div>
    </details>
  );
}
