"use client";

import { useEffect, useRef, useState } from "react";
import { Sparkles } from "lucide-react";
import { askAssistant, assistantUsage, waitForJob, type AssistantReply } from "@/lib/api";
import { Modal } from "./Modal";

const QUICK = [
  "מה הבעיה בעמוד הזה?",
  "למה השיבוץ של התעתוק לא נכון כאן?",
  "האם השורות בעמוד מזוהות ומסודרות נכון?",
];

type Turn = { q: string; reply: AssistantReply };

/** The owner's assistant for one page, step 1: it looks at the page and explains; it changes
 *  nothing. Suggested actions name the editor's own menu items, with links to the lines. */
export function AssistantDialog({ slug, pageNo, onClose, onPickLine }: {
  slug: string; pageNo: number; onClose: () => void; onPickLine: (n: number) => void;
}) {
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [usage, setUsage] = useState<{ month_usd: number; cap_usd: number } | null>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    assistantUsage().then(setUsage).catch(() => {});
    field.current?.focus();
  }, []);

  async function send(text: string) {
    const question = text.trim();
    if (!question || busy) return;
    setBusy(true);
    try {
      const { job_id } = await askAssistant(slug, pageNo, question);
      const reply = await waitForJob<AssistantReply>(job_id, 3 * 60_000);
      setTurns((t) => [...t, { q: question, reply }]);
      if (reply.month_usd !== undefined && reply.cap_usd !== undefined) setUsage({ month_usd: reply.month_usd, cap_usd: reply.cap_usd });
      if (!reply.error) setQ("");
    } catch (e) {
      setTurns((t) => [...t, { q: question, reply: { error: (e as Error).message } }]);
    } finally {
      setBusy(false);
    }
  }

  const capped = usage !== null && usage.month_usd >= usage.cap_usd;
  return (
    <Modal title={`עוזר לעמוד ${pageNo}`} wide onClose={() => { if (!busy) onClose(); }}>
      <p className="m-0 text-[15px] text-muted">
        העוזר מסתכל על הסריקה ועל השורות של העמוד ומסביר מה הבעיה. הוא לא משנה כלום: הפעולות שהוא מציע נמצאות בתפריט "עוד".
      </p>
      {turns.map((t, i) => (
        <section key={i} className="grid gap-2 border-t border-line pt-3">
          <p className="m-0 font-medium">{t.q}</p>
          {t.reply.error ? (
            <p className="m-0 border border-danger bg-paper px-3 py-2 text-danger" role="alert">{t.reply.error}</p>
          ) : (
            <>
              <p className="m-0 whitespace-pre-line leading-7">{t.reply.answer}</p>
              {(t.reply.actions ?? []).length > 0 && (
                <ul className="m-0 grid list-none gap-2 p-0">
                  {t.reply.actions!.map((a, k) => (
                    <li key={k} className="border border-line bg-surface px-3 py-2 text-[15px]">
                      <b>{a.label}</b>
                      {a.lines.length > 0 && <>
                        {" · "}{a.lines.length === 1 ? "שורה" : "שורות"}{" "}
                        {a.lines.map((n, j) => (
                          <span key={n}>{j > 0 && ", "}<button className="link link-inline num" onClick={() => { onPickLine(n); onClose(); }}>{n}</button></span>
                        ))}
                      </>}
                      {a.why && <span className="block text-muted">{a.why}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
          {t.reply.usd !== undefined && <span className="eyebrow num text-[13px]">עלה {(t.reply.usd * 100).toFixed(1)} סנט</span>}
        </section>
      ))}
      <div className="grid gap-2 border-t border-line pt-3">
        <div className="flex flex-wrap gap-2">
          {QUICK.map((x) => (
            <button key={x} type="button" className="pillchip" disabled={busy || capped} onClick={() => send(x)}>{x}</button>
          ))}
        </div>
        <label className="grid gap-1">
          <span className="text-[15px]">שאלה משלך</span>
          <textarea ref={field} className="field min-h-[84px] resize-y" maxLength={1000} value={q} disabled={busy || capped}
                    onChange={(e) => setQ(e.target.value)}
                    onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(q); }}
                    placeholder="למשל: למה שורה 12 קיבלה טקסט של שורה אחרת?" />
        </label>
        <div className="flex flex-wrap items-center gap-3">
          <button className="btn btn-primary" onClick={() => send(q)} disabled={busy || capped || !q.trim()}>
            <Sparkles size={18} strokeWidth={1.6} /> {busy ? "העוזר מסתכל על העמוד… (עד דקה)" : "שאל"}
          </button>
          {usage && (
            <span className={`num text-[14px] ${capped ? "text-danger" : "text-muted"}`}>
              {capped ? "הגיע לתקרה החודשית. " : ""}החודש: {usage.month_usd.toFixed(2)}$ מתוך {usage.cap_usd.toFixed(0)}$
            </span>
          )}
        </div>
      </div>
    </Modal>
  );
}
