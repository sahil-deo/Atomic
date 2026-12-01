// End-to-end headless Chrome verification for concurrent runs + replay, layout drag/drop/tabs/floating, and settings UI.
// Usage: node scripts/verify_ui.mjs

import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import http from "node:http";
import net from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { open } from "./cdp.mjs";

const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => res(p)); });
  s.on("error", rej);
});

const ROOT = new URL("..", import.meta.url).pathname.replace(/^\/([A-Z]:)/, "$1");
const PORT = await freePort();
const DEVTOOLS = await freePort();
const CHROMES = [process.env.CHROME, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium",
  "/usr/bin/chromium-browser", "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"].filter(Boolean);
const chrome = CHROMES.find((c) => existsSync(c));
if (!chrome) { console.error("No Chrome found. Set CHROME to its path."); process.exit(2); }

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms = 15000) {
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
      } else if ((last.content || "").includes("write note.txt")) {
        send({ choices: [{ delta: { tool_calls: [{ index: 0, id: "tc1", function: { name: "files_write_file", arguments: JSON.stringify({ path: "note.txt", text: "from chrome" }) } }] }, finish_reason: "tool_calls" }] });
      } else if ((last.content || "").includes("agent focus files")) {
        send({ choices: [{ delta: { tool_calls: [{ index: 0, id: "tc_focus", function: { name: "ui_focus_panel", arguments: JSON.stringify({ panel: "files" }) } }] }, finish_reason: "tool_calls" }] });
      } else if ((last.content || "").includes("agent maximize files")) {
        send({ choices: [{ delta: { tool_calls: [{ index: 0, id: "tc_max", function: { name: "ui_maximize_panel", arguments: JSON.stringify({ panel: "files" }) } }] }, finish_reason: "tool_calls" }] });
      } else if ((last.content || "").includes("agent close all other panels except files")) {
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

const home = mkdtempSync(join(tmpdir(), "atomic-ui-"));
const profile = mkdtempSync(join(tmpdir(), "atomic-ui-chrome-"));
const py = process.platform === "win32" ? join(ROOT, ".venv", "Scripts", "python.exe") : join(ROOT, ".venv", "bin", "python");
const mock = await startMockLLM();
const server = spawn(py, ["-m", "atomic", "--port", String(PORT), "--no-browser"], {
  env: { ...process.env, ATOMIC_HOME: home, ATOMIC_SECRETS: "file" }, cwd: ROOT, stdio: ["ignore", "pipe", "pipe"],
});
let serverLog = "";
server.stdout.on("data", (d) => (serverLog += d));
server.stderr.on("data", (d) => (serverLog += d));
const browser = spawn(chrome, ["--headless=new", `--remote-debugging-port=${DEVTOOLS}`, `--user-data-dir=${profile}`, "--no-first-run", "--window-size=1400,900", "about:blank"], { stdio: "ignore" });

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

async function drag(page, x1, y1, x2, y2, steps = 10, modifiers = 0) {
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

  // 1. Concurrent conversations + replay on switching back.
  await page.ev("window.atomic.emit('ask', 'write note.txt'); true");
  assert(await until(() => page.ev("!!document.querySelector('.card.waiting')"), 8000), "approval card did not appear in Conv A");
  const convA = await page.ev("window.atomic.state.conversation");

  await page.ev("window.atomic.commands.run('chat.new'); true");
  await wait(150);
  await page.ev("window.atomic.emit('ask', 'say hello in B'); true");
  // While Conv B is running (mock waits 500ms), verify Conv A shows approve badge in sidebar and Conv B has a running status.
  assert(await until(() => page.ev("document.querySelectorAll('.conv-list li').length === 2"), 5000), "two conversations not listed");
  assert(await page.ev("!!document.querySelector('.conv-list .badge.wait')"), "waiting approval badge missing for Conv A");
  assert(await until(() => page.ev("(document.querySelector('.chat-list')?.textContent || '').includes('Hello from conversation B.')"), 8000), "Conv B did not complete");

  // Switch back to Conv A and verify replay shows the waiting approval card!
  await page.ev(`window.atomic.emit('open-conversation', ${JSON.stringify(convA)}); true`);
  assert(await until(() => page.ev("!!document.querySelector('.card.waiting')"), 5000), "approval card was not replayed when switching back to Conv A");
  await page.ev("document.querySelector('.card.waiting .primary').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.chat-list')?.textContent || '').includes('Saved note.txt successfully.')"), 8000), "Conv A did not finish after approval");
  console.log("ok   Concurrent conversations + replay on switch back");

  // 2. Owner layout changes: resize gutter, drag to tab, switch tabs, drag to float, drag floating position, drag floating back to dock.
  for (const app of ["files", "reminders"]) {
    await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app, where: "right" } }),
    });
  }
  assert(await until(() => page.ev("!!document.querySelector('.panel-files .panel-head') && !!document.querySelector('.panel-reminders .panel-head')"), 6000), "panels did not open");

  // Drag gutter to resize.
  const gBox = await page.ev("(() => { const r = document.querySelector('.gutter-row').getBoundingClientRect(); return { x: r.left + r.width/2, y: r.top + r.height/2 }; })()");
  await drag(page, gBox.x, gBox.y, gBox.x - 90, gBox.y);
  const sizesAfterResize = await page.ev("window.atomic.state.layout.root.sizes");
  assert(Math.abs(sizesAfterResize[0] - 0.5) > 0.03, `gutter drag did not update split sizes: ${JSON.stringify(sizesAfterResize)}`);

  // Drag reminders panel-head to center of files panel -> tabs!
  const dragTabCoords = await page.ev(`(() => {
    const src = document.querySelector('.panel-reminders .panel-head').getBoundingClientRect();
    const dst = document.querySelector('.panel-files').getBoundingClientRect();
    return { sx: src.left + 40, sy: src.top + src.height/2, dx: dst.left + dst.width/2, dy: dst.top + dst.height/2 };
  })()`);
  await drag(page, dragTabCoords.sx, dragTabCoords.sy, dragTabCoords.dx, dragTabCoords.dy);
  assert(await until(() => page.ev("document.querySelectorAll('.tabbar .tab').length === 2"), 5000), "dragging onto center did not create tab group");

  // Click files tab to switch active tab.
  await page.ev("[...document.querySelectorAll('.tabbar .tab')].find((b) => b.textContent === 'Files').click(); true");
  assert(await until(() => page.ev("[...document.querySelectorAll('.tabbar .tab')].find((b) => b.textContent === 'Files').classList.contains('active')"), 4000), "tab click did not activate Files");

  // Drag reminders tab to drop-float pill!
  const tabEl = await page.ev("(() => { const b = [...document.querySelectorAll('.tabbar .tab')].find((x) => x.textContent === 'Reminders').getBoundingClientRect(); const w = document.querySelector('.workspace').getBoundingClientRect(); return { sx: b.left + b.width/2, sy: b.top + b.height/2, wx: w.left + w.width/2, wy: w.top + 22 }; })()");
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: tabEl.sx, y: tabEl.sy });
  await page.send("Input.dispatchMouseEvent", { type: "mousePressed", x: tabEl.sx, y: tabEl.sy, button: "left", clickCount: 1 });
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: tabEl.sx, y: tabEl.sy + 18, button: "left", buttons: 1 });
  await wait(80);
  const floatPill = await page.ev("(() => { const r = document.querySelector('.drop-float')?.getBoundingClientRect(); return r ? { x: r.left + r.width/2, y: r.top + r.height/2 } : null; })()");
  assert(floatPill, "drop-float pill did not appear while dragging");
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: floatPill.x, y: floatPill.y, button: "left", buttons: 1 });
  await wait(60);
  await page.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: floatPill.x, y: floatPill.y, button: "left", clickCount: 1 });
  assert(await until(() => page.ev("window.atomic.state.layout.floating.length === 1"), 5000), "dragging tab to float pill did not float panel");

  // Drag floating panel to new position (persists float_pos) and then dock it to left of files.
  const fCoords = await page.ev("(() => { const r = document.querySelector('.floating .panel-head').getBoundingClientRect(); return { x: r.left + 40, y: r.top + r.height/2 }; })()");
  await drag(page, fCoords.x, fCoords.y, fCoords.x + 60, fCoords.y + 40);
  assert(await until(() => page.ev("window.atomic.state.layout.floating[0]?.x !== 80"), 4000), "floating drag position did not persist");

  const dockCoords = await page.ev(`(() => {
    const src = document.querySelector('.floating .panel-head').getBoundingClientRect();
    const dst = document.querySelector('.panel-files').getBoundingClientRect();
    return { sx: src.left + 40, sy: src.top + src.height/2, dx: dst.left + 12, dy: dst.top + dst.height/2 };
  })()`);
  await drag(page, dockCoords.sx, dockCoords.sy, dockCoords.dx, dockCoords.dy, 10, 8);
  assert(await until(() => page.ev("window.atomic.state.layout.floating.length === 0"), 5000), "Shift+dragging floating panel onto left edge did not dock it");
  console.log("ok   Layout drag resize, drag-to-tab, tab switch, drag-to-float, float move, drag-to-dock");

  // 2b. Panel header split/max/close buttons stay hidden until hovering panel top bar, then reveal cleanly and open app popup.
  await page.ev("window.atomic.commands.run('layout.reset'); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-files') && !document.querySelector('.panel-reminders')"), 4000), "layout.reset did not reset");
  await wait(280);
  assert(await page.ev("getComputedStyle(document.querySelector('.panel-chat .chat-header .split-right-btn')).opacity === '0'"), "Chat top bar split button should be hidden before hover");
  const chatHdrBox = await page.ev("(() => { const r = document.querySelector('.panel-chat .chat-header').getBoundingClientRect(); return { x: r.left + r.width/2, y: r.top + r.height/2 }; })()");
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: chatHdrBox.x, y: chatHdrBox.y });
  assert(await until(() => page.ev("parseFloat(getComputedStyle(document.querySelector('.panel-chat .chat-header .split-right-btn')).opacity) > 0.9"), 1500), "Hovering Chat top bar did not reveal split buttons");

  await page.ev("document.querySelector('.panel-chat .chat-header .split-right-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.bar-list')"), 4000), "Horizontal split button did not open app popup");
  await page.ev("[...document.querySelectorAll('.bar-list li')].find((li) => li.textContent === 'Files').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); true");
  assert(await until(() => page.ev("window.atomic.state.layout.root.dir === 'row' && window.atomic.state.layout.root.children.some((c) => c.app === 'files')"), 4000), "Horizontal split did not open Files to the right");
  await wait(280);
  assert(await page.ev("getComputedStyle(document.querySelector('.panel-files .panel-close-btn')).opacity === '0'"), "Files top bar controls should be hidden before hover");
  const filesHdrBox = await page.ev("(() => { const r = document.querySelector('.panel-files .panel-head').getBoundingClientRect(); return { x: r.left + r.width/2, y: r.top + r.height/2 }; })()");
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: filesHdrBox.x, y: filesHdrBox.y });
  assert(await until(() => page.ev("parseFloat(getComputedStyle(document.querySelector('.panel-files .panel-close-btn')).opacity) > 0.9 && parseFloat(getComputedStyle(document.querySelector('.panel-files button[title=\"Maximise\"]')).opacity) > 0.9"), 1500), "Hovering Files panel top bar did not reveal window controls");
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: 10, y: 400 });
  assert(await until(() => page.ev("parseFloat(getComputedStyle(document.querySelector('.panel-files .panel-close-btn')).opacity) < 0.1"), 1500), "Moving away from panel top bar did not hide window controls");
  await page.ev("document.querySelector('.panel-files .split-down-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.bar-list')"), 4000), "Vertical split button did not open app popup");
  await page.ev("[...document.querySelectorAll('.bar-list li')].find((li) => li.textContent === 'Reminders').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); true");
  assert(await until(() => page.ev("window.atomic.state.layout.root.children.some((c) => c.type === 'split' && c.dir === 'column' && c.children.some((k) => k.app === 'reminders'))"), 4000), "Vertical split did not open Reminders below Files");
  // Click + icon on Chat to open Calendar as a tab in the same panel, then click + in tabbar to add Web as a 3rd tab.
  await page.ev("document.querySelector('.panel-chat .split-tab-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.bar-list')"), 4000), "Tab + button did not open app popup");
  await page.ev("[...document.querySelectorAll('.bar-list li')].find((li) => li.textContent === 'Calendar').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); true");
  assert(await until(() => page.ev("document.querySelectorAll('.tabbar .tab').length === 2 && !document.querySelector('.panel-gcal')?.classList.contains('tab-hidden')"), 4000), "Tab + did not open Calendar as a tab");
  await page.ev("document.querySelector('.tabbar .tab-add').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.bar-list')"), 4000), "Tabbar + button did not open app popup");
  await page.ev("[...document.querySelectorAll('.bar-list li')].find((li) => li.textContent === 'Notes').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); true");
  assert(await until(() => page.ev("document.querySelectorAll('.tabbar .tab').length === 3"), 4000), "Tabbar + did not open Notes as a 3rd tab");
  // Switch back to Chat tab and close extra tabs so subsequent checks stay clean.
  await page.ev("[...document.querySelectorAll('.tabbar .tab')].find((b) => b.textContent === 'Chat').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-chat')?.classList.contains('tab-hidden')"), 4000), "Could not switch back to Chat tab");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "close", args: { panel: "gcal" } }) });
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "close", args: { panel: "notes" } }) });
  assert(await until(() => page.ev("document.querySelectorAll('.tabbar .tab').length === 0"), 4000), "Closing extra tabs did not unwrap tab group");
  // Test per-tab x closes only that tab, and panel x closes the whole tab group!
  await page.ev("document.querySelector('.panel-files .split-tab-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.bar-list')"), 4000), "Files tab + did not open popup");
  await page.ev("[...document.querySelectorAll('.bar-list li')].find((li) => li.textContent === 'Calendar').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); true");
  assert(await until(() => page.ev("document.querySelectorAll('.tabbar .tab').length === 2"), 4000), "Files + Calendar did not form tab group");
  await page.ev("document.querySelector('.tabbar .tab-add').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.bar-list')"), 4000), "Tabbar + did not open popup");
  await page.ev("[...document.querySelectorAll('.bar-list li')].find((li) => li.textContent === 'Notes').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); true");
  assert(await until(() => page.ev("document.querySelectorAll('.tabbar .tab').length === 3"), 4000), "Notes did not open as 3rd tab");
  // Click Notes tab's x -> only Notes closes, Files and Calendar stay.
  await page.ev("[...document.querySelectorAll('.tabbar .tab')].find((b) => b.textContent === 'Notes').querySelector('.tab-x').click(); true");
  assert(await until(() => page.ev("document.querySelectorAll('.tabbar .tab').length === 2 && !document.querySelector('.panel-notes')"), 4000), "Tab x did not close only Notes tab");
  // Maximize the tabbed panel -> keeps both tabs in the maximized panel, switching tabs works, and restore works.
  await page.ev("document.querySelector('.tabs button[title=\"Maximise\"]').click(); true");
  assert(await until(() => page.ev("document.querySelectorAll('.maximized .tabbar .tab').length === 2"), 4000), "Maximizing tabbed panel did not preserve all tabs");
  await page.ev("[...document.querySelectorAll('.maximized .tabbar .tab')].find((b) => b.textContent === 'Files').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.maximized .panel-files')?.classList.contains('tab-hidden')"), 4000), "Could not switch tabs while maximized");
  await page.ev("document.querySelector('.maximized button[title=\"Maximise\"]').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.maximized')"), 4000), "Restore from maximized did not work");
  // Click panel's x -> Files and Calendar both close together.
  await page.ev("document.querySelector('.tabs .panel-close-btn').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-files') && !document.querySelector('.panel-gcal')"), 4000), "Panel x did not close all tabs on that panel");
  // Drag entire tabbed panel via .panel-grip to move all tabs together and merge them into another panel.
  await page.ev("window.atomic.commands.run('layout.reset'); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-reminders') && !document.querySelector('.panel-files')"), 4000), "layout.reset did not clean workspace before whole-panel drag test");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "files", where: "right" } }) });
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "reminders", where: "bottom", of: "files" } }) });
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "notes", where: "tab", of: "reminders" } }) });
  assert(await until(() => page.ev("document.querySelectorAll('.tabbar .panel-grip').length === 1 && document.querySelectorAll('.tabbar .tab').length === 2"), 4000), "Tab group grip did not render");
  const grpBox = await page.ev("(() => { const g = document.querySelector('.tabbar .panel-grip').getBoundingClientRect(); const f = document.querySelector('.panel-files').getBoundingClientRect(); return { gx: g.left + g.width/2, gy: g.top + g.height/2, fx: f.left + f.width/2, fy: f.top + f.height/2 }; })()");
  await drag(page, grpBox.gx, grpBox.gy, grpBox.fx, grpBox.fy);
  assert(await until(() => page.ev("document.querySelectorAll('.tabbar .tab').length === 3 && !!document.querySelector('.panel-files') && !!document.querySelector('.panel-reminders') && !!document.querySelector('.panel-notes')"), 5000), "Dragging .panel-grip onto Files did not merge entire 2-tab panel into Files");
  await page.ev("document.querySelector('.tabs .panel-close-btn').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-files') && !document.querySelector('.panel-reminders') && !document.querySelector('.panel-notes')"), 4000), "Panel close did not close merged 3-tab group");
  console.log("ok   Panel header split icons (horizontal, vertical, + tab, tab x vs panel x, whole-panel drag merge)");

  // 2c. Bottom status bar: logo-only buttons (Open panel + unified Layouts popup for save/load/delete).
  assert(await page.ev("document.querySelectorAll('select').length === 0"), "Native browser <select> elements still present");
  assert(await page.ev("getComputedStyle(document.querySelector('.topbar')).backdropFilter.includes('blur')"), "macOS glass backdrop blur is not applied");
  assert(await page.ev("document.querySelectorAll('.statusbar .status-btn').length === 3 && [...document.querySelectorAll('.statusbar .status-btn')].every((el) => el.textContent.trim() === '' && !!el.querySelector('svg.icon'))"), "Status bar should have 3 icon-only logo buttons without text labels");
  await page.ev("document.querySelector('.statusbar .status-panel-sel').click(); true");
  assert(await until(() => page.ev("(() => { const m = document.querySelector('.ui-menu.up'); const sb = document.querySelector('.statusbar'); return !!m && m.getBoundingClientRect().bottom <= sb.getBoundingClientRect().top + 2; })()"), 4000), "Status bar custom Open panel glass menu did not open above status bar");
  await page.ev("document.querySelector('.ui-menu .ui-menu-item[data-value=\"notes\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-notes')"), 4000), "Status bar Open panel picker did not open Notes panel");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "close", args: { panel: "notes" } }),
  });
  assert(await until(() => page.ev("!document.querySelector('.panel-notes')"), 4000), "Could not close Notes panel");

  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "reminders", where: "right" } }) });
  assert(await until(() => page.ev("!!document.querySelector('.panel-reminders')"), 4000), "Could not open Reminders before saving layout");
  await page.ev("document.querySelector('.statusbar .status-layout-btn').click(); true");
  assert(await until(() => page.ev("(() => { const p = document.querySelector('.layout-pop.up'); const sb = document.querySelector('.statusbar'); return !!p && !!p.querySelector('.layout-save-input') && p.getBoundingClientRect().bottom <= sb.getBoundingClientRect().top + 2; })()"), 4000), "Unified Layouts popup did not open above status bar");
  await page.ev(`(() => {
    const inp = document.querySelector('.layout-pop .layout-save-input');
    inp.value = 'Focus';
    inp.dispatchEvent(new Event('input', { bubbles: true }));
    document.querySelector('.layout-pop .layout-save-submit').click();
  })(); true`);
  assert(await until(() => page.ev("document.querySelector('.statusbar .status-layout-btn')?.dataset.count === '1' && !!document.querySelector('.layout-pop .layout-row[data-layout=\"Focus\"]')"), 5000), "Saved layout did not appear in unified Layouts popup");
  await page.ev("document.querySelector('.statusbar .status-layout-btn').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.layout-pop')"), 3000), "Clicking Layouts button again did not close popup");

  await page.ev("window.atomic.commands.run('layout.reset'); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-reminders')"), 4000), "layout.reset did not close reminders panel");

  await page.ev("document.querySelector('.statusbar .status-layout-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.layout-pop .layout-row[data-layout=\"Focus\"] .layout-load-btn')"), 4000), "Saved layout row did not appear in Layouts popup");
  await page.ev("document.querySelector('.layout-pop .layout-row[data-layout=\"Focus\"] .layout-load-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-reminders')"), 5000), "Loading saved layout from Layouts popup did not restore panels");

  await page.ev("document.querySelector('.statusbar .status-layout-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.layout-pop .layout-row[data-layout=\"Focus\"] .layout-del-btn')"), 4000), "Delete button missing in Layouts popup");
  await page.ev("document.querySelector('.layout-pop .layout-row[data-layout=\"Focus\"] .layout-del-btn').click(); true");
  assert(await until(() => page.ev("document.querySelector('.statusbar .status-layout-btn')?.dataset.count === '0' && !document.querySelector('.layout-pop .layout-row[data-layout=\"Focus\"]')"), 4000), "Deleting saved layout from Layouts popup failed");
  await page.ev("document.querySelector('.statusbar .status-layout-btn').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.layout-pop')"), 3000), "Layouts popup did not close cleanly");
  console.log("ok   Status bar glass popovers, save layout and load from saved");

  // 3. Settings UI: open via topbar gear button (including from hidden tab & maximized), model profile overrides + custom shortcut & leader key.
  await page.ev("document.querySelector('button[title=\"Settings\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.settings')"), 5000), "Settings panel did not open via gear button");
  // Hide Settings inside a tab behind Chat, then verify gear button switches back to Settings tab.
  const setId = await page.ev("document.querySelector('.panel-settings')?.dataset.panel || ''");
  const chatId = await page.ev("document.querySelector('.panel-chat')?.dataset.panel || ''");
  assert(setId && chatId, "Settings or Chat panel id missing");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "move", args: { panel: setId, where: "tab", of: chatId } }),
  });
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "tab", args: { panel: chatId } }),
  });
  assert(await until(() => page.ev("document.querySelector('.panel-settings')?.classList.contains('tab-hidden')"), 4000), "Settings tab was not hidden");
  await page.ev("document.querySelector('button[title=\"Settings\"]').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-settings')?.classList.contains('tab-hidden')"), 4000), "Gear button did not switch to hidden Settings tab");
  // Move Settings into its own panel, maximize Chat, then verify gear button restores and focuses Settings.
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "move", args: { panel: setId, where: "right", of: chatId } }),
  });
  assert(await until(() => page.ev("!document.querySelector('.panel-settings')?.closest('.tabs')"), 4000), "Settings did not move to separate panel");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "maximize", args: { panel: chatId } }),
  });
  assert(await until(() => page.ev("!!document.querySelector('.maximized') && !document.querySelector('.panel-settings')"), 4000), "Maximizing Chat did not hide Settings");
  await page.ev("document.querySelector('button[title=\"Settings\"]').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.maximized') && !!document.querySelector('.panel-settings')"), 4000), "Gear button did not unmaximize to reveal Settings");
  await page.ev("[...document.querySelectorAll('.set-nav button')].find((b) => b.textContent === 'Models').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('input[data-override=\"context\"]')"), 4000), "Models override inputs missing");
  await page.ev(`(() => {
    const body = document.querySelector('.set-body');
    const editBtn = [...body.querySelectorAll('button')].find((b) => b.textContent === 'Edit');
    editBtn.click();
    const ov = body.querySelector('input[data-override="context"]');
    ov.value = '8192';
    [...body.querySelectorAll('button')].find((b) => b.textContent === 'Save model').click();
  })(); true`);
  assert(await until(async () => {
    const s = await (await fetch(`http://127.0.0.1:${PORT}/api/settings`)).json();
    return s.models.saved.mock?.overrides?.context === 8192;
  }, 5000), "Model profile override was not saved");

  await page.ev("[...document.querySelectorAll('.set-nav button')].find((b) => b.textContent === 'Shortcuts').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.set-body')?.textContent || '').includes('Leader key')"), 4000), "Shortcuts settings tab did not render");
  await page.ev(`(() => {
    const rows = [...document.querySelectorAll('.set-table tr')];
    const themeRow = rows.find((r) => r.textContent.includes('theme.toggle'));
    themeRow.querySelector('input').value = 'alt+t';
    [...document.querySelectorAll('.set-body button')].find((b) => b.textContent === 'Save shortcuts').click();
  })(); true`);
  assert(await until(() => page.ev("window.atomic.state.prefs.keys['alt+t'] === 'theme.toggle'"), 4000), "Custom shortcut did not save");
  await page.ev("document.activeElement?.blur?.(); true");
  // Trigger Alt+t (modifiers: 1 in CDP) and verify theme switches!
  const themeBefore = await page.ev("document.documentElement.dataset.theme || ''");
  await page.send("Input.dispatchKeyEvent", { type: "rawKeyDown", key: "t", code: "KeyT", modifiers: 1 });
  await page.send("Input.dispatchKeyEvent", { type: "keyUp", key: "t", code: "KeyT", modifiers: 1 });
  assert(await until(async () => (await page.ev("document.documentElement.dataset.theme || ''")) !== themeBefore, 4000), "Custom shortcut alt+t did not toggle theme");
  console.log("ok   Settings model overrides & custom shortcuts");

  // 4. Calendar UI: Month & Agenda views, + New event, clicking an event for details and editing.
  await page.ev(`(() => {
    const origFetch = window.fetch.bind(window);
    const pad = (n) => String(n).padStart(2, '0');
    const now = new Date();
    const todayIso = now.getFullYear() + '-' + pad(now.getMonth() + 1) + '-' + pad(now.getDate());
    const evsByAcct = {
      'me@example.com': [
        {
          id: 'ev1', title: 'From AI-Generated Code to AI-Powered Reviews; Who’s Checking the AI?', when: 'today 10:00–13:00',
          start: todayIso + 'T10:00:00Z', end: todayIso + 'T13:00:00Z', all_day: false, account: 'me@example.com',
          where: 'https://www.google.com/maps/search/?api=1&query=18.571296399999998%2C73.77463569999999&query_place_id=xyz',
          description: 'Review mocks', guests: ['sam@example.com'], attendees: [{ email: 'sam@example.com', status: 'accepted' }],
        },
        { id: 'ev2a', title: 'TOC', start: todayIso, end: todayIso, all_day: true, account: 'me@example.com' },
        { id: 'ev2b', title: 'DSA', start: todayIso + 'T11:00:00Z', end: todayIso + 'T12:00:00Z', all_day: false, account: 'me@example.com' },
        { id: 'ev2c', title: 'Cloud', start: todayIso + 'T14:00:00Z', end: todayIso + 'T15:00:00Z', all_day: false, account: 'me@example.com' },
        { id: 'ev2d', title: 'PR Review', start: todayIso + 'T16:00:00Z', end: todayIso + 'T17:00:00Z', all_day: false, account: 'me@example.com' },
      ],
      'work@example.com': [
        { id: 'ewk1', title: 'Work Standup', when: 'today 08:30–09:00', start: todayIso + 'T08:30:00Z', end: todayIso + 'T09:00:00Z', all_day: false, account: 'work@example.com' },
      ],
    };
    const mailByAcct = {
      'me@example.com': [
        { id: 'gm1', thread_id: 'tm1', from: 'Friend <f@example.com>', subject: 'Personal Dinner', date: 'Tue, 1 Dec 2026 08:00:00 +0000', ts: 1796112000000, snippet: 'See you tonight', unread: false, account: 'me@example.com' },
      ],
      'work@example.com': [
        { id: 'gw1', thread_id: 'tw1', from: 'Lead <lead@work.com>', subject: 'Combined Inbox Spec', date: 'Tue, 1 Dec 2026 10:00:00 +0000', ts: 1796119200000, snippet: 'Shipped!', unread: true, account: 'work@example.com' },
      ],
    };
    window.__lastMailThreadAcct = '';
    window.fetch = async (url, opts) => {
      const u = String(url);
      if (u === '/api/accounts') {
        return new Response(JSON.stringify({ google: { accounts: [{ email: 'me@example.com', scopes: [] }, { email: 'work@example.com', scopes: [] }] }, github: {}, generic: [] }),
          { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      if (u.startsWith('/api/apps/gcal/call/')) {
        const tool = u.split('/').pop();
        const body = JSON.parse(opts?.body || '{}').args || {};
        if (tool === 'week') {
          const accts = body.accounts?.length ? body.accounts : [body.account || 'me@example.com'];
          const merged = accts.flatMap((a) => evsByAcct[a] || []);
          return new Response(JSON.stringify({ result: { events: merged } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'save_event') {
          const acc = body.account || 'me@example.com';
          const created = { id: 'ev2', title: body.title, start: body.start, end: body.end, all_day: !!body.all_day, where: body.where || '', description: body.description || '', guests: body.guests || [], attendees: [], account: acc };
          (evsByAcct[acc] ||= []).push(created);
          return new Response(JSON.stringify({ result: created }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'update_event') {
          const allEvs = [...evsByAcct['me@example.com'], ...evsByAcct['work@example.com']];
          const item = allEvs.find((x) => x.id === body.id) || allEvs[0];
          Object.assign(item, { title: body.title || item.title, where: body.where ?? item.where, description: body.description ?? item.description });
          return new Response(JSON.stringify({ result: item }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
      }
      if (u.startsWith('/api/apps/gmail/call/')) {
        const tool = u.split('/').pop();
        const body = JSON.parse(opts?.body || '{}').args || {};
        if (tool === 'inbox') {
          const accts = body.accounts?.length ? body.accounts : [body.account || 'me@example.com'];
          const merged = accts.flatMap((a) => mailByAcct[a] || []).sort((a, b) => (b.ts || 0) - (a.ts || 0));
          return new Response(JSON.stringify({ result: { messages: merged, next_page: null } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'thread') {
          window.__lastMailThreadAcct = body.account || '';
          return new Response(JSON.stringify({ result: { id: body.id, messages: [{ id: 'm_' + body.id, from: 'Lead <lead@work.com>', to: body.account, subject: 'Combined Inbox Spec', date: 'Tue, 1 Dec 2026', body: 'Hello combined inbox', body_html: '<p>Hello combined inbox</p>', attachments: [] }] } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'mark_read') return new Response(JSON.stringify({ result: { read: body.id } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      if (u.startsWith('/api/apps/github/call/')) {
        const tool = u.split('/').pop();
        const body = JSON.parse(opts?.body || '{}').args || {};
        const ghSaved = (window.__ghSaved ||= []);
        const ghMine = [{ name: 'owner/atomic', private: false, description: 'Personal AI workspace', stars: 120, forks: 8, language: 'Python', default_branch: 'main', url: 'https://github.com/owner/atomic' }];
        const ghStarred = [{ name: 'vercel/next.js', private: false, description: 'The React Framework', stars: 128000, forks: 27000, language: 'TypeScript', default_branch: 'canary', url: 'https://github.com/vercel/next.js' }];
        if (tool === 'my_repos') return new Response(JSON.stringify({ result: ghMine }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        if (tool === 'starred_repos') return new Response(JSON.stringify({ result: ghStarred }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        if (tool === 'saved_repos') return new Response(JSON.stringify({ result: ghSaved.slice() }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        if (tool === 'save_repo') {
          const norm = String(body.repo || '').replace('https://github.com/', '').replace(/\\/+$/, '');
          const hit = [...ghMine, ...ghStarred].find((x) => x.name === norm) || { name: norm, private: false, description: body.description || 'Saved repo', stars: body.stars || 0, language: body.language || '', url: 'https://github.com/' + norm };
          if (!ghSaved.some((x) => x.name === hit.name)) ghSaved.push(hit);
          return new Response(JSON.stringify({ result: hit }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'unsave_repo') {
          const idx = ghSaved.findIndex((x) => x.name === body.repo);
          if (idx >= 0) ghSaved.splice(idx, 1);
          return new Response(JSON.stringify({ result: { removed: body.repo } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'read_repo') {
          const hit = [...ghMine, ...ghStarred, ...ghSaved].find((x) => x.name === body.repo) || { name: body.repo, private: false, description: '', stars: 0, forks: 0, language: '', default_branch: 'main', url: 'https://github.com/' + body.repo };
          return new Response(JSON.stringify({ result: hit }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'read_readme') {
          return new Response(JSON.stringify({ result: { repo: body.repo, path: 'README.md', content: '# ' + body.repo + '\\n\\nWelcome to **' + body.repo + '**!' } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'list_issues') {
          return new Response(JSON.stringify({ result: { repo: body.repo, issues: [{ number: 12, title: 'Improve README support', state: 'open', author: 'sahil', labels: ['enhancement'] }] } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        if (tool === 'list_prs') {
          return new Response(JSON.stringify({ result: { repo: body.repo, pulls: [{ number: 15, title: 'Add glass UI', state: 'open', author: 'sahil', branch: 'feat/glass', draft: false }] } }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
      }
      return origFetch(url, opts);
    };
  })(); true`);
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "gcal", where: "right" } }),
  });
  assert(await until(() => page.ev("!!document.querySelector('.panel-gcal .cal-ev')"), 5000), "Calendar panel did not render event");
  // Verify Week view cards fit their day columns cleanly and show colored .acct-dot circles (without tinting cards).
  assert(await page.ev("[...document.querySelectorAll('.panel-gcal .cal-day-items')].every((d) => d.scrollWidth <= d.clientWidth + 1) && [...document.querySelectorAll('.panel-gcal .cal-ev')].every((c) => c.scrollWidth <= c.clientWidth + 1)"), "Calendar week view event cards overflowed or clipped horizontally");
  assert(await page.ev("(() => { const cs = [...document.querySelectorAll('.panel-gcal .cal-ev .acct-dot')].map((d) => getComputedStyle(d).getPropertyValue('--acct-color').trim()); return cs.some((v) => v) && new Set(cs).size >= 2 && [...document.querySelectorAll('.panel-gcal .cal-ev')].every((c) => !c.style.getPropertyValue('--acct-color')); })()"), "Calendar account colors were not restricted to .acct-dot circle indicators");
  // Verify Calendar hides account bar/dropdown from main toolbar, and provides combined account toggles via its app settings modal.
  assert(await page.ev("!document.querySelector('.panel-gcal select[aria-label=\"Account\"]') && !document.querySelector('.panel-gcal .acct-bar') && !!document.querySelector('.panel-gcal .cal-acct-btn')"), "Calendar toolbar should have gear button instead of account dropdown or inline bar");
  await page.ev("document.querySelector('.panel-gcal [data-m=\"agenda\"]').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-gcal .cal-agenda')?.textContent || '').includes('Work Standup') && (document.querySelector('.panel-gcal .cal-agenda')?.textContent || '').includes('From AI-Generated')"), 4000), "Combined calendar did not show events from both accounts");
  // Open Calendar account settings modal -> toggle work account off -> Work Standup disappears -> toggle back on -> closes modal.
  await page.ev("document.querySelector('.panel-gcal .cal-acct-btn').click(); true");
  assert(await until(() => page.ev("document.querySelectorAll('.app-acct-modal .acct-switch.active').length === 2"), 4000), "Calendar account settings modal did not show 2 active account switches");
  await page.ev("document.querySelector('.app-acct-modal .acct-switch[data-account=\"work@example.com\"]').click(); true");
  assert(await until(() => page.ev("!(document.querySelector('.panel-gcal .cal-agenda')?.textContent || '').includes('Work Standup') && (document.querySelector('.panel-gcal .cal-agenda')?.textContent || '').includes('From AI-Generated')"), 4000), "Toggling work account off in Calendar settings did not filter calendar events");
  await page.ev("document.querySelector('.app-acct-modal .acct-switch[data-account=\"work@example.com\"]').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-gcal .cal-agenda')?.textContent || '').includes('Work Standup')"), 4000), "Toggling work account back on did not restore combined events");
  await page.ev("document.querySelector('.app-acct-modal .primary').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.app-acct-modal')"), 4000), "Calendar account settings modal did not close");
  await page.ev("document.querySelector('.panel-gcal [data-m=\"month\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-gcal .cal-month') && document.querySelectorAll('.panel-gcal .cal-day').length >= 28"), 4000), "Month view did not render");
  assert(await page.ev("(document.querySelector('.panel-gcal .cal-more')?.textContent || '').includes('+3 more')"), "Month view did not collapse combined overflow events into +3 more");
  await page.ev("document.querySelector('.panel-gcal [data-m=\"agenda\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-gcal .cal-agenda-row')"), 4000), "Agenda view did not render");
  assert(await page.ev("document.querySelector('.panel-gcal .cal-agenda-loc')?.textContent === 'Map link' && document.querySelector('.panel-gcal .cal-agenda-title').getBoundingClientRect().width > 180"), "Agenda title squished or map URL not shortened");
  // Click event -> check details modal is unclipped -> click Edit -> save changes.
  await page.ev("[...document.querySelectorAll('.panel-gcal .cal-agenda-row')].find((r) => r.textContent.includes('From AI-Generated')).click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-gcal .cal-detail')?.textContent || '').includes('Review mocks')"), 4000), "Clicking event did not open details");
  assert(await page.ev("(() => { const p = document.querySelector('.panel-gcal').getBoundingClientRect(); const d = document.querySelector('.panel-gcal .cal-detail').getBoundingClientRect(); return d.left >= p.left && d.right <= p.right && d.width >= 260; })()"), "Calendar detail modal is clipped");
  await page.ev("[...document.querySelectorAll('.panel-gcal .cal-detail button')].find((b) => b.textContent === 'Edit').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-gcal .cal-form')"), 4000), "Edit form did not open");
  await page.ev(`(() => {
    const f = document.querySelector('.panel-gcal .cal-form');
    f.querySelector('input').value = 'Design Sync v2';
    f.querySelector('button[type="submit"]').click();
  })(); true`);
  assert(await until(() => page.ev("(document.querySelector('.panel-gcal .cal-detail')?.textContent || '').includes('Design Sync v2')"), 4000), "Edited event did not update details");
  // Click + New event -> create event.
  await page.ev("document.querySelector('.panel-gcal .cal-new-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-gcal .cal-form')"), 4000), "+ New event form did not open");
  await page.ev(`(() => {
    const f = document.querySelector('.panel-gcal .cal-form');
    f.querySelector('input').value = 'Coffee Chat';
    f.querySelector('button[type="submit"]').click();
  })(); true`);
  assert(await until(() => page.ev("(document.querySelector('.panel-gcal .cal-agenda')?.textContent || '').includes('Coffee Chat')"), 4000), "Created event did not appear in Calendar");
  console.log("ok   Calendar combined accounts toggles, Month & Agenda views, + New event, details & edit");

  // 4b. Gmail combined inbox + account toggles inside app settings (clean main toolbar, no dropdown or inline toggle strip).
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "gmail", where: "tab", of: "gcal" } }),
  });
  assert(await until(() => page.ev("!!document.querySelector('.panel-gmail .mail-list li .mail-subj')"), 5000), "Gmail panel did not render combined inbox");
  assert(await page.ev("!document.querySelector('.panel-gmail select[aria-label=\"Account\"]') && !document.querySelector('.panel-gmail .acct-bar') && !!document.querySelector('.panel-gmail .mail-acct-btn')"), "Gmail toolbar should have gear button instead of account dropdown or inline strip");
  assert(await page.ev("[...document.querySelectorAll('.panel-gmail .mail-subj')].map((x) => x.textContent).join('|') === 'Combined Inbox Spec|Personal Dinner'"), "Gmail combined inbox did not merge and sort messages newest-first");
  await page.ev("document.querySelector('.panel-gmail .mail-list li').click(); true");
  assert(await until(() => page.ev("window.__lastMailThreadAcct === 'work@example.com' && !!document.querySelector('.panel-gmail .mail-thread.single .mail-html')"), 4000), "Clicking combined email did not open HTML thread under its owning account");
  assert(await page.ev("(() => { const v = document.querySelector('.panel-gmail .mail-view').getBoundingClientRect(); const f = document.querySelector('.panel-gmail .mail-html').getBoundingClientRect(); return f.height >= 400 && (v.bottom - f.bottom) <= 32; })()"), "Single email HTML view still left dead space below");
  await page.ev("document.querySelector('.panel-gmail .mail-acct-btn').click(); true");
  assert(await until(() => page.ev("document.querySelectorAll('.app-acct-modal .acct-switch.active').length === 2"), 4000), "Gmail account settings modal did not open with 2 switches");
  await page.ev("document.querySelector('.app-acct-modal .acct-switch[data-account=\"me@example.com\"]').click(); true");
  assert(await until(() => page.ev("[...document.querySelectorAll('.panel-gmail .mail-subj')].map((x) => x.textContent).join('|') === 'Combined Inbox Spec'"), 4000), "Toggling personal Gmail off in app settings did not filter inbox");
  await page.ev("document.querySelector('.app-acct-modal .primary').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.app-acct-modal')"), 4000), "Gmail account settings modal did not close");
  // Verify Settings -> Apps also shows Gmail & Calendar combined account toggles synced with prefs.
  await page.ev("document.querySelector('button[title=\"Settings\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-settings')"), 4000), "Settings panel did not focus");
  await page.ev("[...document.querySelectorAll('.set-nav button')].find((b) => b.textContent === 'Apps').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('input[data-app-account=\"gmail:me@example.com\"]') && !document.querySelector('input[data-app-account=\"gmail:me@example.com\"]').checked"), 4000), "Settings -> Apps did not reflect Gmail account toggle state");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "close", args: { panel: "settings" } }),
  });
  console.log("ok   Gmail combined inbox & app settings account toggles");

  // 5. Saved prompts bar above chat send message box: save, load into input, edit, persist, and delete.
  assert(await until(() => page.ev("(() => { const pb = document.querySelector('.panel-chat .prompt-bar'); const comp = document.querySelector('.panel-chat .composer'); return !!pb && !!comp && pb.getBoundingClientRect().bottom <= comp.getBoundingClientRect().top + 1; })()"), 4000), "Saved prompt bar is not positioned above composer");
  await page.ev(`(() => {
    const inp = document.querySelector('.panel-chat .chat-input');
    inp.value = 'Check my inbox today and summarize';
    document.querySelector('.panel-chat .prompt-add').click();
  })(); true`);
  assert(await until(() => page.ev("document.querySelector('.prompt-modal-text')?.value === 'Check my inbox today and summarize'"), 4000), "Save prompt modal did not prefill typed message");
  await page.ev(`(() => {
    document.querySelector('.prompt-modal-title').value = 'Inbox Summary';
    document.querySelector('.prompt-modal button[type="submit"]').click();
  })(); true`);
  assert(await until(() => page.ev("(document.querySelector('.panel-chat .prompt-load')?.textContent || '') === 'Inbox Summary'"), 4000), "Saved prompt button did not appear");
  await page.ev("document.querySelector('.panel-chat .chat-input').value = ''; document.querySelector('.panel-chat .prompt-load').click(); true");
  assert(await until(() => page.ev("document.querySelector('.panel-chat .chat-input')?.value === 'Check my inbox today and summarize'"), 4000), "Clicking saved prompt button did not load prompt into message box");
  await page.ev("document.querySelector('.panel-chat .prompt-edit').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.prompt-modal')"), 4000), "Edit prompt modal did not open");
  await page.ev(`(() => {
    document.querySelector('.prompt-modal-title').value = 'Daily Mail';
    document.querySelector('.prompt-modal-text').value = 'Check mails received today';
    document.querySelector('.prompt-modal button[type="submit"]').click();
  })(); true`);
  assert(await until(() => page.ev("(document.querySelector('.panel-chat .prompt-load')?.textContent || '') === 'Daily Mail'"), 4000), "Edited prompt button label did not update");
  await page.ev("document.querySelector('.panel-chat .prompt-load').click(); true");
  assert(await until(() => page.ev("document.querySelector('.panel-chat .chat-input')?.value === 'Check mails received today'"), 4000), "Updated saved prompt did not load");
  await page.ev("document.querySelector('.panel-chat .prompt-del').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-chat .prompt-chip')"), 4000), "Deleting saved prompt did not remove button");
  await page.ev("document.querySelector('.panel-chat .chat-input').value = ''; true");
  console.log("ok   Chat saved prompts bar (save, load, edit, delete)");

  // 6. Agent UI control: open/focus hidden tab, maximize app, close all other panels except app.
  await page.ev("window.atomic.commands.run('chat.new'); true");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "files", where: "right" } }),
  });
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "reminders", where: "tab", of: "files" } }),
  });
  assert(await until(() => page.ev("document.querySelector('.panel-files')?.classList.contains('tab-hidden')"), 4000), "Files tab did not hide behind Reminders");
  await page.ev("window.atomic.emit('ask', 'agent focus files'); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-files.focused') && !document.querySelector('.panel-files').classList.contains('tab-hidden') && !window.atomic.state.running[window.atomic.state.conversation]"), 5000), "Agent did not focus Files and unhide its tab");
  await page.ev("window.atomic.emit('ask', 'agent maximize files'); true");
  assert(await until(() => page.ev("!!document.querySelector('.maximized .panel-files') && !window.atomic.state.running[window.atomic.state.conversation]"), 5000), "Agent did not maximize Files panel");
  await page.ev("window.atomic.emit('ask', 'agent close all other panels except files'); true");
  assert(await until(() => page.ev("!document.querySelector('.maximized') && !!document.querySelector('.panel-files') && !!document.querySelector('.panel-chat') && !document.querySelector('.panel-reminders') && !document.querySelector('.panel-gcal') && !window.atomic.state.running[window.atomic.state.conversation]"), 5000), "Agent did not close all other panels except Files and Chat");
  console.log("ok   Agent UI control (focus tab, maximize, close other panels except target)");

  // 7. Scheduler panel buttons: toolbar, filter, create with preset, pause/resume, edit, delete.
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "scheduler", where: "right" } }),
  });
  assert(await until(() => page.ev("!!document.querySelector('.panel-scheduler .sched-new-task') && !!document.querySelector('.panel-scheduler .sched-new-script') && !!document.querySelector('.panel-scheduler .sched-refresh-btn')"), 5000), "Scheduler panel did not render toolbar buttons");
  await page.ev("document.querySelector('.panel-scheduler .sched-new-task').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-scheduler .sched-form')"), 4000), "Scheduler + New task modal did not open");
  await page.ev(`(() => {
    const f = document.querySelector('.panel-scheduler .sched-form');
    f.querySelector('input').value = 'Daily Digest';
    f.querySelector('textarea').value = 'Summarize unread mail';
    [...f.querySelectorAll('.sched-preset-btn')].find((b) => b.textContent === 'Weekdays 8am').click();
    f.querySelector('button[type="submit"]').click();
  })(); true`);
  assert(await until(() => page.ev("(document.querySelector('.panel-scheduler .sched-item-name')?.textContent || '') === 'Daily Digest' && (document.querySelector('.panel-scheduler .sched-title')?.textContent || '') === 'Daily Digest'"), 4000), "Created job did not appear in Scheduler");
  await page.ev("[...document.querySelectorAll('.panel-scheduler .sched-head button')].find((b) => b.textContent === 'Pause').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-scheduler .sched-head')?.textContent || '').includes('Paused')"), 4000), "Pause button did not pause job");
  await page.ev("[...document.querySelectorAll('.panel-scheduler .sched-head button')].find((b) => b.textContent === 'Edit').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-scheduler .sched-form')"), 4000), "Edit job modal did not open");
  await page.ev(`(() => {
    const f = document.querySelector('.panel-scheduler .sched-form');
    f.querySelector('input').value = 'Evening Digest';
    [...f.querySelectorAll('.sched-preset-btn')].find((b) => b.textContent === 'Daily 9am').click();
    f.querySelector('button[type="submit"]').click();
  })(); true`);
  assert(await until(() => page.ev("(document.querySelector('.panel-scheduler .sched-title')?.textContent || '') === 'Evening Digest'"), 4000), "Edited job did not update");
  await page.ev("[...document.querySelectorAll('.panel-scheduler .sched-head button')].find((b) => b.textContent === 'Delete').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-scheduler .sched-item')"), 4000), "Delete button did not remove job");
  console.log("ok   Scheduler buttons (new task/script, presets, pause, edit, delete)");

  // 8. GitHub panel: repo README, Starred repos, Save repos for quick access, Issues & PRs.
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "github", where: "right" } }),
  });
  assert(await until(() => page.ev("(document.querySelector('.panel-github .gh-readme')?.textContent || '').includes('owner/atomic')"), 5000), "GitHub panel did not render default repo README");
  assert(await page.ev("(() => { const t = document.querySelector('.panel-github .gh-repo-title-wrap').getBoundingClientRect(); const a = document.querySelector('.panel-github .gh-repo-actions').getBoundingClientRect(); return t.right <= a.left + 1 || t.bottom <= a.top + 1; })()"), "GitHub repo title overlapped action buttons");
  await page.ev("document.querySelector('.panel-github .gh-tabs [data-kind=\"starred\"]').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-github .gh-list')?.textContent || '').includes('vercel/next.js') && (document.querySelector('.panel-github .gh-readme')?.textContent || '').includes('vercel/next.js')"), 4000), "GitHub Starred tab did not render starred repo list and README preview");
  await page.ev("document.querySelector('.panel-github .gh-repo-item').click(); true");
  assert(await until(() => page.ev("(() => { const t = document.querySelector('.panel-github .gh-view .gh-repo-title-wrap')?.getBoundingClientRect(); const a = document.querySelector('.panel-github .gh-view .gh-repo-actions')?.getBoundingClientRect(); return !!t && !!a && (t.right <= a.left + 1 || t.bottom <= a.top + 1); })()"), 4000), "GitHub starred repo preview card overlapped title and actions");
  await page.ev("document.querySelector('.panel-github .gh-view .gh-repo-actions button:nth-child(2)').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-github .gh-tabs [data-kind=\"saved\"]')?.textContent || '') === 'Saved (1)' && !document.querySelector('.panel-github .gh-saved-bar')"), 4000), "Saving starred repo did not update Saved tab without inline quick-access bar");
  await page.ev("document.querySelector('.panel-github .gh-tabs [data-kind=\"issues\"]').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-github .gh-list')?.textContent || '').includes('Improve README support')"), 4000), "GitHub Issues tab did not load");
  await page.ev("document.querySelector('.panel-github .gh-tabs [data-kind=\"saved\"]').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-github .gh-list')?.textContent || '').includes('vercel/next.js')"), 4000), "Saved tab did not list saved repo");
  await page.ev("document.querySelector('.panel-github .gh-repo-item').click(); true");
  await page.ev("document.querySelector('.panel-github .gh-view .gh-repo-actions .primary').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-github .gh-readme')?.textContent || '').includes('vercel/next.js')"), 4000), "Opening saved repo from Saved tab did not switch to vercel/next.js README");
  console.log("ok   GitHub README, Starred repos, Saved repos tab, Issues");

  // 9. Narrow split workspace responsiveness (3+ columns -> container queries adapt every panel).
  await page.ev("window.atomic.commands.run('layout.reset'); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-github')"), 4000), "layout.reset failed before narrow split check");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "gmail", where: "right" } }) });
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "settings", where: "right", of: "gmail" } }) });
  assert(await until(() => page.ev("!!document.querySelector('.panel-gmail .mail-item') && !!document.querySelector('.panel-settings .set-nav')"), 5000), "3-column split did not render Gmail and Settings");
  assert(await page.ev("(() => { const gm = document.querySelector('.panel-gmail'); const ml = gm.querySelector('.mail-list'); const mv = gm.querySelector('.mail-view'); const sn = document.querySelector('.panel-settings .set-nav'); return gm.getBoundingClientRect().width < 480 && getComputedStyle(ml).display !== 'none' && getComputedStyle(mv).display === 'none' && getComputedStyle(sn).flexDirection === 'row'; })()"), "Narrow split did not switch Gmail to single-pane list or Settings nav to horizontal");
  await page.ev("document.querySelector('.panel-gmail .mail-list li').click(); true");
  assert(await until(() => page.ev("(() => { const gm = document.querySelector('.panel-gmail'); const bk = gm.querySelector('.pane-back-btn'); const ml = gm.querySelector('.mail-list'); const mv = gm.querySelector('.mail-view'); return !!bk && getComputedStyle(bk).display !== 'none' && getComputedStyle(ml).display === 'none' && getComputedStyle(mv).display !== 'none'; })()"), 4000), "Clicking email in narrow split did not switch to full-width view with Back button");
  await page.ev("document.querySelector('.panel-gmail .pane-back-btn').click(); true");
  assert(await until(() => page.ev("getComputedStyle(document.querySelector('.panel-gmail .mail-list')).display !== 'none'"), 4000), "Back button in narrow Gmail panel did not return to inbox list");
  console.log("ok   Narrow split responsiveness (container-queried master-detail + compact Settings)");

  assert(page.errors.length === 0, `console errors: ${page.errors.join("; ")}`);
  page.close();
} catch (e) {
  console.error(`FAIL ${e.message}`);
  failed = true;
} finally {
  browser.kill();
  server.kill();
  mock.srv.close();
  await wait(300);
  rmSync(home, { recursive: true, force: true });
  rmSync(profile, { recursive: true, force: true });
}
console.log(failed ? "UI verification FAILED" : "UI verification passed");
process.exit(failed ? 1 : 0);
