"use client";

import { DECODE_NOTE, decode } from "@/lib/decode";
import { useCallback, useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { getModels, getTraining, startTraining, EngineError } from "@/lib/api";
import type { Models, Training, Version } from "@/lib/types";
import { readingName } from "@/lib/reading";

const pct = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(2)}%`);
const dateHe = (iso: string) => new Date(iso).toLocaleDateString("he-IL", { day: "numeric", month: "numeric" });

/** "general:v3" → "המודל הכללי (v3)"; "script-moroccan:v1" → "מודל סוג הכתב (v1)". */
export function sharedName(label: string | undefined): string | null {
  const m = /^(general|script-[a-z-]+):(v\d+)$/.exec(label ?? "");
  if (!m) return null;
  return `${m[1] === "general" ? "המודל הכללי" : "מודל סוג הכתב"} (${m[2]})`;
}

function elapsed(iso: string): string {
  const min = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  return min < 60 ? `${min} דקות` : `${Math.floor(min / 60)}:${String(min % 60).padStart(2, "0")} שעות`;
}

/** The "improve the model" dialog: what the active model scores, what is new, and the run itself. */
export function TrainingDialog({ slug, onClose, onTrainingChange }: {
  slug: string; onClose: () => void; onTrainingChange?: (running: boolean) => void;
}) {
  const [training, setTraining] = useState<Training | null>(null);
  const [models, setModels] = useState<Models | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState<null | "own" | "shared">(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  const load = useCallback(async () => {
    try {
      const [t, m] = await Promise.all([getTraining(slug), getModels(slug)]);
      setTraining(t); setModels(m); setError(null);
      onTrainingChange?.(t.job?.status === "running");
    } catch (e) {
      setError((e as Error).message);
    }
  }, [slug, onTrainingChange]);

  useEffect(() => { void load(); closeRef.current?.focus(); }, [load]);
  const running = training?.job?.status === "running";
  useEffect(() => {
    if (!running) return;
    const t = setInterval(load, 20000);
    return () => clearInterval(t);
  }, [running, load]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [onClose]);

  async function start(fromShared = false) {
    setStarting(fromShared ? "shared" : "own");
    try {
      await startTraining(slug, fromShared);
      await load();
    } catch (e) {
      setError(e instanceof EngineError && e.status === 409 ? "כבר רץ אימון לכתב היד הזה." : (e as Error).message);
    } finally {
      setStarting(null);
    }
  }

  const versions = [...(models?.versions ?? [])].sort((a, b) => +a.version.slice(1) - +b.version.slice(1));
  const active = versions.find((v) => v.version === models?.active_model);
  const base = versions[0]?.before;
  const fresh = training ? Math.max(0, training.approved_train_lines - training.last_trained_lines) : 0;
  const lastRun = versions.at(-1);
  const nextVersion = `v${versions.length + 1}`;
  const job = training?.job;
  const finished = job?.status === "done" ? job.result?.metrics : undefined;
  // Recalibrating from the shared model makes sense only once the manuscript has a model of its own.
  const sharedStart = sharedName(training?.shared_start);
  const canRestart = !!models?.active_model && !!sharedStart && (training?.approved_train_lines ?? 0) > 0;

  return (
    <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="train-title">
        <header className="flex items-center gap-3 border-b border-line px-7 pb-3 pt-5 phone:px-4">
          <h2 id="train-title" className="title m-0 flex-1">שפר את המודל</h2>
          <button ref={closeRef} className="btn btn-icon" onClick={onClose} aria-label="סגור"><X size={18} strokeWidth={1.5} /></button>
        </header>
        <div className="grid gap-5 px-7 pb-7 pt-5 phone:px-4">
          <p className="m-0">
            המודל של כתב היד הזה לומד מכל שורה שאישרת בעמודי האימון. אחרי האימון הוא נבדק על עמודי הבדיקה,
            ומחליף את הקודם רק אם הוא טועה פחות.
          </p>
          {error && <p className="alert alert-danger">{error}</p>}
          {!training && !error && <p className="eyebrow m-0">טוען…</p>}

          {training && (
            <div className="grid grid-cols-3 border border-line bg-surface phone:grid-cols-1">
              <Fact value={active ? decode(active.after?.cer) : decode(base?.cer)}
                    label={`פענוח אותיות ${active ? `בגרסה הפעילה (${active.version})` : "לפני האימון"} · מילים ${active ? decode(active.after?.wer) : decode(base?.wer)}`} />
              <Fact value={String(training.last_trained_lines)} label="שורות מאושרות שהמודל למד מהן" />
              <Fact value={String(fresh)} label="שורות חדשות מאז האימון האחרון" />
            </div>
          )}

          {training?.reading?.kind === "writer" && !running && (
            <p className="alert alert-info" data-testid="starts-from-writer">
              האימון יתחיל מ<bdi>{readingName(training.reading)}</bdi>, שקורא עכשיו את כתב היד, ולא מהמודל הכללי.
              הגרסה החדשה ({nextVersion}) תחליף אותו רק אם היא טועה פחות ממנו בעמודי הבדיקה.
            </p>
          )}

          {training && !running && (
            <div className="flex flex-wrap items-center gap-3">
              <button className="btn btn-primary btn-big" disabled={fresh === 0 || !!starting} onClick={() => start()}>
                {starting === "own" ? "מתחיל…" : `התחל אימון (${nextVersion})`}
              </button>
              <span className="eyebrow">
                {fresh === 0
                  ? "אין שורות חדשות. אשר שורות בעמודי האימון כדי שיהיה ממה ללמוד."
                  : lastRun
                    ? `האימון הקודם לקח ${Math.round(lastRun.seconds / 60)} דקות. אפשר להמשיך להגיה בזמן האימון.`
                    : "אפשר להמשיך להגיה בזמן האימון."}
              </span>
            </div>
          )}

          {training && !running && canRestart && (
            <div className="grid gap-2 border-t border-line pt-4" data-testid="restart-from-shared">
              <div className="flex flex-wrap items-center gap-3">
                <button className="btn" disabled={!!starting} onClick={() => start(true)}>
                  {starting === "shared" ? "מתחיל…" : "כייל מחדש מהמודל הכללי"}
                </button>
                <span className="eyebrow">מתחיל מ{sharedStart} ולא מ-{models!.active_model}.</span>
              </div>
              <span className="text-[15px] leading-[22px] text-muted">
                אימון רגיל ממשיך מהגרסה הפעילה של כתב היד. כאן הגרסה החדשה ({nextVersion}) מתחילה מהמודל המשותף,
                אחרי שהוא השתפר, ולומדת מכל {training.approved_train_lines.toLocaleString("he-IL")} השורות המאושרות בעמודי האימון.
                היא נכנסת לשימוש רק אם היא טועה פחות מ-{models!.active_model} בעמודי הבדיקה. אחרת {models!.active_model} נשארת.
                שווה בעיקר כשלכתב היד יש מעט עמודים מאושרים.
              </span>
            </div>
          )}

          {job && running && (
            <div className="grid gap-2 border border-line bg-surface p-4" aria-live="polite">
              <span className="subtitle">{job.from_shared ? "כיול מחדש מהמודל הכללי רץ" : "אימון רץ"} · {elapsed(job.started_at)}</span>
              <span className="eyebrow">
                הדיוק בעמוד האימות אחרי כל סבב (מתוך {job.epochs}). מתעדכן כל 20 שניות.
              </span>
              <span>אפשר לסגור את החלון ולהמשיך לעבוד: האימון ממשיך ברקע. נקודה צהובה על "שפר את המודל" אומרת שהוא רץ, וירוקה שהסתיים.</span>
              <div className="num flex flex-wrap gap-2 text-[15px]">
                {(job.epochs_done ?? []).length === 0 && <span className="eyebrow">הסבב הראשון עוד לא הסתיים.</span>}
                {(job.epochs_done ?? []).map((e) => (
                  <span key={e.epoch} className="border border-line bg-paper px-2">סבב {e.epoch} · {pct(e.val_accuracy)}</span>
                ))}
              </div>
            </div>
          )}

          {job && job.status === "failed" && (
            <p className="alert alert-danger">האימון האחרון נכשל: {job.error}</p>
          )}
          {finished && <Outcome v={finished} usd={job?.result?.estimated_usd} again={job?.result?.rerecognize_pages} />}

          {versions.length > 0 && (
            <div className="grid gap-2">
              <span className="subtitle">גרסאות</span>
              <div className="overflow-x-auto">
                <table className="num w-full border-collapse text-[17px]">
                  <thead>
                    <tr className="text-[15px] text-muted">
                      <th className="border-b border-line p-2 text-start font-medium">גרסה</th>
                      <th className="border-b border-line p-2 text-start font-medium">פענוח אותיות</th>
                      <th className="border-b border-line p-2 text-start font-medium">פענוח מילים</th>
                      <th className="border-b border-line p-2 text-start font-medium">מצב</th>
                    </tr>
                  </thead>
                  <tbody>
                    {base && (
                      <tr>
                        <td className="border-b border-line p-2">{versions[0].started_from ? readingName(versions[0].started_from) : "מודל הבסיס"}</td>
                        <td className="border-b border-line p-2">{decode(base.cer)}</td>
                        <td className="border-b border-line p-2">{decode(base.wer)}</td>
                        <td className="border-b border-line p-2">{models?.active_model ? "נקודת המוצא" : <b>פעיל</b>}</td>
                      </tr>
                    )}
                    {versions.map((v) => (
                      <tr key={v.version} className={v.version === models?.active_model ? "bg-accent-tint" : ""}>
                        <td className="border-b border-line p-2">{v.version} · {dateHe(v.created_at)}
                          {v.started_from?.kind === "writer" && <span className="block text-[14px] text-muted">מ<bdi>{readingName(v.started_from)}</bdi></span>}
                          {v.restarted && <span className="block text-[14px] text-muted">מ{sharedName(v.trained_from) ?? "המודל המשותף"}</span>}</td>
                        <td className={`border-b border-line p-2 ${v.promoted ? "" : "text-danger"}`}>
                          <b className="font-semibold">{decode(v.after?.cer)}</b> <span className="text-[14px] text-muted">לפני {decode(v.before.cer)}</span></td>
                        <td className="border-b border-line p-2">{decode(v.after?.wer)} <span className="text-[14px] text-muted">לפני {decode(v.before.wer)}</span></td>
                        <td className="border-b border-line p-2">
                          {v.version === models?.active_model ? (training?.reading && training.reading.kind !== "own" ? "לא בשימוש: נבחר מודל אחר" : <b>פעילה</b>) : v.promoted ? "הוחלפה בגרסה חדשה יותר" : "לא שיפרה, לא הוחלפה"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
          {lastRun && (
            <p className="m-0 border-s-2 border-line-strong ps-3 text-[15px] leading-[22px] text-muted">
              {DECODE_NOTE} נמדד על עמודי הבדיקה {lastRun.test_pages.join(", ")} ({lastRun.test_lines} שורות, {lastRun.before.chars.toLocaleString("he-IL")} אותיות),
              שלא נכנסים לאימון אף פעם. תיקונים בעמודים האלה משפרים את המדידה, לא את המודל.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

function Fact({ value, label }: { value: string; label: string }) {
  return (
    <div className="grid gap-0.5 px-4 py-3 [&+&]:border-s [&+&]:border-line phone:[&+&]:border-s-0 phone:[&+&]:border-t">
      <span className="num font-text text-[30px] font-medium leading-[38px]">{value}</span>
      <span className="eyebrow">{label}</span>
    </div>
  );
}

function Outcome({ v, usd, again }: { v: Version; usd?: number; again?: number[] }) {
  return (
    <div className={`grid gap-1 border p-4 ${v.promoted ? "border-accent bg-accent-tint" : "border-line bg-surface"}`}>
      <span className="subtitle">
        {v.promoted ? `${v.version} שיפרה ועכשיו היא הפעילה` : `${v.version} לא שיפרה, והגרסה הקודמת נשארה`}
      </span>
      {v.restarted && <span className="eyebrow">{v.version} התחילה מ{sharedName(v.trained_from) ?? "המודל המשותף"}.</span>}
      <span className="num">
        פענוח אותיות: {decode(v.before.cer)} לפני, {decode(v.after?.cer)} אחרי. פענוח מילים: {decode(v.before.wer)} לפני, {decode(v.after?.wer)} אחרי.
      </span>
      <span className="eyebrow num">
        {Math.round(v.seconds / 60)} דקות{usd != null ? `, בערך ${usd.toFixed(2)}$` : ""}.
        {again && again.length > 0 ? ` עמודים ${again.join(", ")} מזוהים מחדש עם הגרסה החדשה.` : ""}
      </span>
    </div>
  );
}
