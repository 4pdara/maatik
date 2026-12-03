"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { FileUp, X } from "lucide-react";

interface Score { cer: number | null; wer: number | null; lines: number; chars: number; words: number }
interface PageRep {
  page: number; written: boolean; protected: boolean; lines: number; approved: number; suggested: number;
  unmatched: number; heading: number; folio: number; catchword: number; model_alone: Score | null;
}
export interface ImportReport {
  file: string; at: string; dry_run: boolean;
  transcription: { chars: number; words: number; notes_in_brackets: number; unused_tail_chars: number; unused_tail_start: string };
  pages: PageRep[];
  totals: { lines: number; approved: number; suggested: number; unmatched: number; heading: number; folio: number; catchword: number };
  pages_written: number; pages_protected: number[];
  model_alone: (Score & { models: string[] }) | null;
}

const pct = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(1)}%`);

/** "Upload a transcription": a Word or text file with the whole manuscript, split over the
 *  recognised lines. First a preview (nothing is saved), then the person applies it. */
export function TranscriptionImport({ slug, startOpen = false, onClose }: {
  slug: string;
  /** Opened from elsewhere (the manuscript's ⋮ menu): no button of its own; closing calls onClose. */
  startOpen?: boolean; onClose?: () => void;
}) {
  const [open, setOpenState] = useState(startOpen);
  const setOpen = (o: boolean) => { setOpenState(o); if (!o) onClose?.(); };
  const [file, setFile] = useState<File | null>(null);
  const [rep, setRep] = useState<ImportReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const router = useRouter();
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) setOpen(false); };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [open, busy]);

  async function send(f: File, dryRun: boolean) {
    setBusy(true); setError(null);
    try {
      const r = await fetch(`/api/engine/v1/manuscripts/${slug}/transcription?filename=${encodeURIComponent(f.name)}&dry_run=${dryRun}`, {
        method: "POST", headers: { "Content-Type": f.type || "application/octet-stream" }, body: await f.arrayBuffer(),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : `שגיאה ${r.status}`);
      setRep(data as ImportReport);
      if (!dryRun) router.refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function reset() { setFile(null); setRep(null); setError(null); }

  if (!open && startOpen) return null;
  if (!open) return <button className="btn" onClick={() => { reset(); setOpen(true); }}><FileUp size={18} strokeWidth={1.5} /> העלה תעתוק</button>;

  const t = rep?.totals;
  return (
    <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) setOpen(false); }}>
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="tr-title">
        <header className="flex items-center gap-3 border-b border-line px-7 pb-3 pt-5 phone:px-4">
          <h2 id="tr-title" className="title m-0 flex-1">העלאת תעתוק</h2>
          <button ref={closeRef} className="btn btn-icon" onClick={() => setOpen(false)} disabled={busy} aria-label="סגור"><X size={18} strokeWidth={1.5} /></button>
        </header>
        <div className="grid gap-5 px-7 pb-7 pt-5 phone:px-4">
          <p className="m-0">
            קובץ Word או טקסט עם התעתוק של כתב היד, בלי צורך בסימון עמודים או שורות. התעתוק מתחלק לשורות שזוהו בכל העמודים, לפי הסדר.
            שורה שהחלוקה בה ודאית מאושרת ונכנסת לאימון. שורה לא ודאית מקבלת את הטקסט כהצעה, ומחכה שתאשר אותה בעורך.
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <label className={`btn ${file ? "" : "btn-primary"} cursor-pointer focus-within:outline focus-within:outline-2 focus-within:outline-accent`}>
              <FileUp size={18} strokeWidth={1.5} /> {file ? "בחר קובץ אחר" : "בחר קובץ Word או טקסט"}
              <input type="file" className="sr-only" accept=".docx,.txt,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain"
                     disabled={busy} onChange={(e) => { const f = e.target.files?.[0] ?? null; setFile(f); setRep(null); setError(null); if (f) void send(f, true); e.target.value = ""; }} />
            </label>
            {file && <span className="font-medium [overflow-wrap:anywhere]" dir="auto">{file.name}</span>}
          </div>
          {busy && <p className="eyebrow m-0" role="status">{rep && !rep.dry_run ? "שומר…" : "משבץ את התעתוק בשורות…"}</p>}
          {error && <p className="m-0 border border-danger p-3 text-danger" role="alert">{error}</p>}

          {rep && t && (
            <>
              <section className="grid gap-2 border-y border-line py-4">
                <h3 className="subtitle m-0">{rep.dry_run ? "תצוגה מקדימה: עדיין לא נשמר דבר" : "נשמר"}</h3>
                <p className="num m-0">
                  {t.approved} שורות {rep.dry_run ? "יאושרו" : "אושרו"} · {t.suggested} עם הצעה לבדיקה · {t.unmatched} בלי טקסט מהתעתוק
                  {" "}· מתוך {t.lines} שורות ב-{rep.pages.length} עמודים
                </p>
                <p className="num eyebrow m-0">
                  סומנו לבד: {t.heading} כותרות, {t.folio} מספרי עמוד, {t.catchword} מילות קישור. הן לא נכנסות לתעתוק הרציף, ואפשר לשנות כל אחת בעורך.
                  {rep.transcription.notes_in_brackets > 0 && ` ${rep.transcription.notes_in_brackets} קטעים בסוגריים מרובעים נשארו מחוץ לשורות.`}
                </p>
                {rep.model_alone && (
                  <p className="num m-0">
                    <b>המודל לבד, לפני התעתוק:</b> {pct(rep.model_alone.cer)} שגיאות באותיות, {pct(rep.model_alone.wer)} במילים,
                    {" "}על {rep.model_alone.lines} השורות שאושרו ({rep.model_alone.models.join(", ")}).
                  </p>
                )}
                {rep.pages_protected.length > 0 && (
                  <p className="m-0">עמודים שכבר עבדת עליהם בעורך לא ישתנו: <span className="num">{rep.pages_protected.join(", ")}</span>.</p>
                )}
                {rep.transcription.unused_tail_chars > 200 && (
                  <p className="m-0 text-danger">
                    סוף התעתוק (<span className="num">{rep.transcription.unused_tail_chars.toLocaleString("he-IL")}</span> אותיות) לא שובץ באף שורה. אולי חסרים עמודים בסריקה.
                    {" "}מתחיל ב: <span className="font-text">{rep.transcription.unused_tail_start}…</span>
                  </p>
                )}
              </section>
              <div className="overflow-x-auto">
                <table className="num w-full min-w-[560px] border-collapse text-[16px]">
                  <thead><tr className="text-[15px] text-muted">
                    {["עמוד", "שורות", "אושרו", "הצעות", "בלי טקסט", "כותרת · מס׳ עמוד · קישור", "המודל לבד"].map((h) => <th key={h} className="border-b border-line p-2 text-start font-medium">{h}</th>)}
                  </tr></thead>
                  <tbody>{rep.pages.map((p) => (
                    <tr key={p.page} className={p.protected ? "text-muted" : ""}>
                      <td className="border-b border-line p-2">{p.page}</td>
                      {p.protected ? <td className="border-b border-line p-2" colSpan={6}>לא משתנה: יש בו עבודה שלך</td> : (
                        <>
                          <td className="border-b border-line p-2">{p.lines}</td>
                          <td className="border-b border-line p-2">{p.approved}</td>
                          <td className="border-b border-line p-2">{p.suggested}</td>
                          <td className="border-b border-line p-2">{p.unmatched}</td>
                          <td className="border-b border-line p-2">{p.heading} · {p.folio} · {p.catchword}</td>
                          <td className="border-b border-line p-2">{pct(p.model_alone?.cer)}</td>
                        </>
                      )}
                    </tr>
                  ))}</tbody>
                </table>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                {rep.dry_run ? (
                  <>
                    <button className="btn btn-primary" disabled={busy || !file || rep.pages_written === 0} onClick={() => file && void send(file, false)}>
                      שמור את השיבוץ ב-<span className="num">{rep.pages_written}</span> עמודים
                    </button>
                    <button className="btn btn-quiet" disabled={busy} onClick={() => setOpen(false)}>ביטול</button>
                  </>
                ) : (
                  <>
                    <span>עכשיו כדאי לעבור על השורות עם ההצעות בעורך, ואחר כך ללחוץ "שפר את המודל".</span>
                    <button className="btn" onClick={() => setOpen(false)}>סגור</button>
                  </>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
