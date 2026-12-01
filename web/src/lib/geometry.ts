import type { Line, Point } from "./types";

export type Box = { x: number; y: number; w: number; h: number };

export function bbox(points: Point[]): Box {
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  const x = Math.min(...xs), y = Math.min(...ys);
  return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
}

export const lineBox = (l: Line) => bbox(l.boundary.length ? l.boundary : l.baseline);

/** Side of a line on a page with two columns: full width, right column or left column.
 *  Same rule as engine/maatik_engine/layout.py (column_order). */
export function columnKinds(lines: Line[]): Map<string, "full" | "R" | "L"> {
  const out = new Map<string, "full" | "R" | "L">();
  if (!lines.length) return out;
  const boxes = lines.map(lineBox);
  const lefts = boxes.map((b) => b.x).sort((a, b) => a - b);
  const rights = boxes.map((b) => b.x + b.w).sort((a, b) => a - b);
  const tl = lefts[Math.floor(lefts.length / 10)];
  const tr = rights[Math.floor((rights.length * 9) / 10)];
  const width = Math.max(tr - tl, 1), mid = (tl + tr) / 2;
  lines.forEach((l, i) => {
    const b = boxes[i];
    out.set(l.id, b.w >= 0.75 * width ? "full" : b.x + b.w / 2 >= mid ? "R" : "L");
  });
  return out;
}

/** A line drawn in the editor: a baseline between two clicks, and a box above it as tall as a typical line. */
export function drawnLine(a: Point, b: Point, lines: Line[]): { baseline: Point[]; boundary: Point[] } {
  const heights = lines.map((l) => lineBox(l).h).filter((h) => h > 0).sort((x, y) => x - y);
  const h = heights.length ? heights[Math.floor(heights.length / 2)] : 50;
  const [p, q] = a[0] <= b[0] ? [a, b] : [b, a];
  const r = (v: number) => Math.round(v);
  const baseline: Point[] = [[r(p[0]), r(p[1])], [r(q[0]), r(q[1])]];
  const up = r(h * 0.8), down = r(h * 0.2);
  const boundary: Point[] = [
    [r(p[0]), r(p[1] - up)], [r(q[0]), r(q[1] - up)], [r(q[0]), r(q[1] + down)], [r(p[0]), r(p[1] + down)],
  ];
  return { baseline, boundary };
}

export function clampPoint(p: Point, w: number, h: number): Point {
  return [Math.max(0, Math.min(w, Math.round(p[0]))), Math.max(0, Math.min(h, Math.round(p[1])))];
}

const ri = (v: number) => Math.round(v);

/** Convex hull of points (monotone chain), counter-clockwise. */
function hull(points: Point[]): Point[] {
  const pts = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (pts.length < 3) return pts;
  const cross = (o: Point, a: Point, b: Point) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower: Point[] = [], upper: Point[] = [];
  for (const p of pts) { while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop(); lower.push(p); }
  for (const p of [...pts].reverse()) { while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop(); upper.push(p); }
  return lower.slice(0, -1).concat(upper.slice(0, -1));
}

/** Two pieces of one line in reading order: side by side, the right one first; otherwise by order. */
export function readingPair(a: Line, b: Line): [Line, Line] {
  // Same row when the baselines are at about the same height (outlines of neighbouring rows
  // overlap, so they cannot tell).
  const A = lineBox(a), B = lineBox(b);
  const baseY = (l: Line) => l.baseline.reduce((s, p) => s + p[1], 0) / Math.max(l.baseline.length, 1);
  if (Math.abs(baseY(a) - baseY(b)) < 0.4 * Math.min(A.h, B.h)) return A.x + A.w / 2 >= B.x + B.w / 2 ? [a, b] : [b, a];
  return a.order <= b.order ? [a, b] : [b, a];
}

/** One line made of two that the engine cut apart: the outline around both, one baseline. */
export function mergedGeometry(a: Line, b: Line): { baseline: Point[]; boundary: Point[] } {
  const baseline = [...a.baseline, ...b.baseline].sort((p, q) => p[0] - q[0]).map(([x, y]) => [ri(x), ri(y)] as Point);
  const boundary = hull([...(a.boundary.length ? a.boundary : a.baseline), ...(b.boundary.length ? b.boundary : b.baseline)])
    .map(([x, y]) => [ri(x), ri(y)] as Point);
  return { baseline, boundary };
}

/** Clip a polygon to one side of the vertical line x = X (Sutherland–Hodgman). */
function clip(poly: Point[], X: number, keepRight: boolean): Point[] {
  const inside = (p: Point) => (keepRight ? p[0] >= X : p[0] <= X);
  const out: Point[] = [];
  poly.forEach((cur, i) => {
    const prev = poly[(i + poly.length - 1) % poly.length];
    const cross = (): Point => { const t = (X - prev[0]) / (cur[0] - prev[0]); return [X, prev[1] + t * (cur[1] - prev[1])]; };
    if (inside(cur)) { if (!inside(prev)) out.push(cross()); out.push(cur); }
    else if (inside(prev)) out.push(cross());
  });
  return out.map(([x, y]) => [ri(x), ri(y)] as Point);
}

function baselineAt(baseline: Point[], X: number): number {
  const pts = [...baseline].sort((a, b) => a[0] - b[0]);
  for (let i = 1; i < pts.length; i++) {
    const [p, q] = [pts[i - 1], pts[i]];
    if (X >= p[0] && X <= q[0]) return p[1] + ((X - p[0]) / Math.max(q[0] - p[0], 1)) * (q[1] - p[1]);
  }
  return pts[X < pts[0][0] ? 0 : pts.length - 1][1];
}

/** A line cut in two at x = X: the right piece (read first) and the left piece, or null when
 *  the cut is too near an end to leave two real pieces. */
export function splitGeometry(l: Line, X: number): { right: { baseline: Point[]; boundary: Point[] }; left: { baseline: Point[]; boundary: Point[] } } | null {
  const b = lineBox(l);
  if (X <= b.x + 10 || X >= b.x + b.w - 10) return null;
  const pts = [...l.baseline].sort((p, q) => p[0] - q[0]);
  const y = ri(baselineAt(pts, X));
  const left: Point[] = [...pts.filter((p) => p[0] < X), [ri(X), y]];
  const right: Point[] = [[ri(X), y], ...pts.filter((p) => p[0] > X)];
  const poly = l.boundary.length ? l.boundary : l.baseline;
  const L = clip(poly, X, false), R = clip(poly, X, true);
  if (left.length < 2 || right.length < 2 || L.length < 3 || R.length < 3) return null;
  return { right: { baseline: right, boundary: R }, left: { baseline: left, boundary: L } };
}

/** The text of a line cut at x = X: by the engine's word boxes while the text is still the
 *  engine's, otherwise at the space nearest the same share of the line. */
export function splitText(l: Line, X: number): [string, string] {
  if (l.text === l.engine_text && l.words.length && l.words.every((w) => w.box)) {
    const right = l.words.filter((w) => w.box![0] + w.box![2] / 2 >= X).map((w) => w.text);
    const left = l.words.filter((w) => w.box![0] + w.box![2] / 2 < X).map((w) => w.text);
    return [right.join(" "), left.join(" ")];
  }
  const b = lineBox(l);
  const share = (b.x + b.w - X) / Math.max(b.w, 1);
  const words = l.text.split(/\s+/).filter(Boolean);
  if (words.length < 2) return [l.text, ""];
  const cut = Math.min(words.length - 1, Math.max(1, Math.round(words.length * share)));
  return [words.slice(0, cut).join(" "), words.slice(cut).join(" ")];
}

/** Lines the engine cut where the writer left a window (a gap inside a line): pieces on the
 *  same row, side by side, that are really one line. Returns groups of line ids, each in
 *  reading order (right to left). Gaps that line up on several rows are a column gutter
 *  (two columns), not windows, and are left alone. Only body lines are considered. */
export function windowGroups(lines: Line[], pageWidth: number): string[][] {
  const body = lines.filter((l) => l.region === "main" && (l.boundary.length || l.baseline.length));
  if (body.length < 2) return [];
  const box = new Map(body.map((l) => [l.id, lineBox(l)]));
  const baseY = (l: Line) => l.baseline.length ? l.baseline.reduce((s, p) => s + p[1], 0) / l.baseline.length : box.get(l.id)!.y + box.get(l.id)!.h * 0.8;
  const pairs: { a: Line; b: Line; gap: [number, number] }[] = [];
  for (let i = 0; i < body.length; i++) {
    for (let j = i + 1; j < body.length; j++) {
      let a = body[i], b = body[j];
      let A = box.get(a.id)!, B = box.get(b.id)!;
      if (A.x < B.x) { [a, b] = [b, a]; [A, B] = [B, A]; } // a is the right piece
      const sameRow = Math.abs(baseY(a) - baseY(b)) < 0.45 * Math.min(A.h, B.h);
      const gap: [number, number] = [B.x + B.w, A.x];
      const width = gap[1] - gap[0];
      if (!sameRow || width < -0.05 * Math.min(A.w, B.w) || width > 0.45 * pageWidth) continue;
      // Nothing else on that row between them.
      const between = body.some((c) => c !== a && c !== b && Math.abs(baseY(c) - baseY(a)) < 0.45 * A.h
        && box.get(c.id)!.x + box.get(c.id)!.w / 2 > gap[0] && box.get(c.id)!.x + box.get(c.id)!.w / 2 < gap[1]);
      if (!between) pairs.push({ a, b, gap });
    }
  }
  // A column gutter: the same gap on three rows or more.
  const mid = (g: [number, number]) => (g[0] + g[1]) / 2;
  const windows = pairs.filter((p) => pairs.filter((q) => Math.abs(mid(q.gap) - mid(p.gap)) < 0.04 * pageWidth).length < 3);
  // Join chains (a line cut by two windows has three pieces).
  const parent = new Map<string, string>();
  const find = (x: string): string => { const p = parent.get(x) ?? x; if (p === x) return x; const r = find(p); parent.set(x, r); return r; };
  windows.forEach(({ a, b }) => parent.set(find(a.id), find(b.id)));
  const groups = new Map<string, Line[]>();
  windows.flatMap(({ a, b }) => [a, b]).forEach((l) => {
    const r = find(l.id);
    const g = groups.get(r) ?? [];
    if (!g.includes(l)) g.push(l);
    groups.set(r, g);
  });
  return [...groups.values()].map((g) => g.sort((x, y) => (box.get(y.id)!.x + box.get(y.id)!.w) - (box.get(x.id)!.x + box.get(x.id)!.w)).map((l) => l.id));
}
