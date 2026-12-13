"use client";

import { createContext, useContext } from "react";
import type { Line, Page, Word } from "@/lib/types";
import { UNSURE_BELOW } from "@/lib/types";

export type Level = "high" | "check";
/** The engine's doubt marks for a page (per line, one entry per word the engine read), and the
 *  words in the dictionary, which are never marked (as their dictionary form, see formOf). */
export type DoubtMap = { marks: Page["doubt"]; known: Set<string> } | undefined;

/** A word as the dictionary keeps it (maatik_engine/doubt.py form): no niqqud, no punctuation
 *  at its ends, plain quote signs. */
export function formOf(word: string): string {
  return word.normalize("NFC").replace(/[\u0591-\u05C7]/g, "").trim()
    .replace(/^[.,:;!?()[\]]+|[.,:;!?()[\]]+$/g, "").replace(/\u05F4/g, '"').replace(/\u05F3/g, "'");
}
export const DoubtContext = createContext<DoubtMap>(undefined);

export interface Mark { text: string; level: Level; start: number; end: number; box: Word["box"]; alt: string[]; joined: boolean }

/** The words of a line that the engine probably read wrong ("high") or that are worth a look
 *  ("check"), with where they sit in the line's text and the readings to offer for them (two
 *  words for one the engine read without the space between them). Only while the line is not
 *  approved, and only the words still as the engine read them: after one word is corrected (a
 *  suggestion taken, say, even one that cut a word in two), the others keep their marks. Without marks from
 *  the engine (pages recognised before doubt marks existed), the engine's low confidence is
 *  used, as before. */
export function wordMarks(l: Line, doubt: DoubtMap): Mark[] {
  if (l.status === "approved" || l.source !== "engine" || l.region === "decoration") return [];
  const words = l.words.filter((w) => w.text.trim());
  const marks = doubt?.marks?.[l.id];
  const toks = [...l.text.matchAll(/\S+/g)];
  const same = l.text === l.engine_text;
  // Once the text was changed, word by word: each word the engine read keeps its mark while it
  // is still in the text as the engine read it, in order (a suggestion that cut a joined word
  // in two, say, leaves the other words of the line marked).
  const at = same && toks.length === words.length ? words.map((_, i) => i) : matchWords(words.map((w) => w.text.trim()), toks.map((t) => t[0]));
  const out: Mark[] = [];
  words.forEach((w, i) => {
    const level: Level | null = marks
      ? (marks[i]?.level ?? null)
      : (w.doubtful || (w.confidence ?? 1) < UNSURE_BELOW ? "check" : null);
    if (!level || !/[א-ת]/.test(w.text) || doubt?.known.has(formOf(w.text))) return;
    const j = at[i];
    const t = j === null || j === undefined ? undefined : toks[j];
    if (!t || t.index === undefined) return;
    if (!same && t[0] !== w.text.trim()) return;
    out.push({ text: t[0], level, start: t.index, end: t.index + t[0].length, box: w.box, alt: marks?.[i]?.alt ?? [], joined: !!marks?.[i]?.joined });
  });
  return out;
}

/** For each word the engine read, the index of the same word in the line's text as it is now
 *  (the longest common run of words, in order), or null when it was changed or taken out. */
export function matchWords(engine: string[], now: string[]): (number | null)[] {
  const n = engine.length, m = now.length;
  const d = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--)
      d[i][j] = engine[i] === now[j] ? d[i + 1][j + 1] + 1 : Math.max(d[i + 1][j], d[i][j + 1]);
  const out: (number | null)[] = new Array(n).fill(null);
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (engine[i] === now[j]) { out[i] = j; i++; j++; }
    else if (d[i + 1][j] >= d[i][j + 1]) i++;
    else j++;
  }
  return out;
}

/** What a mark says: probably wrong, worth a look, or two words read as one. */
export const markLabel = (m: Pick<Mark, "level" | "joined">) =>
  m.joined ? "אולי חסר רווח" : m.level === "high" ? "כנראה שגוי" : "כדאי לבדוק";

export const doubtfulWords = (l: Line, doubt: DoubtMap) => wordMarks(l, doubt).map((m) => m.text);
export const isDoubtful = (l: Line, doubt: DoubtMap) => wordMarks(l, doubt).length > 0;

/** Where the first marked word sits in the line's text, as [start, end), or null. */
export function firstDoubtSpan(l: Line, doubt: DoubtMap): [number, number] | null {
  const m = wordMarks(l, doubt)[0];
  return m ? [m.start, m.end] : null;
}

/** The line text with the marked words: red for "probably wrong", amber for "worth a look". */
export function MarkedText({ line }: { line: Line }) {
  const doubt = useContext(DoubtContext);
  const marks = wordMarks(line, doubt);
  if (!line.text) return <span className="text-muted">(שורה ריקה)</span>;
  if (!marks.length) return <>{line.text}</>;
  const out: React.ReactNode[] = [];
  let at = 0;
  marks.forEach((m, i) => {
    if (m.start > at) out.push(<span key={`t${i}`}>{line.text.slice(at, m.start)}</span>);
    out.push(<span key={`m${i}`} className={m.level === "high" ? "doubt-high" : "doubt-word"}
                   title={markLabel(m)}>{m.text}</span>);
    at = m.end;
  });
  if (at < line.text.length) out.push(<span key="end">{line.text.slice(at)}</span>);
  return <>{out}</>;
}
