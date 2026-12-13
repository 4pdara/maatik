"use client";

import { useEffect, useMemo, useState } from "react";
import { Check, RotateCcw, ScanSearch } from "lucide-react";
import { EngineError, decideReview, getPage, getReview, startReview, waitForJob, type Review, type ReviewItem } from "@/lib/api";
import type { Line } from "@/lib/types";
import { Modal } from "./Modal";
import { useNarrow } from "./StripView";

const ICON = { size: 18, strokeWidth: 1.6 } as const;

/** The AI review of a page (engine/maatik_engine/review.py), as a comparison table: what our
 *  model read, what Claude sees in the scan, the kind of mistake, and its state. Corrections
 *  that only move a space or add quote marks were put in already (green, "תוקן"); the others
 *  are offered, to tick and approve together. Every correction can be taken back. */
export function ReviewDialog({ slug, pageNo, lines, onClose, beforeRun, afterChange, onPickLine }: {
  slug: string; pageNo: number; lines: Line[]; onClose: () => void;
  /** Save the editor's work before the engine changes the page. True when all is saved. */
  beforeRun: () => Promise<boolean>;
  /** Load the page again after the engine changed it. */
  afterChange: () => Promise<void>;
  onPickLine: (n: number) => void;
}) {
  const [review, setReview] = useState<Review | null>(null);
  const [busy, setBusy] = useState<"load" | "run" | "save" | null>("load");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [all, setAll] = useState(false);
  const phone = useNarrow();

  useEffect(() => {
    getReview(slug, pageNo).then(setReview).catch(() => setReview(null)).finally(() => setBusy(null));
  }, [slug, pageNo]);

  async function run() {
    setBusy("run"); setMsg(null);
    try {
      if (!(await beforeRun())) { setMsg({ ok: false, text: "לא הצלחתי לשמור קודם את השינויים בעמוד. נסה שוב." }); return; }
      const { job_id } = await startReview(slug, pageNo);
      const r = await waitForJob<{ review?: Review; error?: string; usd?: number; month_usd?: number; cap_usd?: number }>(job_id, 8 * 60_000);
      if (r.error || !r.review) { setMsg({ ok: false, text: r.error ?? "הבדיקה לא החזירה תשובה." }); return; }
      setReview(r.review);
      setPicked(new Set());
      await afterChange();
      const applied = r.review.items.filter((i) => i.status === "applied").length;
      setMsg({ ok: true, text: `הבדיקה הסתיימה. עלתה ${((r.usd ?? 0) * 100).toFixed(1)} סנט; החודש ${(r.month_usd ?? 0).toFixed(2)}$ מתוך ${(r.cap_usd ?? 10).toFixed(0)}$.${applied ? ` ${applied} תיקונים ברורים הוכנסו לעמוד.` : ""}` });
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(null);
    }
  }

  async function decide(accept: string[], reject: string[]) {
    if (!review || (!accept.length && !reject.length)) return;
    setBusy("save"); setMsg(null);
    try {
      if (!(await beforeRun())) { setMsg({ ok: false, text: "לא הצלחתי לשמור קודם את השינויים בעמוד. נסה שוב." }); return; }
      const page = await getPage(slug, pageNo);  // the revision the engine has now
      const r = await decideReview(slug, pageNo, page.revision, accept, reject);
      setReview(r.review);
      setPicked(new Set());
      await afterChange();
      const parts = [];
      if (r.result.accepted) parts.push(`${r.result.accepted} תיקונים אושרו`);
      if (r.result.undone) parts.push(`${r.result.undone} תיקונים בוטלו`);
      if (r.result.rejected) parts.push(`${r.result.rejected} הצעות נדחו`);
      if (r.result.missing.length) parts.push(`${r.result.missing.length} לא נמצאו עוד בשורה (הטקסט השתנה בינתיים)`);
      setMsg({ ok: !r.result.missing.length, text: parts.join(". ") + "." });
    } catch (e) {
      setMsg({ ok: false, text: e instanceof EngineError && e.status === 409 ? "העמוד השתנה בינתיים. נסה שוב." : (e as Error).message });
    } finally {
      setBusy(null);
    }
  }

  const items = review?.items ?? [];
  const offered = items.filter((i) => i.status === "suggested");
  const counts = useMemo(() => ({
    applied: items.filter((i) => i.status === "applied").length,
    accepted: items.filter((i) => i.status === "accepted").length,
    suggested: offered.length,
    rejected: items.filter((i) => i.status === "rejected").length,
  }), [items, offered.length]);
  const toggle = (id: string) => setPicked((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  return (
    <Modal title={`בדיקת AI לעמוד ${pageNo}`} wide onClose={() => { if (!busy || busy === "load") onClose(); }}>
      <p className="m-0 text-[15px] text-muted">
        Claude בודק כל שורה מול הסריקה, בקטעים של כמה שורות. תיקון שרק מפריד מילים מחוברות, מחבר מילה מפוצלת או מוסיף גרשיים
        (כל האותיות נשארות אותן אותיות) נכנס לבד לשורות שעוד לא אושרו. כל תיקון אחר הוא הצעה: מסמנים ומאשרים.
        ראשי תיבות לא נפתחים, ושורות מאושרות לא משתנות בלי אישור.
      </p>
      <div className="flex flex-wrap items-center gap-3">
        <button className="btn btn-primary" onClick={run} disabled={!!busy}>
          <ScanSearch {...ICON} /> {busy === "run" ? "Claude בודק את העמוד… (עד שתי דקות)" : review ? "בדוק שוב" : "בדוק את העמוד"}
        </button>
        {review && (
          <span className="num text-[14px] text-muted">
            בדיקה מ-{new Date(review.at).toLocaleString("he-IL", { day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Jerusalem" })}
            {" · "}{(review.usd * 100).toFixed(1)} סנט
          </span>
        )}
      </div>
      {msg && <p className={`m-0 border px-3 py-2 text-[15px] ${msg.ok ? "border-line bg-surface" : "border-danger text-danger"}`} role="status">{msg.text}</p>}
      {busy === "load" && <p className="m-0 text-muted">טוען…</p>}
      {review && !items.length && <p className="m-0">Claude לא מצא בעמוד הזה מקומות שלא מתאימים לסריקה.</p>}
      {review && review.errors.length > 0 && (
        <p className="m-0 text-[14px] text-danger">{review.errors.length} מתוך {review.bands} קטעים לא נבדקו ({review.errors[0]}). אפשר לבדוק שוב.</p>
      )}

      {items.length > 0 && (
        <>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[14px]">
            {counts.applied > 0 && <span><span className="rv-ok px-1.5">{counts.applied}</span> תוקנו אוטומטית</span>}
            {counts.accepted > 0 && <span><span className="rv-ok px-1.5">{counts.accepted}</span> אושרו</span>}
            {counts.suggested > 0 && <span><b className="num">{counts.suggested}</b> הצעות לבדיקה</span>}
            {counts.rejected > 0 && <span className="text-muted"><span className="num">{counts.rejected}</span> נדחו</span>}
          </div>
          {phone ? (
            <ul className="m-0 grid list-none gap-2 p-0">
              {items.map((it) => <Card key={it.id} it={it} picked={picked.has(it.id)} onToggle={() => toggle(it.id)}
                                       busy={!!busy} onDecide={decide} onPickLine={(n) => { onPickLine(n); onClose(); }} />)}
            </ul>
          ) : (
          <div className="max-h-[52dvh] overflow-auto border border-line">
            <table className="rv-table w-full border-collapse text-[15px]">
              <thead>
                <tr className="text-[13px] text-muted">
                  <th className="w-8"><span className="sr-only">בחירה</span></th>
                  <th>שורה</th><th>המודל קרא</th><th>התיקון</th><th>סוג הטעות</th><th>מצב</th>
                </tr>
              </thead>
              <tbody>
                {items.map((it) => <Row key={it.id} it={it} picked={picked.has(it.id)} onToggle={() => toggle(it.id)}
                                        busy={!!busy} onDecide={decide} onPickLine={(n) => { onPickLine(n); onClose(); }} />)}
              </tbody>
            </table>
          </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <button className="btn" disabled={!!busy || !offered.length}
                    onClick={() => setPicked(picked.size === offered.length ? new Set() : new Set(offered.map((i) => i.id)))}>
              {picked.size === offered.length && offered.length ? "בטל את הסימון" : `סמן את כל ההצעות (${offered.length})`}
            </button>
            <button className="btn btn-primary" disabled={!!busy || !picked.size} onClick={() => decide([...picked], [])}>
              <Check {...ICON} /> {busy === "save" ? "שומר…" : `אשר את המסומנים (${picked.size})`}
            </button>
            <button className="btn" disabled={!!busy || !picked.size} onClick={() => decide([], [...picked])}>דחה את המסומנים</button>
          </div>
        </>
      )}

      {review && (
        <details open={all} onToggle={(e) => setAll((e.target as HTMLDetailsElement).open)} className="border-t border-line pt-2">
          <summary className="cursor-pointer text-[15px]">השוואה של כל השורות בעמוד: מה המודל קרא מול הטקסט עכשיו</summary>
          {all && <AllLines lines={lines} items={items} />}
        </details>
      )}
    </Modal>
  );
}

function Row({ it, picked, onToggle, busy, onDecide, onPickLine }: {
  it: ReviewItem; picked: boolean; onToggle: () => void; busy: boolean;
  onDecide: (accept: string[], reject: string[]) => void; onPickLine: (n: number) => void;
}) {
  const done = it.status === "applied" || it.status === "accepted";
  return (
    <tr className={done ? "rv-ok-row" : it.status === "rejected" ? "text-muted" : ""}>
      <td className="text-center">
        {it.status === "suggested" && (
          <input type="checkbox" className="h-[18px] w-[18px] accent-[var(--accent)]" checked={picked} onChange={onToggle}
                 aria-label={`סמן את התיקון בשורה ${it.line_no}: ${it.from} ← ${it.to}`} />
        )}
      </td>
      <td className="num">{it.line_no ? <button className="link link-inline" onClick={() => onPickLine(it.line_no!)}>{it.line_no}</button> : "—"}</td>
      <td className="font-text text-[18px]"><bdi className={it.status === "rejected" ? "" : "line-through decoration-[var(--danger)] decoration-1"}>{it.from}</bdi></td>
      <td className="font-text text-[18px]"><bdi className={it.status === "rejected" ? "line-through" : ""}>{it.to}</bdi></td>
      <td>
        <span className="block">{it.kind_label}</span>
        {it.why && <span className="block text-[13px] text-muted">{it.why}</span>}
        {it.approved_line && <span className="block text-[13px] text-muted">שורה מאושרת</span>}
      </td>
      <td className="whitespace-nowrap">
        {it.status === "applied" && <span className="rv-ok px-1.5 py-0.5 text-[13px]">תוקן אוטומטית</span>}
        {it.status === "accepted" && <span className="rv-ok px-1.5 py-0.5 text-[13px]">אושר</span>}
        {it.status === "suggested" && <span className="text-[13px] text-muted">הצעה</span>}
        {it.status === "rejected" && <span className="text-[13px]">נדחה</span>}
        {done && <button className="link link-inline ms-2 text-[13px]" disabled={busy} onClick={() => onDecide([], [it.id])}><RotateCcw size={13} strokeWidth={1.6} /> בטל</button>}
        {it.status === "rejected" && <button className="link link-inline ms-2 text-[13px]" disabled={busy} onClick={() => onDecide([it.id], [])}>החזר</button>}
      </td>
    </tr>
  );
}

/** One correction as a card (phone). */
function Card({ it, picked, onToggle, busy, onDecide, onPickLine }: {
  it: ReviewItem; picked: boolean; onToggle: () => void; busy: boolean;
  onDecide: (accept: string[], reject: string[]) => void; onPickLine: (n: number) => void;
}) {
  const done = it.status === "applied" || it.status === "accepted";
  return (
    <li className={`grid gap-1 border border-line px-3 py-2 ${done ? "rv-ok-row bg-[rgba(46,138,79,0.07)]" : it.status === "rejected" ? "text-muted" : "bg-surface"}`}>
      <div className="flex items-center gap-2">
        {it.status === "suggested" && (
          <input type="checkbox" className="h-[22px] w-[22px] accent-[var(--accent)]" checked={picked} onChange={onToggle}
                 aria-label={`סמן את התיקון בשורה ${it.line_no}: ${it.from} ← ${it.to}`} />
        )}
        <span className="text-[14px] text-muted">שורה {it.line_no ? <button className="link link-inline num" onClick={() => onPickLine(it.line_no!)}>{it.line_no}</button> : "—"}</span>
        <span className="flex-1" />
        {it.status === "applied" && <span className="rv-ok px-1.5 py-0.5 text-[13px]">תוקן אוטומטית</span>}
        {it.status === "accepted" && <span className="rv-ok px-1.5 py-0.5 text-[13px]">אושר</span>}
        {it.status === "suggested" && <span className="text-[13px] text-muted">הצעה</span>}
        {it.status === "rejected" && <span className="text-[13px]">נדחה</span>}
      </div>
      <div className="font-text text-[19px]">
        <bdi className={it.status === "rejected" ? "" : "line-through decoration-[var(--danger)] decoration-1"}>{it.from}</bdi>
        <span className="mx-2 text-muted">←</span>
        <bdi className={it.status === "rejected" ? "line-through" : ""}>{it.to}</bdi>
      </div>
      <div className="text-[14px]">{it.kind_label}{it.why ? <span className="text-muted"> · {it.why}</span> : null}{it.approved_line ? <span className="text-muted"> · שורה מאושרת</span> : null}</div>
      {done && <button className="link link-inline self-start text-[14px]" disabled={busy} onClick={() => onDecide([], [it.id])}>בטל את התיקון</button>}
      {it.status === "rejected" && <button className="link link-inline self-start text-[14px]" disabled={busy} onClick={() => onDecide([it.id], [])}>החזר</button>}
    </li>
  );
}

/** Every line of the page: what our model read, and the text now with the AI's corrections in green. */
function AllLines({ lines, items }: { lines: Line[]; items: ReviewItem[] }) {
  const byLine = new Map<string, ReviewItem[]>();
  for (const it of items) byLine.set(it.line_id, [...(byLine.get(it.line_id) ?? []), it]);
  const body = lines.filter((l) => l.region !== "decoration" && (l.text || l.engine_text));
  return (
    <div className="mt-2 max-h-[45dvh] overflow-auto border border-line">
      <table className="rv-table w-full border-collapse text-[15px]">
        <thead><tr className="text-[13px] text-muted"><th>שורה</th><th>המודל קרא</th><th>הטקסט עכשיו</th></tr></thead>
        <tbody>
          {body.map((l) => {
            const its = byLine.get(l.id) ?? [];
            const fixed = its.filter((i) => i.status === "applied" || i.status === "accepted").map((i) => i.to);
            return (
              <tr key={l.id} className={l.status === "approved" ? "bg-[var(--approved-bg)]" : ""}>
                <td className="num">{lines.indexOf(l) + 1}</td>
                <td className="font-text text-[17px]"><bdi>{l.engine_text || "—"}</bdi></td>
                <td className="font-text text-[17px]"><bdi><Marked text={l.text} marks={fixed} /></bdi>
                  {its.some((i) => i.status === "suggested") && <span className="block text-[13px] text-muted">{its.filter((i) => i.status === "suggested").length} הצעות בטבלה למעלה</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** The text with each of `marks` (words the AI put in) in green. */
function Marked({ text, marks }: { text: string; marks: string[] }) {
  if (!marks.length) return <>{text}</>;
  const parts: React.ReactNode[] = [];
  let rest = text, k = 0;
  while (rest) {
    let at = -1, which = "";
    for (const m of marks) { const i = rest.indexOf(m); if (i >= 0 && (at < 0 || i < at)) { at = i; which = m; } }
    if (at < 0) { parts.push(rest); break; }
    if (at > 0) parts.push(rest.slice(0, at));
    parts.push(<span key={k++} className="rv-ok">{which}</span>);
    rest = rest.slice(at + which.length);
  }
  return <>{parts}</>;
}
