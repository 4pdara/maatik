"use client";

import { useState } from "react";
import { addToDictionary, removeFromDictionary, type DictionaryWord } from "@/lib/api";

export interface DictionaryData {
  words: DictionaryWord[];
  sources: Record<string, { forms?: number; tokens?: number; licence?: string; built_at?: string } | null>;
}

const SOURCE: Record<string, { name: string; licence: string }> = {
  sefaria: { name: "ספריא, גרסה עברית אחת לכל ספר", licence: "" },
  "sefaria-more": { name: "ספריא, שאר הגרסאות העבריות", licence: "רק גרסאות ברישיון פתוח (נחלת הכלל, CC0, CC BY, CC BY-SA)" },
  benyehuda: { name: "פרויקט בן־יהודה", licence: "נחלת הכלל" },
  wikisource: { name: "ויקיטקסט העברי", licence: "CC BY-SA 4.0, נשמרות רק ספירות של מילים" },
};

const fmt = new Intl.NumberFormat("he-IL");
const day = (iso: string) => { try { return new Date(iso).toLocaleDateString("he-IL"); } catch { return ""; } };

/** The words someone added as correct, with a way to take each one out, and the sources of the lexicon. */
export function DictionaryList({ initial }: { initial: DictionaryData }) {
  const [words, setWords] = useState(initial.words);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function add(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const word = String(new FormData(form).get("word") ?? "").trim();
    if (!word) return;
    setBusy(true);
    try {
      const r = await addToDictionary(word);
      if (!words.some((w) => w.w === r.word)) setWords((ws) => [{ w: r.word, at: new Date().toISOString(), by: "" }, ...ws]);
      form.reset();
      setMsg({ ok: true, text: `"${r.word}" נוסף למילון ולא יסומן יותר.` });
    } catch (err) { setMsg({ ok: false, text: (err as Error).message }); }
    setBusy(false);
  }

  async function remove(w: DictionaryWord) {
    setWords((ws) => ws.filter((x) => x.w !== w.w));
    try {
      await removeFromDictionary(w.w);
      setMsg({ ok: true, text: `"${w.w}" הוצא מהמילון. אם המנוע מסופק בה, היא תסומן שוב.` });
    } catch (err) {
      setWords((ws) => [w, ...ws]);
      setMsg({ ok: false, text: (err as Error).message });
    }
  }

  const sources = Object.entries(initial.sources).filter(([, m]) => m);

  return (
    <div className="grid min-w-0 gap-8">
      <section className="grid gap-3">
        <p className="m-0 text-muted">מילה שנמצאת כאן לא מסומנת כמילה מסופקת באף כתב יד. מוסיפים מילה מתוך העורך בכפתור "הוסף למילון" שליד מילה מסומנת (Alt+4), או כאן.</p>
        <form onSubmit={add} className="flex flex-wrap items-end gap-2">
          <label className="grid flex-1 gap-1">
            <span className="text-[15px] text-muted">מילה להוספה</span>
            <input name="word" dir="rtl" autoComplete="off" required maxLength={40} className="field text-[20px]" />
          </label>
          <button type="submit" className="btn" disabled={busy}>הוסף למילון</button>
        </form>
        {msg && <p className={`m-0 border p-3 ${msg.ok ? "border-accent bg-accent-tint" : "border-danger text-danger"}`} role="status">{msg.text}</p>}
      </section>

      <section className="grid gap-2">
        <h2 className="m-0 text-[19px] font-medium">מילים שנוספו ({fmt.format(words.length)})</h2>
        {words.length === 0
          ? <p className="m-0 border border-line bg-surface p-4 text-muted">עוד לא נוספו מילים. כשמילה נכונה מסומנת כמסופקת, אפשר להוסיף אותה מהעורך.</p>
          : <ul className="m-0 grid list-none border border-line bg-surface p-0">
              {words.map((w) => (
                <li key={w.w} className="flex items-center gap-3 border-b border-line px-4 py-2.5 last:border-b-0">
                  <span className="min-w-0 flex-1"><b className="font-text text-[20px] font-medium">{w.w}</b>
                    <small className="ms-3 text-[13.5px] text-muted">{[w.by, day(w.at)].filter(Boolean).join(", ")}</small></span>
                  <button type="button" className="link text-[15px]" onClick={() => remove(w)} aria-label={`הוצא את ${w.w} מהמילון`}>הוצא</button>
                </li>
              ))}
            </ul>}
      </section>

      <section className="grid gap-2">
        <h2 className="m-0 text-[19px] font-medium">מקורות המילון</h2>
        <ul className="m-0 grid list-none border border-line bg-surface p-0">
          {sources.map(([k, m]) => (
            <li key={k} className="border-b border-line px-4 py-2.5 last:border-b-0">
              <b className="block font-medium">{SOURCE[k]?.name ?? k}</b>
              <small className="block text-[13.5px] text-muted">
                {[m?.forms ? `${fmt.format(m.forms)} צורות` : "", SOURCE[k]?.licence ?? ""].filter(Boolean).join(". ")}
              </small>
            </li>
          ))}
          <li className="px-4 py-2.5"><b className="block font-medium">השורות שאושרו בכתב היד עצמו</b>
            <small className="block text-[13.5px] text-muted">מילה שכבר אושרה בכתב היד נחשבת מוכרת בו</small></li>
        </ul>
      </section>
    </div>
  );
}
