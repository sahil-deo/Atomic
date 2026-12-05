// Smoke check: starts a throwaway server, opens the UI in headless Chrome, opens every panel, fails on console errors.
// Usage: node scripts/smoke.mjs   (set CHROME to the browser binary if it is not found)

import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { open } from "./cdp.mjs";

const ROOT = new URL("..", import.meta.url).pathname.replace(/^\/([A-Z]:)/, "$1");
const PORT = 5181 + Math.floor(Math.random() * 400);
const DEVTOOLS = PORT + 1000;
const CHROMES = [process.env.CHROME, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium",
  "/usr/bin/chromium-browser", "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"].filter(Boolean);
const chrome = CHROMES.find((c) => existsSync(c));
if (!chrome) { console.error("No Chrome found. Set CHROME to its path."); process.exit(2); }

const home = mkdtempSync(join(tmpdir(), "atomic-smoke-"));
const py = process.platform === "win32" ? join(ROOT, ".venv", "Scripts", "python.exe") : join(ROOT, ".venv", "bin", "python");
const server = spawn(py, ["-m", "atomic", "--port", String(PORT), "--no-browser"], { env: { ...process.env, ATOMIC_HOME: home, ATOMIC_SECRETS: "file" }, cwd: ROOT, stdio: ["ignore", "pipe", "pipe"] });
let serverLog = "";
server.stdout.on("data", (d) => (serverLog += d));
server.stderr.on("data", (d) => (serverLog += d));
const profile = mkdtempSync(join(tmpdir(), "atomic-chrome-"));
const browser = spawn(chrome, ["--headless=new", `--remote-debugging-port=${DEVTOOLS}`, `--user-data-dir=${profile}`, "--no-first-run", "--use-mock-keychain", "--window-size=1400,900", "about:blank"], { stdio: "ignore" });

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms = 15000) {
  const end = Date.now() + ms;
  while (Date.now() < end) { try { if (await fn()) return true; } catch { /* not yet */ } await wait(200); }
  return false;
}

let failed = false;
function fail(msg) { console.log(`FAIL ${msg}`); failed = true; }

try {
  if (!(await until(() => fetch(`http://127.0.0.1:${PORT}/api/state`).then((r) => r.ok)))) throw new Error(`server did not start:\n${serverLog}`);
  if (!(await until(() => fetch(`http://127.0.0.1:${DEVTOOLS}/json/version`).then((r) => r.ok)))) throw new Error("Chrome did not start");
  const page = await open(`http://127.0.0.1:${PORT}/`, DEVTOOLS);
  if (!(await until(() => page.ev("!!document.querySelector('.chat-input')")))) fail("the chat did not render");
  if (!(await until(() => page.ev("!!window.atomic?.state.connected")))) fail("the live event stream did not connect");
  const state = await (await fetch(`http://127.0.0.1:${PORT}/api/state`)).json();
  for (const [app, name] of Object.entries(state.panels)) {
    if (app === "chat") continue;
    const r = await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ op: "open", args: { app, where: "right" } }) });
    if (!r.ok) { fail(`${name}: could not open (${(await r.json()).error})`); continue; }
    const ok = await until(() => page.ev(`!!document.querySelector('.panel-${app} .panel-body') && document.querySelector('.panel-${app} .panel-body').childElementCount > 0`), 8000);
    await wait(700);
    const err = await page.ev(`document.querySelector('.panel-${app} .panel-error')?.textContent || ""`);
    if (!ok) fail(`${name}: panel did not render`);
    else if (err) fail(`${name}: ${err}`);
    else console.log(`ok   ${name}`);
    await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ op: "close", args: { panel: app } }) });
    await wait(200);
  }
  // The command bar opens and closes.
  await page.ev("void window.atomic.commands.run('bar.open'), true");
  if (!(await until(() => page.ev("!!document.querySelector('.bar-input')"), 3000))) fail("the command bar did not open");
  await page.key("Escape");
  await wait(300);
  // An app tool refusing (no account signed in, 400/403) is shown in its panel; that is not a page error. Server errors (5xx) still fail.
  const expected = (e) => /status of 40[0-9] .*\/api\/apps\/[^/]+\/call\//.test(e);
  for (const e of page.errors) if (!expected(e)) fail(`console: ${e}`);
  page.close();
} catch (e) {
  fail(e.message);
} finally {
  browser.kill();
  server.kill();
  await wait(300);
  rmSync(home, { recursive: true, force: true });
  rmSync(profile, { recursive: true, force: true });
}
console.log(failed ? "smoke check FAILED" : "smoke check passed");
process.exit(failed ? 1 : 0);
