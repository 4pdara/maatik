// What is typed on a page and not yet known to be saved, kept in the browser. Written before a save
// is sent and removed when the engine answers it, so a tab closed in between loses nothing.
//
// A save can also arrive while its answer is lost on the way back. The page is then one revision
// ahead of the editor, and the next save is refused as if somebody else had changed the page. So
// what was sent without an answer is remembered (`sent`), and a page that holds just that is ours.
import type { Line, Page } from "./types";

export interface Draft { revision: number; lines: Line[]; sent?: string[] }

/** What a person sets on the lines, in their order, in short: the same for the lines sent and for the page as stored. */
export function linesMark(lines: Line[]): string {
  let h = 5381;
  const rows = [...lines].sort((a, b) => a.order - b.order)
    .map((l) => JSON.stringify([l.id, l.text.normalize("NFC"), l.status, l.region, l.column ?? null]));
  for (const c of rows.join("\n")) h = (Math.imul(h, 33) ^ c.codePointAt(0)!) >>> 0;
  return `${rows.length}:${h.toString(36)}`;
}

/** Nothing is missing from the stored lines (also what the engine may write a little differently). */
export function sameWork(a: Line[], b: Line[]): boolean {
  const all = (lines: Line[]) => JSON.stringify(lines.map((l) => [l.id, l.text, l.status, l.region, l.column ?? null, l.of ?? null, l.marks ?? null]));
  return all(a) === all(b);
}

/** The stored page is one of our own saves that had no answer: one revision on, with just those lines. */
export const isOurs = (stored: Page, revision: number, sent: string[] = []) =>
  stored.revision === revision + 1 && sent.includes(linesMark(stored.lines));

export function readDraft(key: string): Draft | null {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as Draft) : null;
  } catch { return null; }
}
export function writeDraft(key: string, p: Page, sent: string[]): void {
  try { localStorage.setItem(key, JSON.stringify({ revision: p.revision, lines: p.lines, sent })); } catch { /* no storage */ }
}
export function dropDraft(key: string): void {
  try { localStorage.removeItem(key); } catch { /* no storage */ }
}
