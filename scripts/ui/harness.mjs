// Shared setup for the UI checks: a throwaway server, a mock model and headless Chrome, fresh for every suite.

import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import http from "node:http";
import net from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { open } from "../cdp.mjs";

const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => res(p)); });
  s.on("error", rej);
});

const ROOT = new URL("../..", import.meta.url).pathname.replace(/^\/([A-Z]:)/, "$1");
export const PORT = await freePort();
const DEVTOOLS = await freePort();
const CHROMES = [process.env.CHROME, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium",
  "/usr/bin/chromium-browser", "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"].filter(Boolean);
const chrome = CHROMES.find((c) => existsSync(c));
if (!chrome) { console.error("No Chrome found. Set CHROME to its path."); process.exit(2); }

export const wait = (ms) => new Promise((r) => setTimeout(r, ms));
export async function until(fn, ms = 15000) {
  const end = Date.now() + ms;
  while (Date.now() < end) { try { if (await fn()) return true; } catch { /* wait */ } await wait(120); }
  return false;
}

// Local mock OpenAI-compatible server for deterministic multi-conversation streaming tests.
function startMockLLM() {
  const srv = http.createServer((req, res) => {
    if (req.url === "/v1/models") {
      res.writeHead(200, { "Content-Type": "application/json" });
      return res.end(JSON.stringify({ data: [{ id: "mock-model" }] }));
    }
    let raw = "";
    req.on("data", (d) => (raw += d));
    req.on("end", async () => {
      const body = JSON.parse(raw || "{}");
      const msgs = body.messages || [];
      const last = msgs[msgs.length - 1] || {};
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      const send = (obj) => res.write(`data: ${JSON.stringify(obj)}\n\n`);
      if (last.role === "tool") {
        send({ choices: [{ delta: { content: "Saved note.txt successfully." }, finish_reason: "stop" }] });
      } else if ((last.content || "").includes("list my to-dos")) {
        send({ choices: [{ delta: { tool_calls: [{ index: 0, id: "tc_todos", function: { name: "reminders_list_todos", arguments: "{}" } }] }, finish_reason: "tool_calls" }] });
      } else if ((last.content || "").includes("remind me at 5pm")) {
        send({ choices: [{ delta: { tool_calls: [{ index: 0, id: "tc_remind", function: { name: "reminders_add_todo", arguments: JSON.stringify({ when: "at 5pm" }) } }] }, finish_reason: "tool_calls" }] });
      } else if ((last.content || "").includes("text sam")) {
        send({ choices: [{ delta: { content: "Which Sam do you mean?\n- Sam Lee\n- **Sam Ortiz**" }, finish_reason: "stop" }] });
      } else if ((last.content || "").includes("write note.txt")) {
        send({ choices: [{ delta: { tool_calls: [{ index: 0, id: "tc1", function: { name: "files_write_file", arguments: JSON.stringify({ path: "note.txt", text: "from chrome" }) } }] }, finish_reason: "tool_calls" }] });
      } else if ((last.content || "").includes("focus the files panel")) {
        send({ choices: [{ delta: { tool_calls: [{ index: 0, id: "tc_focus", function: { name: "ui_focus_panel", arguments: JSON.stringify({ panel: "files" }) } }] }, finish_reason: "tool_calls" }] });
      } else if ((last.content || "").includes("maximize the files panel")) {
        send({ choices: [{ delta: { tool_calls: [{ index: 0, id: "tc_max", function: { name: "ui_maximize_panel", arguments: JSON.stringify({ panel: "files" }) } }] }, finish_reason: "tool_calls" }] });
      } else if ((last.content || "").includes("close all other panels except files")) {
        send({ choices: [{ delta: { tool_calls: [{ index: 0, id: "tc_only", function: { name: "ui_close_other_panels", arguments: JSON.stringify({ keep: "files" }) } }] }, finish_reason: "tool_calls" }] });
      } else {
        await wait(500);
        send({ choices: [{ delta: { content: "Hello from " } }] });
        await wait(150);
        send({ choices: [{ delta: { content: "conversation B." }, finish_reason: "stop" }] });
      }
      res.write("data: [DONE]\n\n");
      res.end();
    });
  });
  return new Promise((resolve) => srv.listen(0, "127.0.0.1", () => resolve({ srv, port: srv.address().port })));
}

export function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

export async function drag(page, x1, y1, x2, y2, steps = 10, modifiers = 0) {
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: x1, y: y1, modifiers });
  await page.send("Input.dispatchMouseEvent", { type: "mousePressed", x: x1, y: y1, button: "left", clickCount: 1, modifiers });
  for (let i = 1; i <= steps; i++) {
    const x = x1 + ((x2 - x1) * i) / steps;
    const y = y1 + ((y2 - y1) * i) / steps;
    await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y, button: "left", buttons: 1, modifiers });
    await wait(20);
  }
  await page.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: x2, y: y2, button: "left", clickCount: 1, modifiers });
  await wait(250);
}

// Runs one suite: body(page) throws on the first thing that is wrong.
// `server` runs a Python file from this folder in place of Atomic itself; it gets the port.
export async function suite(name, body, { server: script } = {}) {
  const home = mkdtempSync(join(tmpdir(), "atomic-ui-"));
  const profile = mkdtempSync(join(tmpdir(), "atomic-ui-chrome-"));
  const py = process.platform === "win32" ? join(ROOT, ".venv", "Scripts", "python.exe") : join(ROOT, ".venv", "bin", "python");
  const mock = await startMockLLM();
  const server = spawn(py, script ? [join(ROOT, "scripts", "ui", script), String(PORT)] : ["-m", "atomic", "--port", String(PORT), "--no-browser"], {
    env: { ...process.env, ATOMIC_HOME: home, ATOMIC_SECRETS: "file" }, cwd: ROOT, stdio: ["ignore", "pipe", "pipe"],
  });
  let serverLog = "";
  server.stdout.on("data", (d) => (serverLog += d));
  server.stderr.on("data", (d) => (serverLog += d));
  const browser = spawn(chrome, ["--headless=new", `--remote-debugging-port=${DEVTOOLS}`, `--user-data-dir=${profile}`, "--no-first-run", "--use-mock-keychain", "--mute-audio", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--window-size=1400,900", "about:blank"], { stdio: "ignore" });
  let failed = false;
  try {
    assert(await until(() => fetch(`http://127.0.0.1:${PORT}/api/state`).then((r) => r.ok)), `server did not start:\n${serverLog}`);
    assert(await until(() => fetch(`http://127.0.0.1:${DEVTOOLS}/json/version`).then((r) => r.ok)), "Chrome did not start");

    // Point default model to local mock OpenAI server.
    const putRes = await fetch(`http://127.0.0.1:${PORT}/api/settings`, {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        models: {
          default: "mock",
          saved: { mock: { provider: "openai", model: "mock-model", endpoint: `http://127.0.0.1:${mock.port}/v1`, profile: "small" } },
        },
      }),
    });
    assert(putRes.ok, "failed to configure mock model");

    const page = await open(`http://127.0.0.1:${PORT}/`, DEVTOOLS);
    assert(await until(() => page.ev("!!document.querySelector('.chat-input')")), "chat did not render");
    assert(await until(() => page.ev("!!window.atomic?.state.connected")), "SSE did not connect");
    await body(page);
    assert(page.errors.length === 0, `console errors: ${page.errors.join("; ")}`);
    page.close();
  } catch (e) {
    console.error(`FAIL ${name}: ${e.message}`);
    failed = true;
  } finally {
    browser.kill();
    server.kill();
    mock.srv.close();
    await wait(300);
    rmSync(home, { recursive: true, force: true });
    rmSync(profile, { recursive: true, force: true });
  }
  process.exit(failed ? 1 : 0);
}
