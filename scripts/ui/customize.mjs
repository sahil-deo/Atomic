import { PORT, assert, until, wait, suite } from "./harness.mjs";

await suite("Layout presets, undo and drop labels", async (page) => {
  const apps = () => page.ev("[...document.querySelectorAll('.workspace .panel')].map((p) => p.dataset.panel && [...p.classList].find((c) => c.startsWith('panel-') && c !== 'panel-entering')).sort().join()");
  const undo = () => page.ev("[...document.querySelectorAll('.toast:not(.leaving) button')].filter((b) => b.textContent === 'Undo').at(-1)?.click(); true");
  const preset = async (name) => {
    await page.ev("document.querySelector('.statusbar .status-layout-btn').click(); true");
    await page.ev(`document.querySelector('.layout-preset[data-preset="${name}"]').click(); true`);
  };

  for (const [name, want] of [["Writing", "panel-chat,panel-notes"], ["Triage", "panel-chat,panel-gcal,panel-gmail,panel-reminders"],
    ["Dashboard", "panel-automations,panel-chat,panel-gcal,panel-notes,panel-reminders"], ["Focus", "panel-chat"]]) {
    await preset(name);
    assert(await until(async () => (await apps()) === want, 5000), `${name} preset showed ${await apps()}`);
  }
  console.log("ok   Presets build their screens");

  await undo();
  assert(await until(async () => (await apps()).includes("panel-automations"), 5000), "Undo did not bring back the screen before the preset");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "close", args: { panel: "notes" } }) });
  assert(await until(async () => !(await apps()).includes("panel-notes"), 5000), "notes did not close");
  await wait(300);
  await undo();
  assert(await until(async () => (await apps()).includes("panel-notes"), 5000), "Undo did not reopen a closed panel");
  console.log("ok   Layout changes can be undone");

  await wait(300);
  const c = await page.ev("(() => { const a = document.querySelector('.panel-notes .panel-head').getBoundingClientRect(); const b = document.querySelector('.panel-gcal').getBoundingClientRect(); return { sx: a.left + 40, sy: a.top + a.height / 2, x: b.left + b.width / 2, y: b.top + b.height / 2, edge: b.left + 8 }; })()");
  const mouse = (type, x, y) => page.send("Input.dispatchMouseEvent", { type, x, y, button: "left", buttons: type === "mouseReleased" ? 0 : 1, clickCount: 1 });
  const label = () => page.ev("document.querySelector('.drop-preview')?.dataset.label");
  await mouse("mousePressed", c.sx, c.sy);
  await mouse("mouseMoved", c.x, c.y);
  assert(await until(async () => (await label()) === "Add as tab", 2000), `centre label was ${await label()}`);
  await mouse("mouseMoved", c.edge, c.y);
  assert(await until(async () => (await label()) === "Split left", 2000), `edge label was ${await label()}`);
  await mouse("mouseReleased", c.edge, c.y);
  console.log("ok   Drop zones say what they will do");

  await page.ev("window.atomic.commands.run('layout.reset'); true");
  assert(await until(async () => (await apps()) === "panel-chat", 5000), "reset did not finish");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "gmail", where: "right", size: 0.22 } }) });
  const bar = "document.querySelector('.panel-gmail .app-toolbar')";
  assert(await until(() => page.ev(`!!${bar}?.querySelector('.tb-more')`), 5000), "a narrow toolbar got no More button");
  const height = () => page.ev(`${bar}.offsetHeight`);
  const closed = await height();
  assert(closed < 60, `collapsed toolbar is ${closed}px tall`);
  await page.ev(`${bar}.querySelector('.tb-more').click(); true`);
  assert(await height() > closed && await page.ev(`[...${bar}.querySelectorAll('.tb-extra')].every((e) => e.offsetWidth > 0)`), "More did not show the rest");
  console.log("ok   Crowded toolbars fold into More");

  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: 5, y: 400 });
  const dots = () => page.ev("parseFloat(getComputedStyle(document.querySelector('.panel-gmail .panel-more')).opacity)");
  assert(await until(async () => (await dots()) === 0, 2000), "panel menu button shows without hover");
  const motion = (sel) => page.ev(`(() => { const c = getComputedStyle(document.querySelector('.panel-gmail ${sel}')); return [c.opacity, c.transform, c.transitionProperty, c.transitionDuration, c.transitionTimingFunction, c.transitionDelay].join('|'); })()`);
  await wait(400);
  assert(await motion(".panel-more") === await motion(".panel-close-btn"), `menu and close hide differently: ${await motion(".panel-more")} / ${await motion(".panel-close-btn")}`);
  const head = await page.ev("(() => { const r = document.querySelector('.panel-gmail .panel-head').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()");
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", ...head });
  assert(await until(async () => (await dots()) === 1, 2000), "hovering the header did not show the panel menu button");
  await page.ev("document.querySelector('.panel-gmail .panel-more').click(); true");
  await page.ev(`document.querySelector('.ui-menu-item[data-value="max"]').click(); true`);
  assert(await until(() => page.ev("!!document.querySelector('.maximized .panel-gmail')"), 4000), "panel menu did not maximise");
  console.log("ok   Panel menu runs panel actions");

  await page.ev("window.atomic.commands.run('layout.reset'); true");
  assert(await until(async () => (await apps()) === "panel-chat", 5000), "reset did not finish");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "automations", where: "right" } }) });
  assert(await until(() => page.ev("!!document.querySelector('.panel-automations .auto-new')"), 5000), "automations did not open");
  await wait(500);
  await page.ev("window.__calls = 0; const f = window.fetch; window.fetch = (u, o) => { if (String(u).includes('/call/list_jobs')) window.__calls++; return f(u, o); }; true");
  await page.ev("document.querySelector('.panel-automations .panel-more').click(); true");
  await page.ev(`document.querySelector('.ui-menu-item[data-value="refresh"]').click(); true`);
  assert(await until(() => page.ev("window.__calls === 1"), 4000), "Refresh in the panel menu did not reload the panel");
  console.log("ok   Refresh is in the panel menu");
});
