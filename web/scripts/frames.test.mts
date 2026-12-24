// The frames drawn around the lines on the scan (src/lib/frames.ts), on a drawn page whose lines are
// dense and touch one another, with outlines like the ones Kraken cuts: from the baseline above to
// the baseline below, and the last one down to the foot of the page (the owner, 24.12.2026).
//   node --experimental-strip-types --no-warnings scripts/frames.test.mts
import { tightFrames, type FrameLine } from "../src/lib/frames.ts";

let failed = 0;
const check = (ok: boolean, what: string) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}`); if (!ok) failed++; };
type P = [number, number];

const w = 1200, h = 1500, PITCH = 60, XH = 26, N = 14;
const data = new Uint8Array(w * h).fill(215);
const owner = new Int16Array(w * h).fill(-1);
let seed = 7;
const rnd = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff);
for (let i = 0; i < data.length; i++) data[i] += Math.round(rnd() * 10 - 5);
const rect = (x0: number, y0: number, x1: number, y1: number, who: number) => {
  for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { data[y * w + x] = 45; owner[y * w + x] = who; }
};
const slope = (x: number) => Math.round((x - 100) * 0.03);
const lines: FrameLine[] = [];
const MISSED = 9;   // a line that was not found: no frame may take it in
for (let i = 0; i < N; i++) {
  const base = 120 + i * PITCH;
  for (let x = 1080; x > 110; x -= 24) {
    if (rnd() < 0.15) continue;   // between words
    const y = base + slope(x), k = rnd();
    rect(x - 16, y - XH, x - 12, y, i); rect(x - 16, y - XH, x, y - XH + 5, i); rect(x - 4, y - XH, x, y, i);
    if (k < 0.08) rect(x - 4, y - XH - 24, x, y - XH, i);        // an ascender (lamed)
    else if (k < 0.16) rect(x - 4, y, x, y + 22, i);             // a descender (final kaf)
  }
  if (i === MISSED) continue;
  const up = base - PITCH, down = i === N - 1 ? h - 1 - slope(1100) : base + PITCH - 4;
  const a: P = [95, up + slope(95)], b: P = [1095, up + slope(1095)];
  lines.push({ id: `l${i}`, region: "main", baseline: [[95, base + slope(95)], [1095, base + slope(1095)]],
               boundary: [a, b, [1095, down + slope(1095)], [95, down + slope(95)]] });
}
lines.push({ id: "sig", region: "signature", baseline: [[100, 1400], [300, 1400]], boundary: [[100, 1300], [300, 1300], [300, 1420], [100, 1420]] });
const side: FrameLine = { id: "side", region: "main", baseline: [[1150, 200], [1152, 900]], boundary: [[1130, 200], [1170, 200], [1170, 900], [1130, 900]] };
lines.push(side);

const within = (p: P[], x: number, y: number) => {
  let c = false;
  for (let i = 0, j = p.length - 1; i < p.length; j = i++)
    if (p[i][1] > y !== p[j][1] > y && x < ((p[j][0] - p[i][0]) * (y - p[i][1])) / (p[j][1] - p[i][1]) + p[i][0]) c = !c;
  return c;
};
function look(shapes: Map<string, P[]>) {
  let both = 0, any = 0, own = 0, mine = 0, missed = 0;
  const list = [...shapes].filter(([id]) => /^l\d/.test(id));
  for (let y = 0; y < h; y += 2) for (let x = 90; x < 1100; x += 2) {
    const got = list.filter(([, p]) => within(p, x + 0.5, y + 0.5)).map(([id]) => id);
    if (got.length) any++;
    if (got.length > 1) both++;
    const o = owner[y * w + x];
    if (o === MISSED) { if (got.length) missed++; }
    else if (o >= 0) { mine++; if (got.length === 1 && got[0] === `l${o}`) own++; }
  }
  return { overlap: both / any, own: own / mine, missed };
}
const before = look(new Map(lines.map((l) => [l.id, l.boundary as P[]])));
const t = Date.now();
const frames = tightFrames({ data, w, h }, w, lines) as Map<string, P[]>;
const ms = Date.now() - t;
const after = look(frames);
const pc = (v: number) => `${(100 * v).toFixed(1)}%`;
console.log(`missed ${before.missed} -> ${after.missed}, overlap ${pc(before.overlap)} -> ${pc(after.overlap)}, writing in its own frame only ${pc(before.own)} -> ${pc(after.own)}, ${ms} ms`);
check(before.overlap > 0.3, "the stored outlines run into one another");
check(after.overlap < 0.002, "the frames do not");
check(after.own > 0.985, "each line's writing is in its own frame, and in no other");
check(after.missed < 0.05 * before.missed, "writing of a line that was not found stays outside every frame (but for strokes that touch it)");
const last = frames.get(`l${N - 1}`)!, foot = Math.max(...last.map((p) => p[1]));
check(foot < 120 + (N - 1) * PITCH + slope(1095) + 40, "the last line's frame ends under its writing, not at the foot of the page");
check(!frames.has("sig") && !frames.has("side"), "a signature and writing along the side keep the outline they have");
check([...frames].every(([id, p]) => { const b = lines.find((l) => l.id === id)!.boundary; const x0 = Math.min(...b.map((q) => q[0])), x1 = Math.max(...b.map((q) => q[0])); return p.every((q) => q[0] >= x0 - 1 && q[0] <= x1 + 1); }), "no frame reaches past the ends of what is read");

// A frame stays on its row (the owner, 24.12.2026, ליקוטי דינים page 1: a frame went down around a
// word of the row below and left out its own word). The baseline of l4 drops to the row below for a
// word and comes back, and its outline with it; a blot joins letters of l6 and l7.
const HOP: P = [300, 390];
const slip = lines.map((l) => l.id !== "l4" ? l : { ...l,
  baseline: [[95, 360 + slope(95)], [HOP[0], 360 + slope(HOP[0])], [HOP[0] + 2, 420 + slope(HOP[0])], [HOP[1] - 2, 420 + slope(HOP[1])], [HOP[1], 360 + slope(HOP[1])], [1095, 360 + slope(1095)]] as P[],
  boundary: [[95, 310 + slope(95)], [HOP[0], 310 + slope(HOP[0])], [HOP[0] + 2, 372 + slope(HOP[0])], [HOP[1] - 2, 372 + slope(HOP[1])], [HOP[1], 310 + slope(HOP[1])], [1095, 310 + slope(1095)],
             [1095, 416 + slope(1095)], [HOP[1], 416 + slope(HOP[1])], [HOP[1] - 2, 440 + slope(HOP[1])], [HOP[0], 440 + slope(HOP[0])], [95, 416 + slope(95)]] as P[] });
const blot = data.slice();
for (let y = 480 + slope(700) - 4; y < 540 + slope(700) - 20; y++) for (let x = 640; x < 760; x++) blot[y * w + x] = 45;
const kept = tightFrames({ data: blot, w, h }, w, slip) as Map<string, P[]>;
const band = (p: P[], x: number): P => {
  let lo = Infinity, hi = -Infinity;
  p.forEach((a, i) => { const b = p[(i + 1) % p.length]; if (a[0] !== b[0] && (a[0] <= x) !== (b[0] <= x)) { const y = a[1] + ((b[1] - a[1]) * (x - a[0])) / (b[0] - a[0]); lo = Math.min(lo, y); hi = Math.max(hi, y); } });
  return [lo, hi];
};
let off = 0;
for (const [id, p] of kept) {
  const base = 120 + Number(id.slice(1)) * PITCH, xs = p.map((q) => q[0]);
  for (let x = Math.min(...xs) + 6; x < Math.max(...xs) - 6; x += 3) {
    const [lo, hi] = band(p, x), b = base + slope(x);
    // It holds the middle of its own letters, and does not reach the middle of its neighbours'.
    if (!(lo < b - 0.6 * XH && hi > b - 0.4 * XH && lo > b - PITCH - 0.5 * XH + 2 && hi < b + PITCH - 0.5 * XH)) off++;
  }
}
check(off === 0, `every frame stays on its row, all along it (${off} places off)`);

// The same page looked at in a smaller picture: the frames come back in the page's own pixels.
const half = new Uint8Array((w / 2) * (h / 2));
for (let y = 0; y < h / 2; y++) for (let x = 0; x < w / 2; x++) half[y * (w / 2) + x] = data[2 * y * w + 2 * x];
const small = look(tightFrames({ data: half, w: w / 2, h: h / 2 }, w, lines) as Map<string, P[]>);
check(small.overlap < 0.01 && small.own > 0.95, `from a picture of half the size too (${pc(small.overlap)}, ${pc(small.own)})`);
check(tightFrames({ data: new Uint8Array(w * h).fill(200), w, h }, w, lines).size === 0, "a page with no writing: no frames, the stored outlines are drawn");
if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("all passed");
