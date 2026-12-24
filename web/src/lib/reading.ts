// Which model reads a manuscript, in words (engine/maatik_engine/reading.py).

export interface Reading {
  label: string;
  /** own: its calibrated model; writer: another manuscript's (the same writer's); general, script, base: shared. */
  kind: "own" | "writer" | "general" | "script" | "base";
  version: string | null;
  slug?: string; name?: string | null; writer?: string | null;
  /** What a person picked ("general", "ms:<slug>"), or null: automatic. */
  choice?: string | null;
  /** The picked model cannot be used any more, so another one reads. */
  lost?: boolean;
}

export interface ReadingOption {
  value: string; slug: string; name: string | null; writer: string | null; version: string;
  train_lines: number | null; cer: number | null; allowed: boolean;
}

export interface ReadingOffer {
  writer: string; by: "guess" | "writer"; /** Near enough to say "looks like", not only "similar". */ sure: boolean; votes: number | null; of: number | null;
  value: string; slug: string; name: string | null; version: string;
}

export interface ReadingState {
  reading: Reading;
  offer: ReadingOffer | null;
  /** What reading again now would take: pages nobody has worked on, and about how many dollars. */
  reread?: { pages: number; usd: number };
  options?: ReadingOption[];
  automatic?: Reading;
  general?: string | null;
}

/** "המודל של ר' רפאל אבן צור (v1)", "המודל הכללי (v6)"… */
export function readingName(r: Pick<Reading, "kind" | "version" | "writer" | "name">): string {
  const v = r.version ? ` (${r.version})` : "";
  if (r.kind === "own") return `המודל המכויל של כתב היד${v}`;
  if (r.kind === "writer") return `המודל של ${r.writer || r.name || "כתב יד אחר"}${v}`;
  if (r.kind === "general") return `המודל הכללי${v}`;
  if (r.kind === "script") return `מודל סוג הכתב${v}`;
  return "מודל הבסיס";
}

/** The cost of reading pages again, said before it runs. */
export const usdText = (usd: number) => (usd < 0.01 ? "פחות מסנט" : `בערך ${usd.toFixed(2)}$`);
export const pagesText = (n: number) => (n === 1 ? "עמוד אחד" : `${n} עמודים`);
