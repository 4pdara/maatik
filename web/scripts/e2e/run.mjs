// Runs the browser tests (*.test.mjs in this folder), several at a time. Each gets a mock engine and a
// site of its own, on its own ports, so no test sees what another one saved. A new test file is picked
// up by itself. Needs a built site (npx next build) and Python with Pillow and rapidfuzz.
//   node scripts/e2e/run.mjs                 all of them
//   node scripts/e2e/run.mjs editor narrow   only these
// JOBS: how many at a time. SHOTS_DIR: where the tests that take screenshots put them. PYTHON: which Python.
import { spawn } from "node:child_process";
import { mkdirSync, readdirSync } from "node:fs";
import { createServer } from "node:net";
import { availableParallelism } from "node:os";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url)), web = resolve(here, "../..");
const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
const jobs = Number(process.env.JOBS) || Math.min(5, availableParallelism() + 1);
const shots = process.env.SHOTS_DIR && resolve(process.env.SHOTS_DIR);
if (shots) mkdirSync(shots, { recursive: true });
const LIMIT_MS = 5 * 60_000;

// What a test needs besides an engine and a site.
const PASSWORD = { MAATIK_REQUIRE_PASSWORD: "1" };  // as the real site: every screen asks for a login
const NEEDS = {
  stats: { engine: { MOCK_BUSY: "1" }, site: PASSWORD },  // the statistics after a month of work
  kept: { site: PASSWORD },
  icons: { site: PASSWORD },
  models: { args: shots }, frames: { args: shots }, reading: { args: shots },
  sort: { test: shots && { SHOTS: shots } },
};
// The longest first, so that none of them is left alone at the end.
const LONG = ["kept", "instant", "reading", "editor", "loading", "stay", "tabs", "narrow"];

const all = readdirSync(here).filter((f) => f.endsWith(".test.mjs")).map((f) => f.slice(0, -".test.mjs".length));
const asked = process.argv.slice(2);
const unknown = asked.filter((n) => !all.includes(n));
if (unknown.length) { console.error(`no such test: ${unknown.join(", ")}`); process.exit(2); }
const rank = (n) => (LONG.includes(n) ? LONG.indexOf(n) : LONG.length);
const queue = (asked.length ? asked : all).sort((a, b) => rank(a) - rank(b));

const running = new Set();
function start(cmd, args, env) {
  const child = spawn(cmd, args, { cwd: web, env: { ...process.env, ...env }, stdio: ["ignore", "pipe", "pipe"] });
  child.log = "";
  for (const s of [child.stdout, child.stderr]) s.on("data", (d) => { child.log += d; });
  child.ended = new Promise((ok) => {
    child.on("error", (e) => { child.log += e.message; ok(1); });
    child.on("exit", (code) => ok(code ?? 1));
  }).finally(() => running.delete(child));
  running.add(child);
  return child;
}
const given = new Set();
async function freePort() {
  const port = await new Promise((ok, no) => {
    const s = createServer().once("error", no).listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => ok(port)); });
  });
  if (given.has(port)) return freePort();
  given.add(port);
  return port;
}
async function answers(url, child) {
  for (let i = 0; i < 300 && child.exitCode === null; i++) {
    if (await fetch(url, { signal: AbortSignal.timeout(5000) }).then(() => true, () => false)) return;
    await new Promise((ok) => setTimeout(ok, 200));
  }
  throw new Error(`did not start: ${url}`);
}

async function run(name) {
  const t0 = Date.now(), need = NEEDS[name] ?? {};
  const [enginePort, sitePort] = [await freePort(), await freePort()];
  const MOCK = `http://127.0.0.1:${enginePort}`, BASE = `http://127.0.0.1:${sitePort}`;
  const engine = start(python, ["scripts/e2e/mock_engine.py"], { MOCK_SUSPECT: "off", MOCK_PORT: String(enginePort), PYTHONUTF8: "1", ...need.engine });
  const site = start(process.execPath, ["node_modules/next/dist/bin/next", "start", "-p", String(sitePort)],
    { MAATIK_API_TOKEN: "mock", MAATIK_WEB_PASSWORD: "mock-session-secret", NEXT_TELEMETRY_DISABLED: "1", ...need.site, MAATIK_ENGINE_URL: MOCK });
  let ok = false, said = "";
  try {
    await Promise.all([answers(`${MOCK}/mock/asked`, engine), answers(`${BASE}/login`, site)]);
    const test = start(process.execPath, [`scripts/e2e/${name}.test.mjs`, ...(need.args ? [need.args] : [])], { BASE, MOCK, MAATIK_ENGINE_URL: MOCK, ...need.test });
    const timer = setTimeout(() => { test.log += `\nstopped after ${LIMIT_MS / 60_000} minutes`; test.kill("SIGKILL"); }, LIMIT_MS);
    ok = (await test.ended) === 0;
    clearTimeout(timer);
    said = test.log;
  } catch (e) { said = e.message; }
  engine.kill(); site.kill();
  await Promise.all([engine.ended, site.ended]);
  const checks = said.split("\n").filter((l) => l.startsWith("ok ")).length;
  console.log(`${ok ? "ok  " : "FAIL"}  ${name}: ${checks} checks, ${Math.round((Date.now() - t0) / 1000)} s`);
  if (!ok) {
    const tail = (log) => log.trim().split("\n").slice(-15).join("\n");
    console.log(`${said.trim()}\n--- the site\n${tail(site.log)}\n--- the engine\n${tail(engine.log)}\n`);
  }
  return ok || name;
}

for (const sig of ["SIGINT", "SIGTERM"]) process.on(sig, () => { for (const c of running) c.kill("SIGKILL"); process.exit(1); });
const results = [];
await Promise.all(Array.from({ length: jobs }, async () => { while (queue.length) results.push(await run(queue.shift())); }));
const failed = results.filter((r) => r !== true);
console.log(failed.length ? `e2e: failed: ${failed.join(", ")}` : `e2e: all ${results.length} passed`);
process.exit(failed.length ? 1 : 0);
