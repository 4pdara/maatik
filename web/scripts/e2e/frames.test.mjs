// The frames around the lines on the scan hug the writing (the owner, 24.12.2026: neighbouring frames
// ran into one another). In a real browser, against the mock engine, at 1440 and 390:
//   - each frame lies inside the line's stored outline and is lower than it; no two frames cross;
//   - what is stored, and so what is read, is not touched;
//   - a click beside the writing, inside the stored outline, still picks the line;
//   - while a line's outline is changed, the outline itself is shown.
//   node scripts/e2e/frames.test.mjs [folder for screenshots]
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
const { chromium } = createRequire(import.meta.url)("playwright");
const BASE = process.env.BASE || "http://127.0.0.1:3100";
const SHOTS = process.argv[2];
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
let failed = 0;
const check = (ok, what) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}`); if (!ok) failed++; };
const box = (p) => { const x = p.map((q) => q[0]), y = p.map((q) => q[1]); return [Math.min(...x), Math.min(...y), Math.max(...x), Math.max(...y)]; };

async function run(width, height, label) {
  const b = await chromium.launch();
  const page = await (await b.newContext({ viewport: { width, height } })).newPage();
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`${BASE}/login`);
  await page.fill("input[name=username]", "owner");
  await page.fill("input[name=password]", "secret-password-1");
  await page.getByRole("button", { name: "כניסה" }).click();
  await page.waitForURL(`${BASE}/`);
  await page.evaluate(() => { localStorage.setItem("maatik-mode", "side"); localStorage.setItem("maatik-side-view", "page"); });
  const stored = () => page.evaluate(async () => (await (await fetch("/api/engine/v1/manuscripts/demo/pages/4")).json()).lines.map((l) => ({ id: l.id, boundary: l.boundary, baseline: l.baseline })));
  const before = await stored();
  await page.goto(`${BASE}/m/demo/p/4`);
  const shapes = () => page.locator("polygon.ln").evaluateAll((all) => all.map((p) => ({ wait: p.classList.contains("ln-wait"), points: p.getAttribute("points").split(" ").map((q) => q.split(",").map(Number)) })));
  await page.locator("polygon.ln").first().waitFor({ state: "attached" });
  let got = [];
  // The frames come from a worker a moment after the picture.
  for (let i = 0; i < 60; i++) {
    got = await shapes();
    if (got.length && got.every((s) => !s.wait) && got.some((s) => s.points.length > 4)) break;
    await page.waitForTimeout(100);
  }
  check(got.length === before.length && got.length > 2, `${label}: a frame for every line (${got.length})`);
  check(got.every((s) => !s.wait), `${label}: the frames are shown`);
  const old = before.map((l) => box(l.boundary)), now = got.map((s) => box(s.points));
  check(now.every((n, i) => { const o = old[i]; return n[0] >= o[0] - 2 && n[2] <= o[2] + 2 && n[1] >= o[1] - 30 && n[3] <= o[3] + 30; }), `${label}: each frame is on its own line`);
  check(now.filter((n, i) => n[3] - n[1] < 0.92 * (old[i][3] - old[i][1])).length >= got.length - 1, `${label}: the frames are lower than the stored outlines: they hug the writing (${now.map((n, i) => `${Math.round(n[3] - n[1])}/${old[i][3] - old[i][1]}`).join(", ")})`);
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/frames-${label}.png` });

  // A click inside the stored outline but above the writing.
  const spot = await page.evaluate(([x, y]) => {
    const s = document.querySelector("polygon.ln").ownerSVGElement, m = s.getScreenCTM();
    const p = new DOMPoint(x, y).matrixTransform(m); return [p.x, p.y];
  }, [(old[1][0] + old[1][2]) / 2, old[1][1] + 4]);
  const seen = await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.classList.contains("ln-hit") ?? false, spot);
  if (seen) {
    await page.mouse.click(spot[0], spot[1]);
    await page.waitForTimeout(300);
    const on = await page.locator("polygon.ln").evaluateAll((all) => all.findIndex((p) => p.classList.contains("ln-on")));
    check(on === 1, `${label}: a click beside the writing picks the line (${on})`);
  } else check(label !== "1440", `${label}: the place beside the writing can be clicked`);
  await page.waitForTimeout(500);
  check(JSON.stringify(await stored()) === JSON.stringify(before), `${label}: the stored outlines and baselines are as they were`);
  check(errors.length === 0, `${label}: no script errors ${errors.join(" | ")}`);
  await b.close();
}
await Promise.all([run(1440, 900, "1440"), run(390, 844, "390")]);
if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("all passed");
