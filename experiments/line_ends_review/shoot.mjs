import { chromium } from "playwright";
import { readFileSync } from "node:fs";
const b = await chromium.launch(); let bad = 0;
const ok = (n, v) => { console.log((v ? "ok   " : "FAIL ") + n); if (!v) bad++; };
const mock = () => { const docs = {}, subs = []; const snap = () => ({ docs: Object.entries(docs).map(([id, d]) => ({ id, data: () => d })) });
  const fire = () => subs.forEach(f => f(snap())); window.__docs = docs;
  const db = { doc: p => { const id = p.split("/")[1]; return { set: async d => { docs[id] = d; fire(); }, delete: async () => { delete docs[id]; fire(); } }; },
    collection: () => ({ limit: () => ({ onSnapshot: f => { subs.push(f); setTimeout(() => f(snap()), 50); } }) }) };
  window.claude = { use: async n => n === "db" ? db : null }; };
for (const [w, scheme] of [[1280, "light"], [390, "light"], [1280, "dark"]]) {
  const p = await b.newPage({ viewport: { width: w, height: 900 }, colorScheme: scheme }); await p.addInitScript(mock);
  p.on("pageerror", e => ok("page error " + e, false));
  await p.goto("http://127.0.0.1:8123/index.html"); await p.waitForSelector("article"); await p.waitForTimeout(600);
  ok(w + " no sideways scroll", await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  ok(w + " six cards", await p.locator("article").count() === 6);
  const c = p.locator("article").first();
  await c.getByRole("button", { name: "לפני" }).click(); await c.getByRole("button", { name: "המסגרת נכונה" }).click(); await p.waitForTimeout(600);
  ok(w + " saved: frame yes, old text", await p.evaluate(() => { const d = window.__docs["sample-1-l0"]; return d && d.frame === "yes" && d.text === "old"; }));
  await p.locator("article").nth(1).getByRole("button", { name: "לא נכונה" }).click(); await p.waitForTimeout(400);
  ok(w + " rejected", await p.evaluate(() => window.__docs["sample-1-l1"]?.frame === "no"));
  await p.locator("section").nth(1).getByRole("button", { name: /אשר את 2 ההצעות/ }).click(); await p.waitForTimeout(400);
  ok(w + " a page at once leaves the flagged one", await p.evaluate(() => window.__docs["sample-4-l0"]?.frame === "yes" && window.__docs["sample-4-l2"]?.frame === "yes" && !window.__docs["sample-4-l1"]));
  ok(w + " approved line keeps its text", await p.evaluate(() => !("text" in window.__docs["sample-4-l2"])));
  ok(w + " count", (await p.locator("#count").innerText()).includes("4 מתוך 6"));
  await p.locator("article").nth(1).getByRole("button", { name: "בטל החלטה" }).click(); await p.waitForTimeout(200);
  ok(w + " undone", await p.evaluate(() => !window.__docs["sample-1-l1"]));
  await p.locator("article").nth(1).getByRole("button", { name: "כל השורה" }).click();
  await p.evaluate(() => scrollTo(0, 0)); await p.waitForTimeout(500);
  ok(w + " pictures", await p.evaluate(async () => { const u = [...new Set([...document.querySelectorAll("svg image")].map(i => i.getAttribute("href")))]; return u.length > 0 && (await Promise.all(u.map(async h => (await fetch(h)).ok))).every(Boolean); }));
  await p.screenshot({ path: `s-${w}-${scheme}.jpg`, type: "jpeg", quality: 60, fullPage: w !== 390, clip: undefined });
}
await b.close(); process.exit(bad ? 1 : 0);
