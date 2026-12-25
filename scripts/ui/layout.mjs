import { writeFileSync } from "node:fs";
import { PORT, assert, drag, until, wait, suite } from "./harness.mjs";

await suite("Panel layout and status bar", async (page) => {
  // Owner layout changes: resize gutter, drag to tab, switch tabs, drag to float, drag floating position, drag floating back to dock.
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

  // Right-clicking an inactive tab opens that panel's menu; middle-clicking a tab closes it.
  const tabPoint = (name) => page.ev(`(() => { const r = [...document.querySelectorAll('.tabbar .tab')].find((b) => b.textContent === '${name}').getBoundingClientRect(); return { x: r.left + r.width/2, y: r.top + r.height/2 }; })()`);
  const press = async (p, button) => {
    for (const type of ["mousePressed", "mouseReleased"]) await page.send("Input.dispatchMouseEvent", { type, x: p.x, y: p.y, button, clickCount: 1 });
  };
  await press(await tabPoint("Files"), "right");
  assert(await until(() => page.ev("!!document.querySelector('.ui-menu [data-value=max]')"), 2000), "right-click on a tab did not open the panel menu");
  assert(await page.ev("String(getSelection()) === ''"), "right-click on a tab selected its text");
  await page.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  assert(await until(() => page.ev("!document.querySelector('.ui-menu')"), 2000), "Escape did not close the context menu");
  // Middle button: no autoscroll from a tab, the space beside it, or a file tab in Code.
  await page.ev(`(() => { window.__mid = []; window.addEventListener('mousedown', (e) => { if (e.button === 1) window.__mid.push(e.defaultPrevented); });
    const strip = document.createElement('div'); strip.className = 'code-tabs'; strip.id = 'mid-probe'; strip.style.cssText = 'position:fixed;left:400px;top:400px;width:80px;height:30px;z-index:9999';
    document.querySelector('.workspace').append(strip); return true; })()`);
  await press({ x: 440, y: 415 }, "middle");
  await page.ev("document.getElementById('mid-probe').remove(); true");
  await press(await page.ev("(() => { const r = document.querySelector('.tabbar .grow').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()"), "middle");
  await press(await tabPoint("Files"), "middle");
  assert(await page.ev("JSON.stringify(window.__mid) === '[true,true,true]'"), `middle button can autoscroll: ${await page.ev("JSON.stringify(window.__mid)")}`);
  assert(await until(() => page.ev("!document.querySelector('.panel-files') && !!document.querySelector('.panel-reminders')"), 4000), "middle-click did not close the tab");
  await page.ev("window.atomic.commands.run('panel.reopen'); true");
  assert(await until(() => page.ev("document.querySelectorAll('.tabbar .tab').length === 2"), 5000), "could not reopen Files as a tab");
  console.log("ok   Tab right-click menu and middle-click close");

  // Click files tab to switch active tab.
  await page.ev("[...document.querySelectorAll('.tabbar .tab')].find((b) => b.textContent === 'Files').click(); true");
  assert(await until(() => page.ev("[...document.querySelectorAll('.tabbar .tab')].find((b) => b.textContent === 'Files').classList.contains('active')"), 4000), "tab click did not activate Files");

  // Drag reminders tab to drop-float pill!
  const tabEl = await page.ev("(() => { const b = [...document.querySelectorAll('.tabbar .tab')].find((x) => x.textContent === 'To-dos').getBoundingClientRect(); const w = document.querySelector('.workspace').getBoundingClientRect(); return { sx: b.left + b.width/2, sy: b.top + b.height/2, wx: w.left + w.width/2, wy: w.top + 22 }; })()");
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

  // Panel header split/max/close buttons stay hidden until hovering panel top bar, then reveal cleanly and open app popup.
  await page.ev("window.atomic.commands.run('layout.reset'); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-files') && !document.querySelector('.panel-reminders')"), 4000), "layout.reset did not reset");
  await wait(280);
  const shown = (sel) => page.ev(`(() => { const c = getComputedStyle(document.querySelector('${sel}')); return c.display !== 'none' && c.opacity === '1'; })()`);
  assert(await shown(".panel-chat .panel-head .split-tab-btn"), "The new tab button should show without hover");
  assert(await page.ev("getComputedStyle(document.querySelector('.panel-chat .split-right-btn')).display === 'none' && !!document.querySelector('.panel-chat .panel-head .panel-more')"), "Outside Edit layout the chat header should hide the split buttons");
  await page.ev("window.atomic.commands.run('layout.edit'); true");
  const chatHdrBox = await page.ev("(() => { const r = document.querySelector('.panel-chat .panel-head').getBoundingClientRect(); return { x: r.left + r.width/2, y: r.top + r.height/2 }; })()");
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: chatHdrBox.x, y: chatHdrBox.y });
  assert(await until(() => shown(".panel-chat .split-right-btn"), 1500), "Edit layout did not show the split buttons");

  await page.ev("document.querySelector('.panel-chat .split-right-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.bar-list')"), 4000), "Horizontal split button did not open app popup");
  await page.ev("[...document.querySelectorAll('.bar-list li')].find((li) => li.textContent === 'Files').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); true");
  assert(await until(() => page.ev("window.atomic.state.layout.root.dir === 'row' && window.atomic.state.layout.root.children.some((c) => c.app === 'files')"), 4000), "Horizontal split did not open Files to the right");
  await wait(280);
  const filesHdrBox = await page.ev("(() => { const r = document.querySelector('.panel-files .panel-head').getBoundingClientRect(); return { x: r.left + r.width/2, y: r.top + r.height/2 }; })()");
  await page.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: filesHdrBox.x, y: filesHdrBox.y });
  assert(await until(() => page.ev("parseFloat(getComputedStyle(document.querySelector('.panel-files .panel-close-btn')).opacity) > 0.9 && parseFloat(getComputedStyle(document.querySelector('.panel-files button[title=\"Maximise\"]')).opacity) > 0.9"), 1500), "Hovering Files panel top bar did not reveal window controls");
  await page.ev("document.querySelector('.panel-files .split-down-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.bar-list')"), 4000), "Vertical split button did not open app popup");
  await page.ev("[...document.querySelectorAll('.bar-list li')].find((li) => li.textContent === 'To-dos').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); true");
  assert(await until(() => page.ev("window.atomic.state.layout.root.children.some((c) => c.type === 'split' && c.dir === 'column' && c.children.some((k) => k.app === 'reminders'))"), 4000), "Vertical split did not open Reminders below Files");
  // Click + icon on Chat to open Calendar as a tab in the same panel, then click + in tabbar to add Web as a 3rd tab.
  await page.ev("document.querySelector('.panel-chat .split-tab-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.bar-list')"), 4000), "Tab + button did not open app popup");
  // Apps are under category headings, which arrow keys skip and typing removes.
  if (process.env.SHOTS) { await wait(400); writeFileSync(`${process.env.SHOTS}/picker.png`, Buffer.from((await page.send("Page.captureScreenshot", {})).result.data, "base64")); }
  const heads = () => page.ev("[...document.querySelectorAll('.bar-group')].map((e) => e.textContent).join()");
  assert(await heads() === "Assistant,Productivity,Communication,Developer", `wrong app categories: ${await heads()}`);
  const selected = () => page.ev("document.querySelector('.bar-list .sel').textContent");
  assert(await selected() === "Automations", "the first app is not selected");
  for (let i = 0; i < 3; i++) await page.key("ArrowDown");
  assert(await selected() === "Calendar", `arrow keys did not step over the heading: ${await selected()}`);
  await page.ev("(() => { const e = document.querySelector('.bar-input'); e.value = 'term'; e.dispatchEvent(new Event('input')); return true; })()");
  assert(await heads() === "" && await selected() === "Terminal", "typing did not lead with the best match");
  await page.ev("(() => { const e = document.querySelector('.bar-input'); e.value = ''; e.dispatchEvent(new Event('input')); return true; })()");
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
  // Double-clicking a header or a tab maximises, and again restores.
  const dblclick = async (sel) => {
    await wait(400);
    const at = await page.ev(`(() => { const r = document.querySelector('${sel}').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);
    for (const clickCount of [1, 2]) {
      await page.send("Input.dispatchMouseEvent", { type: "mousePressed", ...at, button: "left", clickCount });
      await page.send("Input.dispatchMouseEvent", { type: "mouseReleased", ...at, button: "left", clickCount });
    }
  };
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "files", where: "right" } }) });
  assert(await until(() => page.ev("!!document.querySelector('.panel-files')"), 4000), "Files did not open");
  for (const [sel, what] of [[".panel-files .panel-head .grow", "header"], [".panel-files .panel-head .tab", "single tab"]]) {
    await dblclick(sel);
    assert(await until(() => page.ev("!!document.querySelector('.maximized .panel-files')"), 4000), `double-click on the ${what} did not maximise`);
    await dblclick(`.maximized ${sel}`);
    assert(await until(() => page.ev("!document.querySelector('.maximized')"), 4000), `double-click on the ${what} did not restore`);
  }
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "notes", where: "tab", of: "files" } }) });
  assert(await until(() => page.ev("document.querySelectorAll('.tabbar .tab').length === 2"), 4000), "tab group did not form");
  const filesTab = ".tabbar .tab:not(.active)";
  await dblclick(filesTab);
  assert(await until(() => page.ev("!!document.querySelector('.maximized .panel-files:not(.tab-hidden)')"), 4000), "double-click on an inactive tab did not show and maximise it");
  // A reply that comes in after a newer change must not put the old layout back.
  await page.ev("import('/static/js/layout.js').then((m) => { const s = window.atomic.state; m.applyLayout({ layout: { ...s.layout, maximized: null }, layout_rev: s.layout_rev - 1 }); return true; })");
  assert(await page.ev("!!document.querySelector('.maximized')"), "a late reply undid a newer layout");
  await dblclick(".maximized .tabbar .grow");
  assert(await until(() => page.ev("!document.querySelector('.maximized')"), 4000), "double-click on the tab bar did not restore");
  await page.ev("window.atomic.commands.run('layout.reset'); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-files')"), 4000), "reset after double-click checks failed");
  // The chat closes like any panel, and a new conversation brings it back.
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "files", where: "right" } }) });
  assert(await until(() => page.ev("!!document.querySelector('.panel-files')"), 4000), "Files did not open");
  await page.ev("document.querySelector('.panel-chat .panel-close-btn').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-chat')"), 4000), "Chat did not close");
  await page.ev("window.atomic.commands.run('chat.new'); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-chat .chat-input') && document.activeElement?.classList.contains('chat-input')"), 5000), "New conversation did not reopen and focus the chat");
  await page.ev("window.atomic.commands.run('layout.reset'); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-files')"), 4000), "reset after chat close failed");
  // Closing the sole remaining panel leaves the workspace empty instead of reopening chat.
  await page.ev("document.querySelector('.panel-chat .panel-close-btn').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.panel') && !!document.querySelector('.workspace-empty')"), 4000), "Closing the last panel did not leave the workspace empty");
  await page.ev("document.querySelector('.workspace-empty .primary').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-chat .chat-input')"), 4000), "Open Chat from empty workspace did not reopen chat");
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
  await page.ev("window.atomic.commands.run('layout.edit'); true");
  console.log("ok   Panel header split icons (horizontal, vertical, + tab, tab x vs panel x, whole-panel drag merge)");

  // 2c. Bottom status bar: centered Talk to Atomic + unboxed icon buttons on the right.
  assert(await page.ev("document.querySelectorAll('select').length === 0"), "Native browser <select> elements still present");
  // The bell's list opens above it, on screen. The left button is only there to bring a hidden sidebar back.
  await page.ev("document.querySelector('.status-right .bell-btn').click(); true");
  assert(await page.ev("(() => { const r = document.querySelector('.notif-pop').getBoundingClientRect(); return r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= document.querySelector('.statusbar').getBoundingClientRect().top + 10; })()"), "the notification list is not above the bar, on screen");
  await page.ev("document.querySelector('.status-right .bell-btn').click(); true");
  const sideBtn = () => page.ev("document.querySelector('.status-left .status-side-btn').offsetWidth > 0");
  assert(!await sideBtn(), "the button that shows the sidebar is there while the sidebar is open");
  await page.ev("window.atomic.commands.run('sidebar.toggle'); true");
  assert(await until(sideBtn, 3000), "no button to bring the sidebar back");
  await page.ev("document.querySelector('.status-side-btn').click(); true");
  assert(await until(async () => !await sideBtn(), 3000), "the button did not show the sidebar");
  await page.ev("document.querySelector('.status-search-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.bar-input')"), 3000), "the search button did not open the command bar");
  await page.key("Escape");
  assert(await until(() => page.ev("!document.querySelector('.bar-input')"), 3000), "the command bar did not close");
  assert(await page.ev("document.querySelectorAll('.status-right .status-btn').length === 6 && [...document.querySelectorAll('.status-right .status-btn')].every((el) => !!el.querySelector('svg.icon') && getComputedStyle(el).backgroundColor === 'rgba(0, 0, 0, 0)')"), "Right status bar buttons should be 6 unboxed icons");
  assert(await page.ev("(() => { const sb = document.querySelector('.statusbar').getBoundingClientRect(); const vb = document.querySelector('.statusbar .voice-btn').getBoundingClientRect(); return Math.abs((vb.left + vb.width / 2) - (sb.left + sb.width / 2)) < 16; })()"), "Talk to Atomic button should be centered in the status bar");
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
});
