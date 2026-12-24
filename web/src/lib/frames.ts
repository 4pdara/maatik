import type { Line, Point } from "./types";

/* The frame drawn around each line on the scan (24.12.2026).
 *
 * A line's stored outline (`boundary`) is what the recognition reads. Kraken cuts it anywhere
 * between the baseline of the line above and the baseline of the line below, so on a dense page
 * neighbouring outlines run into each other, and under the last line of a page, where nothing
 * stops it, the outline runs far down the paper. Changing the stored outline changes the reading
 * (made larger it read worse, twice: STATUS.md, 15.12.2026), so it is left as it is. Only what is
 * drawn is worked out here, from the scan itself: every piece of ink is given to one line, and
 * the frame hugs that ink. Two neighbours share one border between them, so frames never cross.
 *
 * Sideways a frame never goes past the stored outline: a letter the outline leaves out is not
 * read, and the person has to see that. */

/** What a frame is worked out from: no text. */
export type FrameLine = Pick<Line, "id" | "region" | "baseline" | "boundary">;

export interface Gray { data: Uint8Array | Uint8ClampedArray; w: number; h: number }

/** Ink: pixels clearly darker than the paper around them (mean of a window, by an integral image). */
export function inkMask(g: Gray, win: number): Uint8Array {
  const { data, w, h } = g;
  const W = w + 1;
  const sum = new Float64Array(W * (h + 1)), sq = new Float64Array(W * (h + 1));
  for (let y = 0; y < h; y++) {
    let a = 0, b = 0;
    for (let x = 0; x < w; x++) {
      const v = data[y * w + x];
      a += v; b += v * v;
      sum[(y + 1) * W + x + 1] = sum[y * W + x + 1] + a;
      sq[(y + 1) * W + x + 1] = sq[y * W + x + 1] + b;
    }
  }
  const out = new Uint8Array(w * h), r = Math.max(4, win >> 1);
  for (let y = 0; y < h; y++) {
    const y0 = Math.max(0, y - r), y1 = Math.min(h, y + r + 1);
    for (let x = 0; x < w; x++) {
      const x0 = Math.max(0, x - r), x1 = Math.min(w, x + r + 1);
      const n = (x1 - x0) * (y1 - y0);
      const area = (t: Float64Array) => t[y1 * W + x1] - t[y0 * W + x1] - t[y1 * W + x0] + t[y0 * W + x0];
      const m = area(sum) / n, sd = Math.sqrt(Math.max(0, area(sq) / n - m * m));
      // Sauvola: the threshold drops where the window is flat (bare paper).
      if (data[y * w + x] < m * (1 + 0.16 * (sd / 128 - 1)) && m - data[y * w + x] > 10) out[y * w + x] = 1;
    }
  }
  return out;
}

/** Connected pieces of ink (8 neighbours): a label per pixel (0: none) and how many there are. */
function pieces(ink: Uint8Array, w: number, h: number): { label: Int32Array; n: number } {
  const label = new Int32Array(w * h), up: number[] = [0];
  const root = (i: number) => { while (up[i] !== i) { up[i] = up[up[i]]; i = up[i]; } return i; };
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const p = y * w + x;
    if (!ink[p]) continue;
    let l = 0;
    const near = (q: number) => {
      const m = label[q];
      if (!m) return;
      const r = root(m);
      if (!l) l = r; else if (r !== l) { const lo = Math.min(l, r); up[Math.max(l, r)] = lo; l = lo; }
    };
    if (x > 0) near(p - 1);
    if (y > 0) { if (x > 0) near(p - w - 1); near(p - w); if (x < w - 1) near(p - w + 1); }
    if (!l) { l = up.length; up.push(l); }
    label[p] = l;
  }
  const id = new Int32Array(up.length);
  let n = 0;
  for (let i = 1; i < up.length; i++) if (root(i) === i) id[i] = ++n;
  for (let i = 1; i < up.length; i++) id[i] = id[root(i)];
  for (let p = 0; p < label.length; p++) if (label[p]) label[p] = id[label[p]];
  return { label, n };
}

const median = (v: number[]) => { const s = [...v].sort((a, b) => a - b); return s.length ? s[s.length >> 1] : 0; };

/** Rolling minimum (or maximum) over x-r … x+r. NaN is "nothing here". */
function rolling(v: Float64Array, r: number, max: boolean): Float64Array {
  const out = new Float64Array(v.length).fill(NaN);
  for (let x = 0; x < v.length; x++) {
    let b = NaN;
    for (let k = Math.max(0, x - r); k <= Math.min(v.length - 1, x + r); k++) {
      const c = v[k];
      if (!Number.isNaN(c) && (Number.isNaN(b) || (max ? c > b : c < b))) b = c;
    }
    out[x] = b;
  }
  return out;
}

function mean(v: Float64Array, r: number): Float64Array {
  const out = new Float64Array(v.length), s = new Float64Array(v.length + 1);
  for (let x = 0; x < v.length; x++) s[x + 1] = s[x] + v[x];
  for (let x = 0; x < v.length; x++) {
    const a = Math.max(0, x - r), b = Math.min(v.length, x + r + 1);
    out[x] = (s[b] - s[a]) / (b - a);
  }
  return out;
}

/** A baseline without its bumps. A line of writing bends slowly; a baseline that drops to the row
 *  below for a word and comes back (the owner, 24.12.2026: ליקוטי דינים page 1) is a slip of the line
 *  finder, and the frame must stay on its row. Each height is the median of those around it, `r`
 *  columns to each side, after the line's own slant is taken off. */
function steady(v: Float64Array, r: number): Float64Array {
  const n = v.length, step = Math.max(1, Math.round(r / 24));
  const slants: number[] = [], far = Math.max(1, n >> 1);
  for (let x = 0; x + far < n; x += step) slants.push((v[x + far] - v[x]) / far);
  const slant = median(slants), out = new Float64Array(n);
  let prev = 0;
  for (let x = 0; x < n + step; x += step) {
    const c = Math.min(x, n - 1), near: number[] = [];
    for (let k = Math.max(0, c - r); k <= Math.min(n - 1, c + r); k += step) near.push(v[k] - slant * (k - c));
    out[c] = median(near);
    for (let k = prev + 1; k < c; k++) out[k] = out[prev] + ((out[c] - out[prev]) * (k - prev)) / (c - prev);
    prev = c;
  }
  return out;
}

/** Fewer points along a path, none further than `tol` from it up or down (x keeps growing). */
function thin(xs: number[], ys: ArrayLike<number>, tol: number): Point[] {
  const keep = new Uint8Array(xs.length);
  const stack: [number, number][] = [[0, xs.length - 1]];
  keep[0] = keep[xs.length - 1] = 1;
  while (stack.length) {
    const [a, b] = stack.pop()!;
    let worst = tol, at = -1;
    for (let i = a + 1; i < b; i++) {
      const y = ys[a] + ((ys[b] - ys[a]) * (xs[i] - xs[a])) / (xs[b] - xs[a]);
      const d = Math.abs(y - ys[i]);
      if (d > worst) { worst = d; at = i; }
    }
    if (at > 0) { keep[at] = 1; stack.push([a, at], [at, b]); }
  }
  const out: Point[] = [];
  xs.forEach((x, i) => { if (keep[i]) out.push([x, ys[i]]); });
  return out;
}

interface Row {
  id: string; x0: number; x1: number;          // columns of the stored outline (working pixels)
  base: Float64Array;                           // the baseline's height at each of its columns
  from: Float64Array; to: Float64Array;         // the stored outline's top and bottom, per column
  xh: number;                                   // height of its letters
  top: Float64Array; bot: Float64Array;         // its own ink, per column (NaN: none)
  n: number;                                    // how many pixels of ink it owns
}

/** The top and bottom of an outline at every column x0 … x1 (working pixels). */
function spans(poly: Point[], x0: number, x1: number): { from: Float64Array; to: Float64Array } {
  const from = new Float64Array(x1 - x0 + 1).fill(Infinity), to = new Float64Array(x1 - x0 + 1).fill(-Infinity);
  const put = (x: number, y: number) => {
    const k = x - x0;
    if (k < 0 || k > x1 - x0) return;
    if (y < from[k]) from[k] = y;
    if (y > to[k]) to[k] = y;
  };
  poly.forEach((p, i) => {
    const q = poly[(i + 1) % poly.length];
    const [a, b] = p[0] <= q[0] ? [p, q] : [q, p];
    put(Math.round(a[0]), a[1]); put(Math.round(b[0]), b[1]);
    for (let x = Math.ceil(a[0]); x <= b[0]; x++) put(x, b[0] > a[0] ? a[1] + ((b[1] - a[1]) * (x - a[0])) / (b[0] - a[0]) : a[1]);
  });
  return { from, to };
}

/** Lines that keep their stored outline as the frame: a signature is an area, not a row, and
 *  writing up or down the page has no top and bottom here. */
const asStored = (l: FrameLine) => {
  if (l.region === "signature" || l.region === "decoration" || l.boundary.length < 3 || l.baseline.length < 2) return true;
  const p = l.baseline[0], q = l.baseline[l.baseline.length - 1];
  return Math.abs(q[1] - p[1]) > 0.7 * Math.abs(q[0] - p[0]);   // written along the side of the page
};

/** A tight frame per line id, in the page's own pixels. `g` is the scan (any size, usually
 *  smaller than the page), `width` the page's width. A line is missing from the result when
 *  no writing was found for it; it is then drawn as stored. */
export function tightFrames(g: Gray, width: number, lines: FrameLine[]): Map<string, Point[]> {
  const out = new Map<string, Point[]>();
  const { w, h } = g, s = w / width;
  const rows: Row[] = [];
  for (const l of lines) {
    if (asStored(l)) continue;
    const across = l.boundary.map((p) => p[0]);
    const x0 = Math.max(0, Math.round(Math.min(...across) * s)), x1 = Math.min(w - 1, Math.round(Math.max(...across) * s));
    if (x1 - x0 < 4) continue;
    const pts = [...l.baseline].map(([x, y]) => [x * s, y * s] as Point).sort((p, q) => p[0] - q[0]);
    const base = new Float64Array(x1 - x0 + 1);
    let k = 0;
    for (let x = x0; x <= x1; x++) {
      while (k < pts.length - 2 && x > pts[k + 1][0]) k++;
      const [p, q] = [pts[k], pts[k + 1]];
      const t = Math.max(0, Math.min(1, (x - p[0]) / Math.max(q[0] - p[0], 1e-6)));
      base[x - x0] = p[1] + t * (q[1] - p[1]);
    }
    const nan = () => new Float64Array(x1 - x0 + 1).fill(NaN);
    rows.push({ id: l.id, x0, x1, base, ...spans(l.boundary.map(([x, y]) => [x * s, y * s] as Point), x0, x1), xh: 0, top: nan(), bot: nan(), n: 0 });
  }
  if (!rows.length) return out;

  // The rows that stand at each column, top to bottom.
  const at: number[][] = Array.from({ length: w }, () => []);
  rows.forEach((r, i) => { for (let x = r.x0; x <= r.x1; x++) at[x].push(i); });
  const y = (i: number, x: number) => rows[i].base[x - rows[i].x0];
  for (let x = 0; x < w; x++) at[x].sort((a, b) => y(a, x) - y(b, x));

  // The distance to the row above, for the size of the letters where the ink cannot tell.
  const gaps: number[] = [];
  for (let x = 0; x < w; x += 7) for (let k = 1; k < at[x].length; k++) gaps.push(y(at[x][k], x) - y(at[x][k - 1], x));
  const pitch = Math.max(8, median(gaps.filter((d) => d > 4)) || h / 30);
  const ink = inkMask(g, Math.round(pitch * 1.6));
  for (const r of rows) r.base = steady(r.base, Math.round(3 * pitch));
  for (let x = 0; x < w; x++) at[x].sort((a, b) => y(a, x) - y(b, x));

  // Where the letters really stand: the baseline runs under them on one manuscript and through
  // their middle on another. The band around it with the bulk of the ink, inside the outline.
  const reach = Math.max(4, Math.round(Math.min(pitch * 0.95, h / 12)));
  const bands = rows.map((r) => {
    const prof = new Float64Array(2 * reach + 1);
    let all = 0;
    for (let k = 0; k <= r.x1 - r.x0; k++) for (let d = -reach; d <= reach; d++) {
      const yy = Math.round(r.base[k] + d);
      if (yy >= 0 && yy < h && yy >= r.from[k] && yy <= r.to[k] && ink[yy * w + r.x0 + k]) { prof[d + reach]++; all++; }
    }
    if (all <= 20) return null;
    const soft = mean(prof, Math.max(1, Math.round(reach / 16)));
    let at = 0;
    // The nearest band to the baseline: an outline often takes in the letters of the row below too.
    const pull = (d: number) => soft[d] * Math.exp(-(((d - reach) / (0.5 * pitch)) ** 2));
    soft.forEach((_, d) => { if (pull(d) > pull(at)) at = d; });
    let a = at, b = at;
    while (a > 0 && soft[a - 1] >= 0.4 * soft[at]) a--;
    while (b < 2 * reach && soft[b + 1] >= 0.4 * soft[at]) b++;
    return { up: a - reach, down: b - reach };
  });
  const usual = median(bands.flatMap((b) => (b ? [b.down - b.up] : [])).filter((v) => v > 2)) || pitch * 0.45;
  const shift = median(bands.flatMap((b) => (b ? [b.down] : [])));
  rows.forEach((r, i) => {
    const b = bands[i], ok = b && b.down - b.up > 0.5 * usual && b.down - b.up < 2 * usual;
    r.xh = ok ? Math.max(0.7 * usual, Math.min(1.5 * usual, b.down - b.up)) : usual;
    const d = ok ? b.down : shift;
    for (let k = 0; k < r.base.length; k++) r.base[k] += d;
  });

  // Every piece of ink to one line. `core` is where a row's letters stand; a piece belongs to
  // the row whose core holds most of it. A long stroke that only crosses the next row (ל, ק, ך)
  // stays with its own; a piece with real writing in two rows (letters that touch) is cut
  // between them. Dots and marks outside every core go to the nearest row.
  const { label, n } = pieces(ink, w, h);
  const total = new Int32Array(n + 1), inside = new Int32Array(n + 1);
  const share: Map<number, number>[] = Array.from({ length: n + 1 }, () => new Map());
  // How many columns of a row's core a piece takes: letters are wide there, a stroke that only
  // passes through (ל, ק, ך) is not.
  const wide: Map<number, number>[] = Array.from({ length: n + 1 }, () => new Map()), seen = new Int32Array(n + 1);
  const nearest = (x: number, yy: number): { i: number; d: number } => {
    let i = -1, d = Infinity;
    for (const k of at[x]) {
      const b = y(k, x), t = b - rows[k].xh;
      const e = yy < t ? (t - yy) / rows[k].xh : yy > b ? (yy - b) / rows[k].xh : 0;
      if (e < d) { d = e; i = k; }
    }
    return { i, d };
  };
  for (let yy = 0; yy < h; yy++) for (let x = 0; x < w; x++) {
    const c = label[yy * w + x];
    if (!c) continue;
    total[c]++;
    const { i, d } = nearest(x, yy);
    if (i >= 0 && yy >= rows[i].from[x - rows[i].x0] - 1 && yy <= rows[i].to[x - rows[i].x0] + 1) inside[c]++;
    if (i >= 0 && d === 0) share[c].set(i, (share[c].get(i) ?? 0) + 1);
  }
  rows.forEach((r, i) => {
    seen.fill(-1);
    for (let x = r.x0; x <= r.x1; x++) {
      const b = r.base[x - r.x0];
      for (let yy = Math.max(0, Math.ceil(b - r.xh)); yy <= Math.min(h - 1, b); yy++) {
        const c = label[yy * w + x];
        if (c && seen[c] !== x) { seen[c] = x; wide[c].set(i, (wide[c].get(i) ?? 0) + 1); }
      }
    }
  });
  // The edge of the paper, a ruled margin: tall, narrow, past several rows. Not writing.
  const tall = new Uint8Array(n + 1), size = new Int32Array(n + 1);
  {
    const x0 = new Int32Array(n + 1).fill(w), x1 = new Int32Array(n + 1), y0 = new Int32Array(n + 1).fill(h), y1 = new Int32Array(n + 1);
    for (let yy = 0; yy < h; yy++) for (let x = 0; x < w; x++) {
      const c = label[yy * w + x];
      if (!c) continue;
      if (x < x0[c]) x0[c] = x; if (x > x1[c]) x1[c] = x; if (yy < y0[c]) y0[c] = yy; if (yy > y1[c]) y1[c] = yy;
    }
    for (let c = 1; c <= n; c++) {
      if (y1[c] - y0[c] > 2.5 * pitch && x1[c] - x0[c] < 0.3 * (y1[c] - y0[c])) tall[c] = 1;
      size[c] = Math.max(x1[c] - x0[c], y1[c] - y0[c]) + 1;
    }
  }
  const speck = Math.max(3, Math.round((usual * usual) / 90));
  const owner = new Int32Array(n + 1).fill(-1);   // -1: pixel by pixel, -2: not writing
  for (let c = 1; c <= n; c++) {
    if (total[c] < speck || tall[c]) { owner[c] = -2; continue; }
    const by = [...share[c]].sort((p, q) => q[1] - p[1]);
    // A letter that stands between the rows as they were found, not on one of them: it is of a row
    // that ends short of it, or was not found. A dot or an accent is small and goes to the nearest.
    if (size[c] > 0.8 * usual && by.reduce((v, q) => v + q[1], 0) < 0.25 * total[c]) { owner[c] = -2; continue; }
    const letters = by.slice(1).some(([i]) => (wide[c].get(i) ?? 0) > 0.8 * rows[i].xh);
    if (by.length === 1 || (by.length > 1 && !letters && by[1][1] < 0.3 * by[0][1])) owner[c] = by[0][0];
  }
  // Writing outside the stored outline is not the row's (a line that was not found, above or
  // below, must not look found). Only a letter that is mostly inside is followed past the edge.
  const PAST = 0.8;             // how far, in letter heights
  for (let yy = 0; yy < h; yy++) for (let x = 0; x < w; x++) {
    const c = label[yy * w + x];
    if (!c || owner[c] === -2) continue;
    let i = owner[c];
    if (i < 0) { const q = nearest(x, yy); if (q.d > 0.9) continue; i = q.i; }
    if (i < 0) continue;
    const r = rows[i];
    if (x < r.x0 || x > r.x1) continue;
    const k = x - r.x0, past = owner[c] >= 0 && inside[c] >= 0.5 * total[c] ? PAST * r.xh : 1;
    if (yy < r.from[k] - past || yy > r.to[k] + past) continue;
    if (Number.isNaN(r.top[k]) || yy < r.top[k]) r.top[k] = yy;
    if (Number.isNaN(r.bot[k]) || yy > r.bot[k]) r.bot[k] = yy;
    r.n++;
  }

  // A row whose baseline does not run under its letters (a catchword, a line drawn by hand): the
  // ink inside its stored outline that no other row took.
  const used = new Uint8Array(rows.length);
  rows.forEach((r, i) => { used[i] = r.n >= 2 * speck ? 1 : 0; });
  rows.forEach((r, i) => {
    if (used[i]) return;
    r.top.fill(NaN); r.bot.fill(NaN); r.n = 0;
    for (let x = r.x0; x <= r.x1; x++) for (let yy = Math.max(0, Math.ceil(r.from[x - r.x0])); yy <= Math.min(h - 1, r.to[x - r.x0]); yy++) {
      const c = label[yy * w + x];
      if (!c || owner[c] === -2 || (owner[c] >= 0 && used[owner[c]])) continue;
      const k = x - r.x0;
      if (Number.isNaN(r.top[k])) r.top[k] = yy;
      r.bot[k] = yy; r.n++;
    }
  });

  // The frame before its neighbours are looked at: the ink's top and bottom, evened out along
  // the line so it does not climb around every letter, with a small margin.
  const edges = rows.map((r) => {
    const len = r.x1 - r.x0 + 1;
    if (r.n < 2 * speck) return null;
    let a = 0, b = len - 1;
    while (a < b && Number.isNaN(r.top[a])) a++;
    while (b > a && Number.isNaN(r.top[b])) b--;
    const m = Math.max(1.5, 0.14 * r.xh);
    a = Math.max(0, Math.floor(a - m)); b = Math.min(len - 1, Math.ceil(b + m));
    const even = Math.max(2, Math.round(0.45 * r.xh));
    const T = rolling(r.top, even, false), B = rolling(r.bot, even, true);
    // A gap between words, or writing too faint to see: straight across at the usual height of
    // this row's letters. Nowhere thinner than they are.
    const above: number[] = [], below: number[] = [];
    for (let k = 0; k < len; k++) if (!Number.isNaN(r.top[k])) { above.push(r.base[k] - r.top[k]); below.push(r.bot[k] - r.base[k]); }
    const up = median(above), down = Math.max(0, median(below));
    for (let k = 0; k < len; k++) {
      const roof = r.base[k] - Math.max(up, 0.5 * r.xh), floor = r.base[k] + down;
      if (Number.isNaN(T[k])) { T[k] = roof; B[k] = floor; continue; }
      T[k] = Math.min(T[k], r.base[k] - 0.8 * (r.base[k] - roof)); B[k] = Math.max(B[k], floor - 0.2 * r.xh);
    }
    const top = mean(T, even), bot = mean(B, even);
    for (let k = 0; k < len; k++) { top[k] -= m; bot[k] += m; }
    return { a, b, top, bot };
  });

  // One border between each two neighbours: in the clear between the upper row's ink and the
  // lower row's, as near the middle of the two frames as it can. Both frames stop there.
  const slim = Math.max(1, Math.round(0.12 * usual));
  const GAP = 0.75;
  const pairs = new Map<string, { i: number; j: number; xs: number[] }>();
  for (let x = 0; x < w; x++) {
    const here = at[x].filter((i) => { const e = edges[i]; return e && x - rows[i].x0 >= e.a && x - rows[i].x0 <= e.b; });
    for (let q = 1; q < here.length; q++) {
      const key = `${here[q - 1]},${here[q]}`;
      const p = pairs.get(key);
      if (p) p.xs.push(x); else pairs.set(key, { i: here[q - 1], j: here[q], xs: [x] });
    }
  }
  for (const { i, j, xs } of pairs.values()) {
    const R = rows[i], S = rows[j], E = edges[i]!, F = edges[j]!;
    if (!xs.some((x) => E.bot[x - R.x0] + 2 * GAP > F.top[x - S.x0])) continue;
    const m = xs.length;
    const lo = new Float64Array(m), hi = new Float64Array(m);
    xs.forEach((x, k) => { lo[k] = R.bot[x - R.x0]; hi[k] = S.top[x - S.x0]; });
    const lo2 = rolling(lo, slim, true), hi2 = rolling(hi, slim, false);
    let cut: Float64Array = new Float64Array(m);
    xs.forEach((x, k) => { cut[k] = (E.bot[x - R.x0] + F.top[x - S.x0]) / 2; });
    // Keep it on the clear side of the ink, then even it out; a few rounds settle both.
    const clear = (v: Float64Array, l: Float64Array, u: Float64Array) => {
      for (let k = 0; k < m; k++) {
        const a = l[k], b = u[k];
        if (a > b) v[k] = (a + b) / 2;   // the two rows' ink pass one another here: halfway
        else if (v[k] < a) v[k] = a;
        else if (v[k] > b) v[k] = b;
      }
    };
    clear(cut, lo2, hi2);
    for (let t = 0; t < 4; t++) { cut = mean(cut, slim); clear(cut, lo, hi); }
    cut = mean(cut, 1);
    // A tail that comes down into the next row's letters is cut off by the border there: the
    // border may go a little into a row, never across it, or the frame would leave its row.
    xs.forEach((x, k) => {
      const a = R.base[x - R.x0] - 0.1 * R.xh, b = S.base[x - S.x0] - 0.65 * S.xh;
      cut[k] = a > b ? (a + b) / 2 : Math.max(a, Math.min(b, cut[k]));
    });
    xs.forEach((x, k) => {
      const ki = x - R.x0, kj = x - S.x0;
      E.bot[ki] = Math.min(E.bot[ki], cut[k] - GAP);
      F.top[kj] = Math.max(F.top[kj], cut[k] + GAP);
    });
  }

  const px = ([x, yy]: Point): Point => [Math.round((x / s) * 10) / 10, Math.round((Math.max(0, Math.min(h, yy)) / s) * 10) / 10];
  rows.forEach((r, i) => {
    const e = edges[i];
    if (!e || e.b - e.a < 3) return;
    const xs: number[] = [], top: number[] = [], bot: number[] = [];
    for (let k = e.a; k <= e.b; k++) {
      xs.push(r.x0 + k);
      const t = e.top[k], b = Math.max(e.bot[k], t + 1);
      top.push(t); bot.push(b);
    }
    out.set(r.id, [...thin(xs, top, GAP * 0.9), ...thin(xs, bot, GAP * 0.9).reverse()].map(px));
  });
  return out;
}
