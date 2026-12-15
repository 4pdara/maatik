// Screenshots of the editor and the AI review table at 1440 and 390, against mock_engine.py.
import { chromium } from "playwright";
import { mkdirSync, writeFileSync } from "node:fs";

const out = process.argv[2] || "shots-out";
mkdirSync(out, { recursive: true });
const browser = await chromium.launch();
const log = [];
for (const width of [1440, 390]) {
  const ctx = await browser.newContext({ viewport: { width, height: width > 500 ? 900 : 844 }, locale: "he-IL" });
  const page = await ctx.newPage();
  page.on("console", (m) => { if (m.type() === "error") log.push(`${width} console: ${m.text()}`); });
  page.on("pageerror", (e) => log.push(`${width} pageerror: ${e.message}`));
  await page.goto("http://127.0.0.1:3000/m/demo/p/1", { waitUntil: "load", timeout: 60000 });
  await page.waitForTimeout(5000);
  await page.screenshot({ path: `${out}/editor-${width}.png`, fullPage: true });
  // The line with an AI mark: focus its field so its marks box shows.
  const field = page.locator("textarea, [contenteditable=true]").first();
  if (await field.count()) { await field.click(); await page.waitForTimeout(800);
    await page.screenshot({ path: `${out}/editor-line-${width}.png`, fullPage: true }); }
  const name = "בדיקת AI לעמוד: טבלת תיקונים";
  let opened = false;
  for (const b of await page.getByRole("button", { name: /בדיקת AI\s*לעמוד/ }).all()) {
    if (await b.isVisible()) { await b.click(); opened = true; break; }
  }
  if (!opened) {
    for (const t of await page.getByText(name).all()) if (await t.isVisible()) { await t.click(); opened = true; break; }
  }
  if (!opened) {  // behind a menu on a phone
    for (const b of await page.getByRole("button", { name: /עוד|תפריט|כלים/ }).all()) {
      if (!(await b.isVisible())) continue;
      await b.click(); await page.waitForTimeout(400);
      for (const t of await page.getByText(name).all()) if (await t.isVisible()) { await t.click(); opened = true; break; }
      if (opened) break;
    }
  }
  log.push(`${width} review opened: ${opened}`);
  await page.waitForTimeout(2000);
  await page.screenshot({ path: `${out}/review-${width}.png`, fullPage: true });
  await ctx.close();
}
await browser.close();
writeFileSync(`${out}/log.txt`, log.join("\n") + "\n");
console.log(log.join("\n"));
