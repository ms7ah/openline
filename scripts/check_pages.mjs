/**
 * Open the built static site in Chromium and check it, served from a sub-path
 * like GitHub Pages does. Every example and a comparison must give the same
 * numbers in the browser as in native Python, and no request may leave the site.
 *
 *     node scripts/check_pages.mjs [screenshot.png]     (needs playwright and python)
 */
import { execFileSync } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { dirname, extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");
const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const DIST = join(ROOT, "web", "dist-pages");
const TYPES = {
  ".html": "text/html",
  ".js": "text/javascript",
  ".mjs": "text/javascript",
  ".css": "text/css",
  ".json": "application/json",
  ".wasm": "application/wasm",
};
const PYTHON = process.env.PYTHON ?? "python";

function fail(message) {
  console.error(`FAIL ${message}`);
  process.exit(1);
}

/** Largest relative difference between two JSON values of the same shape. */
function difference(a, b, path = "") {
  if (typeof a === "number" && typeof b === "number") {
    return Math.abs(a - b) / Math.max(1e-9, Math.abs(a), Math.abs(b));
  }
  if (a && b && typeof a === "object" && typeof b === "object") {
    const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
    let worst = 0;
    for (const k of keys) worst = Math.max(worst, difference(a[k], b[k], `${path}.${k}`));
    return worst;
  }
  if (a !== b) fail(`${path}: browser ${JSON.stringify(a)}, native ${JSON.stringify(b)}`);
  return 0;
}

const server = createServer((req, res) => {
  const path = normalize(decodeURIComponent(new URL(req.url, "http://x").pathname));
  const file = path === "/openline/" ? "index.html" : path.replace(/^\/openline\//, "");
  try {
    const data = readFileSync(join(DIST, file));
    res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" }).end(data);
  } catch {
    res.writeHead(404).end();
  }
}).listen(0, "127.0.0.1");
await new Promise((r) => server.once("listening", r));
const site = `http://127.0.0.1:${server.address().port}/openline/`;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 1300 }, deviceScaleFactor: 2 });
const problems = [];
page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
page.on("console", (m) => m.type() === "error" && problems.push(`console: ${m.text()}`));
page.on("response", (r) => r.status() >= 400 && problems.push(`${r.status()} ${r.url()}`));
page.on("request", (r) => {
  if (!/^(data|blob):/.test(r.url()) && !r.url().startsWith(site)) problems.push(`request left the site: ${r.url()}`);
});

// 1. a first visit runs the example, then a what-if from the bottleneck tile
let t = Date.now();
await page.goto(site);
try {
  await page.getByRole("button", { name: "+1 machine" }).click({ timeout: 60_000 });
} catch {
  fail(["no result on the first visit", ...problems, await page.locator("body").innerText()].join("\n"));
}
console.log(`first result after ${((Date.now() - t) / 1000).toFixed(1)} s`);
t = Date.now();
await page.getByText("paired replications each").waitFor({ timeout: 60_000 });
console.log(`comparison after ${((Date.now() - t) / 1000).toFixed(1)} s`);
if (process.argv[2]) await page.screenshot({ path: process.argv[2], fullPage: true });

// 2. the same numbers as native Python
const own = readdirSync(join(DIST, "engine")).find((d) => !d.startsWith("pyodide-"));
const runtime = readdirSync(join(DIST, "engine")).find((d) => d.startsWith("pyodide-"));
const wheels = readdirSync(join(DIST, "engine", own)).filter((f) => f.endsWith(".whl"));
const worker = readdirSync(join(DIST, "assets")).find((f) => f.startsWith("engine.worker"));
const examples = JSON.parse(readFileSync(join(DIST, "engine", own, "examples.json"), "utf8"));
const jobs = examples.map((e) => ({ name: e.id, action: "simulate", body: JSON.stringify(e.line) }));
const line = examples.find((e) => e.id === "shifts_breakdowns_scrap").line;
const changed = structuredClone(line);
changed.stations[1].machines = (changed.stations[1].machines ?? 1) + 1;
jobs.push({
  name: "compare",
  action: "compare",
  body: JSON.stringify({ scenarios: [{ name: "a", line }, { name: "b", line: changed }] }),
});

const inBrowser = await page.evaluate(
  async ({ site, worker, boot, jobs }) => {
    const w = new Worker(`${site}assets/${worker}`, { type: "module" });
    const reply = (m) =>
      new Promise((resolve, reject) => {
        w.onmessage = (e) => resolve(e.data);
        w.onerror = (e) => reject(new Error(e.message));
        w.postMessage(m);
      });
    const ready = await reply({ type: "boot", ...boot });
    if (ready.type !== "ready") throw new Error(ready.message);
    const out = [];
    for (const [id, j] of jobs.entries()) out.push(await reply({ type: "run", id, points: 50, ...j }));
    w.terminate();
    return out;
  },
  {
    site,
    worker,
    jobs,
    boot: {
      runtime: `${site}engine/${runtime}/`,
      packages: ["numpy", "pydantic"],
      wheels: wheels.map((f) => `${site}engine/${own}/${f}`),
    },
  },
);
const native = JSON.parse(
  execFileSync(
    PYTHON,
    [
      "-c",
      "import json, sys; from openline.browser import call\n" +
        "print(json.dumps([call(j['action'], j['body'], 50) for j in json.load(sys.stdin)]))",
    ],
    { input: JSON.stringify(jobs), maxBuffer: 1 << 28 },
  ).toString(),
);
for (const [i, job] of jobs.entries()) {
  const got = inBrowser[i];
  if (got.status !== 200) fail(`${job.name}: ${got.status ?? got.type} ${got.text ?? got.message}`);
  const a = JSON.parse(got.text);
  const b = JSON.parse(native[i][1]);
  const times = `${a.elapsed_s} s in the browser, ${b.elapsed_s} s native`;
  delete a.elapsed_s;
  delete b.elapsed_s;
  const d = difference(a, b);
  if (d > 1e-9) fail(`${job.name}: results differ from native Python by ${d}`);
  console.log(`${job.name}: same results as native Python (largest relative difference ${d.toExponential(1)}; ${times})`);
}

if (problems.length) fail(problems.join("\n"));
console.log("OK");
await browser.close();
server.close();
