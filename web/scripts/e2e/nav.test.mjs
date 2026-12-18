// The navigation bars are for someone who is signed in (the owner, 18.12.2026: the bottom bar
// showed on the login screen before signing in). When a signed-out person opens any address,
// middleware.ts shows the login page at that same address, so the bars cannot rely on the path:
// the login, sign-up and "sign in again" screens carry data-no-nav and globals.css hides the bars.
// At 390 (bottom bar) and 1440 (side rail), against the mock engine and the site on BASE.
//   node scripts/e2e/nav.test.mjs            (BASE defaults to http://127.0.0.1:3100)
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");

const BASE = process.env.BASE || "http://127.0.0.1:3100";
let failed = 0;
function check(ok, what) {
  console.log(`${ok ? "ok  " : "FAIL"} ${what}`);
  if (!ok) failed++;
}

// What the person sees of the bars: the bottom bar, its spacer, the side rail, and the room the
// page keeps for the rail.
const bars = (page) => page.evaluate(() => {
  const shown = (s) => { const e = document.querySelector(s); return !!e && getComputedStyle(e).display !== "none"; };
  return { bottom: shown("nav.mobile-nav"), spacer: shown(".mobile-nav-spacer"), rail: shown("nav.nav-rail"),
           pad: getComputedStyle(document.body).paddingInlineStart };
});

async function run(width, height, label) {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  const phone = width < 640;

  await page.goto(`${BASE}/login`, { waitUntil: "networkidle" });
  let s = await bars(page);
  check(!s.bottom && !s.spacer && !s.rail && s.pad === "0px", `${label}: no bars on the login page (${JSON.stringify(s)})`);

  await page.fill("input[name=username]", "owner");
  await page.fill("input[name=password]", "secret-password-1");
  await page.getByRole("button", { name: "כניסה" }).click();
  await page.waitForURL(`${BASE}/`);
  await page.waitForLoadState("networkidle");
  s = await bars(page);
  check(phone ? s.bottom && !s.rail : s.rail && !s.bottom && s.pad === "84px", `${label}: the bar is there after signing in (${JSON.stringify(s)})`);

  // The login page shown at another address (what middleware.ts does for a signed-out person)
  // has the same mark: put it on this page and the bars must go, with no room kept for the rail.
  await page.evaluate(() => { const m = document.createElement("main"); m.setAttribute("data-no-nav", ""); document.body.appendChild(m); });
  s = await bars(page);
  check(!s.bottom && !s.spacer && !s.rail && s.pad === "0px", `${label}: a screen marked data-no-nav hides the bars at any address (${JSON.stringify(s)})`);

  await b.close();
}

await run(1440, 900, "1440");
await run(390, 844, "390");
if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("all passed");
