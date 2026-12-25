// A correction that was typed is never lost, whatever the network does: the page's saves fail, or
// their answer is lost on the way back, or the tab is closed in the middle of one.
// The page's text is kept here, as the engine keeps it (a save on an old revision gets 409).
//   node scripts/e2e/safe.test.mjs            (BASE defaults to http://127.0.0.1:3100)
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");

const BASE = process.env.BASE || "http://127.0.0.1:3100";
let failed = 0;
function check(ok, what) {
  console.log(`${ok ? "ok  " : "FAIL"} ${what}`);
  if (!ok) failed++;
}
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));

async function run(width, height, label) {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width, height } });
  ctx.setDefaultTimeout(12000);
  const errors = [];
  // How the network treats a save: "ok", "down" (never arrives), "unanswered" (arrives, its answer does not), "hangs".
  let net = "ok", delay = 0, store = null;
  await ctx.route(/\/api\/engine\/v1\/manuscripts\/demo\/pages\/1$/, async (route) => {
    const req = route.request();
    if (!store) {
      store = await (await route.fetch({ method: "GET", postData: undefined })).json();
      store.revision = 3; store.doubt = undefined;
      store.lines.forEach((l, i) => { l.text = `שורה ${i + 1}`; l.status = "pending"; });
    }
    if (req.method() !== "PUT") return route.fulfill({ json: store }).catch(() => {});
    if (net === "hangs") return wait(5000).then(() => route.abort().catch(() => {}));
    if (net === "down") return route.abort("internetdisconnected");
    const body = JSON.parse(req.postData());
    if (body.revision !== store.revision) return route.fulfill({ status: 409, json: { detail: { message: "page changed since you loaded it", revision: store.revision } } });
    store = { ...body, revision: body.revision + 1 };
    if (net === "unanswered") { net = "ok"; return route.abort("connectionreset"); }
    const revision = store.revision;
    await wait(delay);
    return route.fulfill({ json: { revision } }).catch(() => {});
  });
  const open = async () => {
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(`${BASE}/m/demo/p/1`);
    await page.locator("textarea").first().waitFor();
    return page;
  };
  const shown = (page, text) => page.evaluate((t) => document.body.innerText.includes(t) || [...document.querySelectorAll("textarea")].some((x) => x.value.includes(t)), text);
  const kept = (text) => store.lines.some((l) => l.text === text);
  // A tab that is killed: nothing of it runs any more, and it is not asked anything.
  const kill = async (page) => {
    const gone = page.waitForEvent("crash");
    (await ctx.newCDPSession(page)).send("Page.crash").catch(() => {});
    await gone;
    await page.close();
  };

  let page = await ctx.newPage();
  await page.goto(`${BASE}/login`);
  await page.fill("input[name=username]", "owner");
  await page.fill("input[name=password]", "secret-password-1");
  await page.getByRole("button", { name: "כניסה" }).click();
  await page.locator("#mslist").waitFor();
  await kill(page);

  page = await open();
  net = "down";
  await page.locator("textarea").first().fill("תוקן בלי רשת");
  await page.getByRole("alert").filter({ hasText: "השמירה נכשלה" }).waitFor();
  await page.locator("textarea").first().fill("תוקן בלי רשת, פעם שנייה");
  await wait(2500);
  await kill(page);
  net = "ok";
  page = await open();
  await wait(1500);
  check(kept("תוקן בלי רשת, פעם שנייה"), `${label}: typed with no network, the tab was closed: brought back and saved`);

  net = "unanswered";
  await page.locator("textarea").first().fill("התשובה אבדה");
  await wait(3500);
  check(kept("התשובה אבדה") && !(await shown(page, "נשמר בינתיים ממקום אחר")), `${label}: a save whose answer was lost is not taken for somebody else's`);
  await page.locator("textarea").first().fill("תוקן אחרי שהתשובה אבדה");
  await wait(2500);
  await kill(page);
  page = await open();
  await wait(1500);
  check(kept("תוקן אחרי שהתשובה אבדה"), `${label}: what was typed after it is saved too`);

  // Typed while the save before it is on its way; the phone moves to another app, and closes this one.
  delay = 1200;
  await page.locator("textarea").first().fill("שמירה ראשונה");
  await wait(1000);
  await page.locator("textarea").first().fill("הוקלד בזמן השמירה");
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { get: () => "hidden", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await wait(1100);
  await kill(page);
  delay = 0;
  page = await open();
  await wait(1500);
  check(kept("הוקלד בזמן השמירה"), `${label}: typed during a save, and the tab was closed: brought back and saved`);

  // Closed while a save that will not arrive is still on its way.
  net = "hangs";
  await page.locator("textarea").first().fill("נסגר באמצע השמירה");
  await wait(1200);
  await kill(page);
  net = "ok";
  page = await open();
  await wait(1500);
  check(kept("נסגר באמצע השמירה"), `${label}: the tab was closed in the middle of a save that did not arrive: brought back and saved`);

  // Really changed by somebody else: said so, and nothing of theirs is written over.
  store = { ...store, revision: store.revision + 5, lines: store.lines.map((l, i) => (i ? l : { ...l, text: "של מישהו אחר" })) };
  await page.locator("textarea").first().fill("שלי, באותו זמן");
  await wait(2500);
  check(kept("של מישהו אחר") && (await shown(page, "נשמר בינתיים ממקום אחר")), `${label}: a page saved from another place is not written over`);
  check(errors.length === 0, `${label}: no script errors ${errors.join(" | ")}`);
  await b.close();
}

await Promise.all([run(1440, 900, "1440"), run(390, 844, "390")]);
if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("safe: all passed");
