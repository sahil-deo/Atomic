// Liquid glass (web/js/glass.js): lenses on floating pieces, and the pill that slides and drags between choices.
import { assert, drag, suite, until, wait, PORT } from "./harness.mjs";

await suite("glass", async (page) => {
  const op = (name, args) => fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: name, args }) });
  const lens = (sel) => page.ev(`(() => { const el = document.querySelector('${sel}'); const m = el && getComputedStyle(el).backdropFilter.match(/lens-\\d+/); return !!m && !!document.getElementById(m[0]); })()`);
  for (const sel of [".sidebar", ".statusbar", ".chat-composer"]) assert(await until(() => lens(sel), 4000), `${sel} has no lens`);
  assert(await page.ev("[...document.querySelectorAll('.panel, .tabs, .stage, .workspace')].every((e) => getComputedStyle(e).backdropFilter === 'none')"), "a panel filters the page, which cuts off the glass on top of it");

  // To-dos redraws its strip from scratch on every click, so this also checks that the pill carries over.
  await op("open", { app: "reminders", where: "right" });
  const strip = ".panel-reminders .segmented";
  assert(await until(() => lens(`${strip} .glide`), 5000), "the strip has no glass pill");
  const middle = (sel) => page.ev(`(() => { const r = document.querySelector('${sel}').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width }; })()`);
  const label = () => page.ev(`document.querySelector('${strip} button.active').textContent`);
  const settled = () => until(async () => Math.abs((await middle(`${strip} .glide`)).x - (await middle(`${strip} button.active`)).x) < 1, 3000);
  assert(await settled(), "the pill is not on the chosen button");
  const start = await middle(`${strip} .glide`);
  await page.ev(`(() => { window.__seen = []; const t0 = performance.now(); (function f() { const g = document.querySelector('${strip} .glide'); if (g) { const r = g.getBoundingClientRect(); window.__seen.push(r.left + r.width / 2); } if (performance.now() - t0 < 700) requestAnimationFrame(f); })(); document.querySelector('${strip} button:nth-of-type(3)').click(); return true; })()`);
  await wait(900);
  const end = await middle(`${strip} .glide`);
  const between = await page.ev(`window.__seen.filter((x) => x > ${start.x} + 5 && x < ${end.x} - 5).length`);
  assert(end.x > start.x + 30 && between >= 2, `the pill jumped instead of sliding (${between} frames between)`);
  assert(await settled(), "the pill did not stop on the chosen button");

  // Dragging the pill picks the button it is let go over; a pull that goes nowhere changes nothing.
  const first = await middle(`${strip} button:nth-of-type(1)`), last = await middle(`${strip} button:nth-of-type(3)`);
  await drag(page, last.x, last.y, first.x, first.y);
  assert((await label()) === "Open" && await settled(), `dragging to the first button chose ${await label()}`);
  await drag(page, first.x, first.y, first.x + 9, first.y);
  assert((await label()) === "Open" && await settled(), "a short pull changed the choice");
  await page.ev(`document.querySelector('${strip} button:nth-of-type(2)').click(); true`);
  assert(await until(async () => (await label()) === "Done", 2000), "a click after a drag was swallowed");

  // Menus get a lens while open, and leave no filter behind.
  const filters = () => page.ev("document.querySelectorAll('filter[id^=lens-]').length");
  await wait(400);
  const before = await filters();
  await page.ev("document.querySelector('.panel-reminders .panel-more, .tabs .panel-more').click(); true");
  assert(await until(() => lens(".ui-menu"), 3000), "the menu has no lens");
  await page.key("Escape");
  assert(await until(async () => (await filters()) === before, 3000), `closing a menu left ${await filters() - before} filters behind`);

  // The last message can be scrolled clear of the box it passes under.
  for (const text of ["hello", "hello again", "and again", "once more", "a last one", "really the last"]) {
    await page.ev(`(() => { const i = document.querySelector('.chat-input'); i.value = '${text}'; i.dispatchEvent(new Event('input', { bubbles: true })); document.querySelector('.send-btn').click(); return true; })()`);
    await wait(1100);
  }
  await page.ev("(() => { const l = document.querySelector('.main-chat .chat-list'); l.scrollTop = l.scrollHeight; return true; })()");
  await wait(200);
  assert(await page.ev("(() => { const m = [...document.querySelectorAll('.main-chat .chat-list > .msg')].at(-1).getBoundingClientRect(); return m.bottom <= document.querySelector('.chat-composer').getBoundingClientRect().top; })()"), "the last message stays under the message box");
  // A dragged tab carries its own glass, and frames let the pointer through while something is dragged.
  await op("open", { app: "files", where: "tab", of: "reminders" });
  assert(await until(() => page.ev("document.querySelectorAll('.tabbar .tab').length === 2 && !!document.querySelector('.tabbar .glide')"), 5000), "no tab group");
  await page.ev("document.body.append(Object.assign(document.createElement('iframe'), { id: 'probe' })); true");
  const tab = await page.ev("(() => { const r = document.querySelector('.tabbar .tab.active').getBoundingClientRect(); return { x: r.left + 20, y: r.top + r.height / 2 }; })()");
  const mouse = (type, x, buttons) => page.send("Input.dispatchMouseEvent", { type, x, y: tab.y, button: "left", buttons, clickCount: 1 });
  await mouse("mousePressed", tab.x, 1);
  for (let i = 1; i <= 5; i++) await mouse("mouseMoved", tab.x - i * 4, 1);
  assert(await page.ev("!!document.querySelector('.tabbar.moving > .tab.held') && getComputedStyle(document.querySelector('.tabbar .glide')).visibility === 'hidden'"), "the pill stayed behind when its tab was dragged");
  assert(await page.ev("getComputedStyle(document.getElementById('probe')).pointerEvents === 'none'"), "a frame would swallow the drag");
  await mouse("mouseReleased", tab.x - 20, 0);
  assert(await until(() => page.ev("!document.querySelector('.tabbar.moving') && getComputedStyle(document.querySelector('.tabbar .glide')).visibility === 'visible'"), 3000), "the pill did not come back after the drag");
  await page.ev("document.getElementById('probe').remove(); true");

  // Edit layout shows a grip before the tabs, which moves them without changing the width of their bar.
  const offBy = () => page.ev("(() => { const mid = (s) => { const r = document.querySelector(s).getBoundingClientRect(); return r.left + r.width / 2; }; return Math.abs(mid('.tabbar .glide') - mid('.tabbar .tab.active')); })()");
  const edit = (on) => page.ev(`(() => { if (document.body.classList.contains('edit-layout') !== ${on}) window.atomic.commands.run('layout.edit'); return true; })()`);
  const tabLeft = () => page.ev("document.querySelector('.tabbar .tab.active').getBoundingClientRect().left");
  const tabWas = await tabLeft();
  await edit(true); await wait(500);
  assert(Math.abs(await tabLeft() - tabWas) > 5, "edit layout did not move the tabs, so this checks nothing");
  assert(await offBy() < 1, `edit layout left the pill ${await offBy()}px from its tab`);
  await edit(false); await wait(500);
  assert(await offBy() < 1, `leaving edit layout left the pill ${await offBy()}px from its tab`);
  assert(await page.ev("getComputedStyle(document.querySelector('.tabbar.has-glide > .tab.active')).borderTopColor === 'rgba(0, 0, 0, 0)'"), "the chosen tab draws its own edge under the pill");

  // Rows that are already glass keep it under the pointer; a flat hover fill in its place reads as a flash.
  await page.ev(`(() => { const b = document.createElement('div'); b.id = 'rows'; b.style.cssText = 'position:fixed;left:300px;top:300px;width:200px;z-index:9999';
    b.innerHTML = '<button class="slk-conv sel">a</button><button class="code-row sel">b</button>'; document.body.append(b); return true; })()`);
  for (const sel of [".side-nav .side-row.active", "#rows .slk-conv", "#rows .code-row"]) {
    const look = () => page.ev(`(() => { const e = document.querySelector('${sel}'), c = getComputedStyle(e); return JSON.stringify([c.backgroundImage, c.backgroundColor, c.boxShadow]); })()`);
    const move = (x, y) => page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y, buttons: 0 });
    await move(700, 600); await wait(250);
    const idle = await look(), spot = await middle(sel);
    await move(spot.x, spot.y); await wait(250);
    assert(await page.ev(`document.querySelector('${sel}').matches(':hover')`), `the pointer missed ${sel}`);
    assert(await look() === idle, `${sel} changes its glass on hover`);
  }
  await page.ev("document.getElementById('rows').remove(); true");

  // Panel tabs switch at once and in place: the strip is not built anew, and the pill glides without a jump.
  const bar = await (await op("open", { app: "notes", where: "right" })).json();
  const notesId = (function find(n) { return n.type === "panel" ? (n.app === "notes" ? n.id : null) : n.children.map(find).find(Boolean); })(bar.layout.root);
  for (const app of ["contacts", "telemetry"]) await op("open", { app, where: "tab", of: notesId });
  const mine = `.tabbar:has([data-panel="${notesId}"])`;
  assert(await until(() => page.ev(`document.querySelectorAll('${mine} .tab').length === 3 && !!document.querySelector('${mine} .glide')`), 5000), "no strip of three tabs");
  await wait(700);
  await page.ev(`(() => { const real = window.__fetch = window.fetch; window.__tabs = 'slow';
    window.fetch = async (u, o) => { if (!String(o?.body).includes('"op":"tab"')) return real(u, o); await new Promise((r) => setTimeout(r, 400)); if (window.__tabs === 'fail') throw new TypeError('offline'); return real(u, o); }; return true; })()`);
  const click = (i) => `document.querySelectorAll('${mine} .tab')[${i}].click()`;
  const active = () => page.ev(`[...document.querySelectorAll('${mine} .tab')].findIndex((t) => t.classList.contains('active'))`);
  const glide = await page.ev(`new Promise((done) => { const bar = document.querySelector('${mine}'), x = () => { const r = document.querySelector('${mine} .glide').getBoundingClientRect(); return r.left + r.width / 2; };
    const from = x(), path = [], t0 = performance.now(); ${click(0)}; const at = [...bar.querySelectorAll('.tab')].findIndex((t) => t.classList.contains('active')), shown = !document.querySelector('.panel-notes').classList.contains('tab-hidden');
    const r = bar.querySelector('.tab').getBoundingClientRect();
    (function f() { path.push(x()); if (performance.now() - t0 < 900) requestAnimationFrame(f); else done({ at, shown, same: bar === document.querySelector('${mine}'), from, to: r.left + r.width / 2, path }); })(); })`);
  assert(glide.at === 0 && glide.shown, "a tab waits for the server before it shows");
  assert(glide.same, "switching tabs builds the strip anew");
  assert(Math.abs(glide.path[0] - glide.from) < 40, `the pill jumped from ${glide.from} to ${glide.path[0]}`);
  assert(glide.path.every((x) => x > glide.to - 9 && x < glide.from + 9), "the pill left the strip on its way");
  assert(glide.path.filter((x) => x > glide.to + 5 && x < glide.from - 5).length >= 3, "the pill did not glide");
  assert(Math.abs(glide.path.at(-1) - glide.to) < 1, "the pill did not reach its tab");
  await page.ev(`${click(1)}; ${click(2)}; ${click(1)}; true`);
  for (let i = 0; i < 12; i++) { assert(await active() === 1, "an earlier answer undid a later click"); await wait(60); }
  await page.ev(`window.__tabs = 'fail'; ${click(2)}; true`);
  assert(await active() === 2 && await until(async () => await active() === 1, 3000), "a tab the server could not save was not put back");
  await page.ev("window.fetch = window.__fetch; true");

  // The background is flat until gradients are picked in Settings.
  const backdrop = () => page.ev("getComputedStyle(document.body, '::before').backgroundImage.includes('radial-gradient')");
  assert(!(await backdrop()), "the background is not flat by default");
  await page.ev("window.atomic.commands.run('settings.open'); true");
  assert(await until(() => page.ev("!!document.querySelector('.settings-modal [aria-label=\"Background\"]')"), 4000), "no Background option in Appearance");
  await page.ev("document.querySelector('.settings-modal [aria-label=\"Background\"]').click(); true");
  assert(await until(() => page.ev("(() => { const o = [...document.querySelectorAll('.ui-menu-item')].find((x) => x.textContent.includes('Gradients')); o?.click(); return !!o; })()"), 4000), "no Gradients choice");
  assert(await until(backdrop, 4000), "choosing Gradients did not change the background");

  console.log("ok   Glass: lenses, sliding and dragging pills, menus, messages under the box");
});
