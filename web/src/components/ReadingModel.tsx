"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getReadingModel, getReadingModels, setReadingModel } from "@/lib/api";
import { pagesText, readingName, usdText, type ReadingOption, type ReadingState } from "@/lib/reading";
import { Modal } from "./Modal";

/** "This looks like the hand of X, read it with his model?": shown when the first pages of a new
 *  manuscript look like a writer who has a calibrated model. Nothing is read with it until the
 *  person says yes. `watch`: how many pages were read so far, while pages are still coming in. */
export function WriterModelOffer({ slug, watch }: { slug: string; watch?: number }) {
  const router = useRouter();
  const [state, setState] = useState<ReadingState | null>(null);
  const [busy, setBusy] = useState<null | "yes" | "no">(null);
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // The guess of a page comes a few seconds after the page was read, so while pages come in it is
  // asked for again a little after each. A site ahead of its engine gets an error: no offer then.
  useEffect(() => {
    if (watch === 0 || done) return;
    let live = true;
    const ask = () => getReadingModel(slug).then((s) => { if (live) setState(s); }).catch(() => { /* no offer */ });
    const waits = watch === undefined ? [800] : [3000, 12000, 30000];
    const timers = waits.map((ms) => setTimeout(ask, ms));
    return () => { live = false; timers.forEach(clearTimeout); };
  }, [slug, watch, done]);

  if (done) return <p className="alert alert-ok" role="status">{done}</p>;
  const offer = state?.offer;
  if (!offer) return null;
  const again = state.reread;

  async function answer(yes: boolean) {
    setBusy(yes ? "yes" : "no");
    setError(null);
    try {
      if (yes) {
        const r = await setReadingModel(slug, { choice: offer!.value, reread: true, offered: true });
        setDone(r.pages.length
          ? `${pagesText(r.pages.length)} נקראים עכשיו מחדש עם המודל של ${offer!.writer}. עמודים נוספים שיעלו ייקראו איתו מיד.`
          : `מעכשיו כתב היד נקרא עם המודל של ${offer!.writer}.`);
        router.refresh();
      } else {
        await setReadingModel(slug, { decline: offer!.writer });
        setState((s) => (s ? { ...s, offer: null } : s));
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="alert alert-info grid gap-3" aria-labelledby="writer-offer" data-testid="writer-offer">
      <div className="grid gap-1">
        <h2 id="writer-offer" className="subtitle m-0">
          {offer.by === "guess" ? <>{offer.sure ? "נראה כמו הכתב של" : "הכתב דומה לזה של"} <bdi>{offer.writer}</bdi>. לקרוא עם המודל שלו?</> : <>יש מודל מכויל לכתב של <bdi>{offer.writer}</bdi>. לקרוא איתו?</>}
        </h2>
        <p className="m-0">
          {offer.by === "guess" && !offer.sure && <>זה דמיון ולא זיהוי ודאי, ולפעמים הוא בין קרובי משפחה. אשר רק אם אתה יודע שזה הוא. </>}
          המודל ({offer.version}) אומן על <bdi>{offer.name ?? offer.slug}</bdi>.
          {again && again.pages > 0 && <> אם תאשר, <span className="num">{pagesText(again.pages)}</span> שעוד לא עבדת עליהם ייקראו מחדש ({usdText(again.usd)}).</>}
          {" "}עמודים שכבר הגהת לא ישתנו.
        </p>
      </div>
      {error && <p className="m-0 text-danger" role="alert">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <button className="btn btn-primary phone:basis-full" disabled={!!busy} onClick={() => void answer(true)}>
          {busy === "yes" ? "מפעיל…" : "כן, קרא עם המודל שלו"}
        </button>
        <button className="btn bg-paper phone:basis-full" disabled={!!busy} onClick={() => void answer(false)}>
          {busy === "no" ? "שומר…" : "לא, השאר כמו שהוא"}
        </button>
      </div>
    </section>
  );
}

function optionNote(o: ReadingOption): string {
  if (!o.allowed) return "אין לו הרשאת אימון, ולכן המודל שלו לא קורא כתבי יד אחרים. קובעים את ההרשאה ב-⋮ שלו.";
  return `${o.version}${o.writer && o.name ? ` · ${o.name}` : ""}${o.train_lines ? ` · למד מ-${o.train_lines.toLocaleString("he-IL")} שורות` : ""}`;
}

/** The button and window where a person picks the model that reads a manuscript. */
export function ReadingModelButton({ slug, onDone }: { slug: string; onDone?: (text: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="btn" onClick={() => setOpen(true)} title="לבחור איזה מודל קורא את כתב היד: אוטומטי, הכללי, או מודל מכויל של כתב יד אחר">
        מודל הקריאה
      </button>
      {open && <Modal title="המודל שקורא את כתב היד" wide onClose={() => setOpen(false)}>
        <ReadingModelForm slug={slug} onClose={() => setOpen(false)} onDone={onDone} />
      </Modal>}
    </>
  );
}

function ReadingModelForm({ slug, onClose, onDone }: { slug: string; onClose: () => void; onDone?: (text: string) => void }) {
  const router = useRouter();
  const [state, setState] = useState<ReadingState | null>(null);
  const [pick, setPick] = useState("");
  const [again, setAgain] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    getReadingModel(slug, true).then((s) => { setState(s); setPick(s.reading.choice ?? ""); }).catch((e) => setError((e as Error).message));
  }, [slug]);
  useEffect(load, [load]);

  if (!state) return error ? <p className="alert alert-danger">{error}</p> : <p className="m-0 text-muted">טוען…</p>;
  const now = state.reading.choice ?? "";
  const todo = state.reread?.pages ?? 0;
  const general = state.general ? `המודל הכללי (${state.general.split(":")[1]})` : "המודל הכללי";

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const r = await setReadingModel(slug, { choice: pick || null, reread: again && todo > 0 });
      router.refresh();
      onDone?.(r.pages.length ? `${pagesText(r.pages.length)} נקראים עכשיו עם ${readingName(r.reading)}.` : `מעכשיו קורא: ${readingName(r.reading)}.`);
      onClose();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  const row = (value: string, title: React.ReactNode, note: string, off = false) => (
    <label key={value} className={`flex items-start gap-3 border-b border-line px-3 py-2.5 last:border-b-0 ${pick === value ? "bg-accent-tint" : ""} ${off ? "text-muted" : "cursor-pointer"}`}>
      <input type="radio" name="reading-model" value={value} checked={pick === value} disabled={off} onChange={() => setPick(value)}
             className="mt-1.5 h-4 w-4 flex-none accent-[var(--accent)]" />
      <span className="grid gap-0.5"><span className="font-medium">{title}</span><span className="eyebrow">{note}</span></span>
    </label>
  );

  return (
    <div className="grid gap-4" data-testid="reading-model">
      <p className="m-0">עכשיו קורא: <b className="font-semibold">{readingName(state.reading)}</b>.</p>
      {state.reading.lost && <p className="alert alert-danger">המודל שנבחר לכתב היד הזה כבר לא זמין, ולכן קורא מודל אחר. אפשר לבחור שוב.</p>}
      <div className="border border-line bg-surface" role="radiogroup" aria-label="המודל שקורא את כתב היד">
        {row("", "אוטומטי", state.automatic ? readingName(state.automatic) : "המודל המכויל של כתב היד, ואם אין, המשותף")}
        {row("general", general, "לומד מכל כתבי היד שיש להם הרשאה")}
        {(state.options ?? []).map((o) => row(o.value, <bdi>{o.writer || o.name || o.slug}</bdi>, optionNote(o), !o.allowed))}
      </div>
      {todo > 0 && pick !== now && (
        <label className="flex cursor-pointer items-start gap-3">
          <input type="checkbox" checked={again} onChange={(e) => setAgain(e.target.checked)} className="mt-1.5 h-4 w-4 flex-none accent-[var(--accent)]" />
          <span>לקרוא מחדש עכשיו <span className="num">{pagesText(todo)}</span> שעוד לא עבדת עליהם ({usdText(state.reread!.usd)}). עמודים שכבר הגהת לא ישתנו.</span>
        </label>
      )}
      {error && <p className="m-0 text-danger" role="alert">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <button className="btn btn-primary phone:flex-1" disabled={busy || pick === now} onClick={() => void save()}>
          {busy ? "שומר…" : again && todo > 0 && pick !== now ? `שמור וקרא מחדש ${pagesText(todo)}` : "שמור"}
        </button>
        <button className="btn phone:flex-1" onClick={onClose} disabled={busy}>ביטול</button>
      </div>
    </div>
  );
}

/** In the forms of a new manuscript: the same writer's model from the first page. The field's name
 *  is reading_model; empty: automatic. */
export function ReadingModelField() {
  const [options, setOptions] = useState<ReadingOption[]>([]);
  useEffect(() => {
    let live = true;
    getReadingModels().then((r) => { if (live) setOptions(r.options.filter((o) => o.allowed)); }).catch(() => { /* automatic only */ });
    return () => { live = false; };
  }, []);
  return (
    <label className="grid gap-1">
      <span>איזה מודל יקרא</span>
      <select name="reading_model" defaultValue="" className="select w-full">
        <option value="">אוטומטי</option>
        {options.length > 0 && (
          <optgroup label="מודל מכויל של כותב">
            {options.map((o) => <option key={o.value} value={o.value}>{o.writer ? `${o.writer} · ${o.name}` : o.name ?? o.slug}</option>)}
          </optgroup>
        )}
      </select>
      <span className="eyebrow">יודע מי הכותב ויש לו מודל? בחר אותו. באוטומטי קורא המודל המשותף, ואם הכתב ייראה מוכר תופיע הצעה.</span>
    </label>
  );
}
