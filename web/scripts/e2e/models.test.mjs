// The models page (the owner, 18.12.2026): every list there opens on a click, and the reading is
// shown as decoding (100 minus the error rate) in letters and in words, before and after. Also the
// decoding on a manuscript's page. Against the mock engine (web/scripts/e2e/mock_engine.py), at
// 1440 and 390. Saves screenshots to the folder given (default models-shots). Exits 1 on a failure.
//   node scripts/e2e/models.test.mjs [out]      (BASE defaults to http://127.0.0.1:3100)
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
const { chromium } = createRequire(import.meta.url)("playwright");

const BASE = process.env.BASE || "http://127.0.0.1:3100";
const out = process.argv[2] || "models-shots";
mkdirSync(out, { recursive: true });
let failed = 0;
function check(ok, what) {
  console.log(`${ok ? "ok  " : "FAIL"} ${what}`);
  if (!ok) failed++;
}
const noSideScroll = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);

async function run(width, height) {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width, height }, locale: "he-IL" });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(`${BASE}/login`);
  await page.fill("input[name=username]", "owner");
  await page.fill("input[name=password]", "secret-password-1");
  await page.getByRole("button", { name: "כניסה" }).click();
  await page.waitForURL(`${BASE}/`);

  await page.goto(`${BASE}/models`, { waitUntil: "networkidle" });
  const folds = page.locator("details.fold");
  const n = await folds.count();
  check(n === 5, `${width}: five lists that open (how to, manuscripts, versions, held out, line finder): ${n}`);
  const open0 = await folds.evaluateAll((ds) => ds.filter((d) => d.open).length);
  check(open0 === 0, `${width}: all closed when the page opens (${open0} open)`);
  check(!(await page.locator("table").first().isVisible()), `${width}: the versions table is hidden while closed`);
  const text = await page.locator("main").innerText();
  check(text.includes("93.0%") && text.includes("פענוח אותיות"), `${width}: decoding in letters of the active version (93.0%) shown above the lists`);
  check(text.includes("79.0%") && text.includes("פענוח מילים"), `${width}: decoding in words of the active version (79.0%)`);
  const bar = page.getByTestId("new-lines");
  const barText = await bar.innerText().catch(() => "");
  check(barText.includes("450") && barText.includes("600") && barText.includes("עוד 150"), `${width}: new lines bar: 450 of the target 600 (${barText.replace(/\s+/g, " ").slice(0, 90)})`);
  check(await page.getByRole("progressbar").count() === 1, `${width}: the bar is a progress bar`);
  check(await noSideScroll(page), `${width}: no sideways scroll, closed`);
  await page.screenshot({ path: `${out}/models-closed-${width}.png`, fullPage: true });

  for (const s of await page.locator("details.fold > summary").all()) await s.click();
  const open1 = await folds.evaluateAll((ds) => ds.filter((d) => d.open).length);
  check(open1 === n, `${width}: each opens on a click (${open1} of ${n})`);
  check(await page.locator("table").first().isVisible(), `${width}: the versions table shows once open`);
  // On a phone the table is a card per version and the column names come from data-k, so look there.
  const cells = await page.locator('td[data-k="פענוח אותיות לפני"], td[data-k="פענוח מילים אחרי"]').count();
  check(cells === 6, `${width}: the table has decoding before and after, letters and words (${cells} cells for 3 versions)`);
  const held = page.locator("details.fold", { hasText: "כתבי יד בצד" });
  await held.locator("input[type=checkbox]").first().check();
  check((await held.locator("summary").innerText()).includes("נבחרו 1"), `${width}: the held-out list's line says what was picked`);
  check(await noSideScroll(page), `${width}: no sideways scroll, open`);
  await page.screenshot({ path: `${out}/models-open-${width}.png`, fullPage: true });

  await page.goto(`${BASE}/m/demo`, { waitUntil: "networkidle" });
  const ms = await page.locator("main").innerText();
  check(ms.includes("פענוח אותיות") && ms.includes("96.8%"), `${width}: manuscript page shows decoding in letters (96.8%)`);
  check(ms.includes("פענוח מילים 82.0%"), `${width}: manuscript page shows decoding in words (82.0%)`);
  await page.screenshot({ path: `${out}/manuscript-${width}.png`, fullPage: false });

  // "Improve the model" dialog: recalibrate from the general model (the manuscript has v1).
  let train = page.locator("button", { hasText: "שפר את המודל" }).filter({ visible: true });
  if (await train.count() === 0) {
    await page.getByRole("button", { name: "פעולות" }).click();
    train = page.locator("button", { hasText: "שפר את המודל" }).filter({ visible: true });
  }
  await train.first().click();
  const restart = page.getByTestId("restart-from-shared");
  await restart.waitFor({ timeout: 10000 });
  const rt = await restart.innerText();
  check(rt.includes("כייל מחדש מהמודל הכללי"), `${width}: the dialog has "recalibrate from the general model"`);
  check(rt.includes("מהמודל הכללי (v2)") && rt.includes("ולא מ-v1"), `${width}: it says it starts from the general model v2, not v1 (${rt.replace(/\s+/g, " ").slice(0, 80)})`);
  check(rt.includes("41") && rt.includes("נשארת"), `${width}: it says it learns from all 41 approved lines and the old version stays unless better`);
  check(await noSideScroll(page), `${width}: no sideways scroll, training dialog`);
  await page.screenshot({ path: `${out}/restart-${width}.png`, fullPage: false });
  console.log(`SHOT restart-${width} ${(await page.screenshot({ type: "jpeg", quality: 50 })).toString("base64")}`);
  const sent = page.waitForRequest((r) => r.url().includes("/calibrate") && r.method() === "POST");
  await restart.getByRole("button", { name: "כייל מחדש מהמודל הכללי" }).click();
  check((await sent).url().includes("from_shared=true"), `${width}: the button asks the engine to start from the shared model`);

  check(errors.length === 0, `${width}: no errors in the page${errors.length ? ": " + errors.join(" | ") : ""}`);
  await b.close();
}

await run(1440, 900);
await run(390, 844);
if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("all passed");
