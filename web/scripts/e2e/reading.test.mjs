// Which model reads a manuscript (the owner, 24.12.2026): when the first pages look like a writer who
// has a calibrated model, the site offers it and nothing happens until a person answers; any model
// can be picked by hand, also for a new manuscript; "improve the model" says what it starts from.
// Against the mock engine, at 1440 and 390, with screenshots.
//   node scripts/e2e/reading.test.mjs [out]
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
const { chromium } = createRequire(import.meta.url)("playwright");

const BASE = process.env.BASE || "http://127.0.0.1:3100";
const MOCK = process.env.MAATIK_ENGINE_URL || "http://127.0.0.1:8765";
const out = process.argv[2] || "models-shots";
mkdirSync(out, { recursive: true });
let failed = 0;
const check = (ok, what) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}`); if (!ok) failed++; };
const noSideScroll = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
const mock = async (path) => (await fetch(`${MOCK}${path}`, { headers: { Authorization: "Bearer mock" } })).json();
const flat = (s) => s.replace(/\s+/g, " ");

async function run(width, height) {
  const b = await chromium.launch();
  const page = await (await b.newContext({ viewport: { width, height }, locale: "he-IL" })).newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(`${BASE}/login`);
  await page.fill("input[name=username]", "owner");
  await page.fill("input[name=password]", "secret-password-1");
  await page.getByRole("button", { name: "כניסה" }).click();
  await page.waitForURL(`${BASE}/`);
  const offer = page.getByTestId("writer-offer");
  /** A button of the manuscript's row of actions; on a phone they are under ⋮. */
  const action = async (name) => {
    let btn = page.getByRole("button", { name, exact: true }).filter({ visible: true });
    if (await btn.count() === 0) {
      await page.getByRole("button", { name: "פעולות" }).click();
      btn = page.getByRole("button", { name, exact: true }).filter({ visible: true });
    }
    await btn.first().click();
  };

  // No known writer: no offer.
  await mock("/mock/offer/0");
  await page.goto(`${BASE}/m/demo`, { waitUntil: "networkidle" });
  await page.waitForTimeout(1500);
  check(await offer.count() === 0, `${width}: no offer when the hand is not known`);

  // Known: the offer, with what it will do and cost. No: nothing is read.
  await mock("/mock/offer/1");
  await page.reload({ waitUntil: "networkidle" });
  await offer.waitFor({ timeout: 8000 });
  const text = flat(await offer.innerText());
  check(text.includes("נראה כמו הכתב של ר' רפאל אבן צור") && text.includes("לקרוא עם המודל שלו?"), `${width}: the offer names the writer (${text.slice(0, 80)})`);
  check(text.includes("3 עמודים") && text.includes("0.01$") && text.includes("שכבר הגהת לא ישתנו"), `${width}: it says how many pages, the cost, and what stays`);
  check((await mock("/mock/reading-puts")).length === 0, `${width}: nothing is asked before an answer`);
  check(await noSideScroll(page), `${width}: no sideways scroll with the offer`);
  await page.screenshot({ path: `${out}/reading-offer-${width}.png` });
  await offer.getByRole("button", { name: /^לא/ }).click();
  await offer.waitFor({ state: "detached" });
  check(JSON.stringify(await mock("/mock/reading-puts")) === JSON.stringify([{ decline: "ר' רפאל אבן צור" }]), `${width}: "no" only keeps the answer`);

  // Only similar: it says so.
  await mock("/mock/offer/2");
  await page.reload({ waitUntil: "networkidle" });
  await offer.waitFor({ timeout: 8000 });
  const similar = flat(await offer.innerText());
  check(similar.includes("הכתב דומה לזה של") && similar.includes("לא זיהוי ודאי"), `${width}: a weaker likeness is said as one`);
  await page.screenshot({ path: `${out}/reading-similar-${width}.png` });

  // Yes.
  await mock("/mock/offer/1");
  await page.reload({ waitUntil: "networkidle" });
  await offer.getByRole("button", { name: /^כן/ }).click();
  await page.getByText("3 עמודים נקראים עכשיו מחדש").waitFor();
  const yes = await mock("/mock/reading-puts");
  check(yes.length === 1 && yes[0].choice === "ms:cal" && yes[0].reread === true, `${width}: "yes" picks the model and reads again (${JSON.stringify(yes)})`);
  if (width > 640) {
    await page.getByText("קורא: המודל של ר' רפאל אבן צור (v1)").waitFor({ timeout: 8000 });
    check(true, `${width}: the page's title says which model reads now`);
  }
  await page.screenshot({ path: `${out}/reading-accepted-${width}.png` });

  // "Improve the model" starts from the writer's model.
  await page.reload({ waitUntil: "networkidle" });
  await action("שפר את המודל");
  const starts = page.getByTestId("starts-from-writer");
  await starts.waitFor({ timeout: 10000 });
  check(flat(await starts.innerText()).includes("האימון יתחיל מהמודל של ר' רפאל אבן צור (v1)"), `${width}: the training window says it starts from the writer's model`);
  await page.screenshot({ path: `${out}/reading-training-${width}.png` });

  // By hand, from the list.
  await page.goto(`${BASE}/m/demo`, { waitUntil: "networkidle" });
  await action("מודל הקריאה");
  const form = page.getByTestId("reading-model");
  await form.waitFor({ timeout: 10000 });
  check(await form.locator('input[value="ms:cal"]').isChecked(), `${width}: the list opens on the model that was picked`);
  check(await form.locator('input[value="ms:prv"]').isDisabled(), `${width}: a manuscript with no permission cannot lend its model`);
  await form.locator('input[value="ms:bir"]').check();
  check(flat(await form.innerText()).includes("לקרוא מחדש עכשיו 3 עמודים"), `${width}: it offers to read again, with the cost`);
  check(await noSideScroll(page), `${width}: no sideways scroll, the list`);
  await page.screenshot({ path: `${out}/reading-list-${width}.png` });
  await form.getByRole("checkbox").uncheck();
  await form.getByRole("button", { name: "שמור", exact: true }).click();
  await form.waitFor({ state: "detached" });
  const last = (await mock("/mock/reading-puts")).at(-1);
  check(last.choice === "ms:bir" && last.reread === false, `${width}: picked without reading again (${JSON.stringify(last)})`);

  // While pages are uploaded: the offer comes up on the same screen.
  await mock("/mock/offer/1");
  await page.goto(`${BASE}/m/demo/capture`, { waitUntil: "networkidle" });
  check(await offer.count() === 0, `${width}: no offer before a page was read`);
  const jpeg = Buffer.from(await (await fetch(`${MOCK}/v1/manuscripts/demo/pages/1/thumb`)).arrayBuffer());
  await page.locator("input[data-ready-files]").setInputFiles({ name: "1.jpg", mimeType: "image/jpeg", buffer: jpeg });
  await offer.waitFor({ timeout: 30000 });
  check(true, `${width}: the offer comes up while adding pages`);
  await page.screenshot({ path: `${out}/reading-capture-${width}.png` });

  // A new manuscript, with the writer known from the start.
  await page.goto(`${BASE}/?new=1`, { waitUntil: "networkidle" });
  const pick = page.locator("select[name=reading_model]");
  await pick.locator('option[value="ms:cal"]').waitFor({ state: "attached", timeout: 8000 });
  check(await pick.locator('option[value="ms:prv"]').count() === 0, `${width}: the new manuscript form has only models that may be used`);
  await page.fill("input[name=name]", "כתב יד שני");
  await pick.selectOption("ms:cal");
  check(await noSideScroll(page), `${width}: no sideways scroll, new manuscript`);
  await page.screenshot({ path: `${out}/reading-new-${width}.png` });
  const sent = page.waitForRequest((r) => r.url().endsWith("/v1/manuscripts") && r.method() === "POST");
  await page.getByRole("button", { name: "צור ועבור לצילום" }).click();
  check(JSON.parse((await sent).postData()).reading_model === "ms:cal", `${width}: the new manuscript is made with that model`);

  await mock("/mock/offer/0");
  check(errors.length === 0, `${width}: no errors in the page${errors.length ? ": " + errors.join(" | ") : ""}`);
  await b.close();
}

await run(1440, 900);
await run(390, 844);
if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("all passed");
