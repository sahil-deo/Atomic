import { PORT, assert, until, wait, suite } from "./harness.mjs";

const op = (name, args) => fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: name, args }) });

await suite("Approval keys, delete undo, panel sizes, narrow screen", async (page) => {
  const key = (k) => page.ev(`(document.activeElement || document.body).dispatchEvent(new KeyboardEvent('keydown', { key: '${k}', metaKey: navigator.platform.includes('Mac'), ctrlKey: !navigator.platform.includes('Mac'), bubbles: true, cancelable: true })); true`);
  const type = (v) => page.ev(`(() => { const i = document.querySelector('.chat-input'); i.focus(); i.value = ${JSON.stringify(v)}; return true; })()`);
  const waiting = () => page.ev("!!document.querySelector('.card.waiting')");

  await type("write note.txt");
  await page.ev("document.querySelector('.send-btn').click(); true");
  assert(await until(waiting, 8000), "no approval card");

  await type("a draft");
  await key("Backspace");
  await wait(400);
  assert(await waiting(), "delete-line while typing denied the card");

  await type("");
  const conv = await page.ev("window.atomic.state.conversation");
  await page.ev("window.atomic.commands.run('chat.new'); true");
  await wait(300);
  await key("Enter");
  await wait(400);
  assert(await page.ev("window.atomic.state.approvals.some((a) => a.status === 'waiting')"), "a card in another conversation was answered");
  await page.ev(`window.atomic.commands.run('chat.open', { id: ${JSON.stringify(conv)} }); true`);
  assert(await until(waiting, 5000), "card did not come back");
  await type("");
  await key("Enter");
  assert(await until(async () => !(await waiting()), 8000), "shortcut did not approve the visible card");

  console.log("ok   Approval shortcuts need a visible card and leave typing alone");

  await page.ev("window.atomic.commands.run('chat.new'); true");
  await wait(300);
  await type("write note.txt");
  await page.ev("document.querySelector('.send-btn').click(); true");
  assert(await until(waiting, 8000), "no second approval card");
  await page.ev("document.querySelector('.bell-btn').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.notif-card')?.textContent || '').includes('note.txt') && document.querySelector('.bell-count').classList.contains('wait')"), 4000), "bell did not show the waiting approval");
  await page.ev("[...document.querySelectorAll('.notif-card button')].find((b) => b.textContent === 'Deny').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.notif-card') && !!document.querySelector('.chat-list .card.denied') && !window.atomic.state.approvals.length"), 8000), "Deny from the bell did not deny the card");
  await page.ev("document.querySelector('.bell-btn').click(); true");
  // Only the first conversation is wanted below.
  await page.ev(`fetch('/api/conversations/' + window.atomic.state.conversation, { method: 'DELETE' }).then(() => window.atomic.commands.run('chat.open', { id: ${JSON.stringify(conv)} })).then(() => true)`);
  assert(await until(() => page.ev("document.querySelectorAll('.conv-list li').length === 1"), 5000), "second conversation stayed listed");
  console.log("ok   Approvals can be answered from the bell");

  assert(await until(() => page.ev("!!document.querySelector('.conv-del')"), 5000), "no conversation to delete");
  await page.ev("document.querySelector('.conv-del').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.conv-list li')"), 3000), "conversation stayed listed");
  await page.ev("[...document.querySelectorAll('.toast button')].find((b) => b.textContent === 'Undo').click(); true");
  assert(await until(() => page.ev("document.querySelectorAll('.conv-list li').length === 1"), 3000), "Undo did not restore it");
  await page.ev("document.querySelector('.conv-del').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.toast:not(.leaving) .toast-text')"), 2000), "Undo toast did not appear");
  await page.ev("document.querySelector('.toast:not(.leaving) .toast-text').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.toast')"), 1000), "clicking the Undo toast body did not dismiss it early");
  assert(await until(() => fetch(`http://127.0.0.1:${PORT}/api/conversations`).then((r) => r.json()).then((c) => c.length === 0), 12000), "it was never deleted");
  console.log("ok   Conversation delete can be undone, then happens");

  for (const app of ["notes", "reminders", "files", "automations", "telemetry"]) {
    await op("open", { app, where: "right" });
  }
  assert(await until(() => page.ev("!!document.querySelector('.panel-telemetry')"), 6000), "panels did not open");
  await wait(400);
  assert(await page.ev("[...document.querySelectorAll('.panel')].every((p) => p.getBoundingClientRect().width >= (p.classList.contains('panel-chat') ? 338 : 258))"), "a panel was crushed");
  await page.ev("window.atomic.commands.run('layout.reset'); true");
  for (const app of ["notes", "reminders", "files"]) await op("open", { app, where: "right" });
  await wait(600);
  await page.ev("document.querySelector('.statusbar .status-panel-sel').click(); true");
  await page.ev("document.querySelector('.ui-menu .ui-menu-item[data-value=\"automations\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.tabbar .tab') && !!document.querySelector('.panel-automations:not(.tab-hidden)') && !document.querySelector('.panel-chat.tab-hidden')"), 5000), "a panel with no room did not open as a tab");
  console.log("ok   Panels keep a minimum width; extra ones open as tabs");

  const saved = await page.ev("JSON.stringify(window.atomic.state.layout)");
  await page.send("Emulation.setDeviceMetricsOverride", { width: 390, height: 800, deviceScaleFactor: 1, mobile: false });
  assert(await until(() => page.ev("!!document.querySelector('.tabs.compact') && document.querySelectorAll('.panel:not(.tab-hidden)').length === 1"), 4000), "narrow screen did not show one panel");
  assert(await page.ev("getComputedStyle(document.querySelector('.panel-chat .chat-header')).display === 'none' && !!document.querySelector('.composer .chat-model') && !!document.querySelector('.compact .tabbar .chat-new-tab-btn')"), "narrow chat did not keep its composer model picker or new-tab button");
  assert(await until(() => page.ev("getComputedStyle(document.querySelector('.compact .tabbar .panel-more')).opacity === '1'"), 2000), "the panel menu is hidden on a narrow screen");
  await page.ev("[...document.querySelectorAll('.compact .tab')].find((t) => t.textContent === 'Files').click(); true");
  assert(await until(() => page.ev("document.querySelector('.panel-files').getBoundingClientRect().width > 340"), 3000), "tab did not switch");
  await page.ev("window.atomic.commands.run('sidebar.toggle'); true");
  assert(await page.ev("getComputedStyle(document.querySelector('.sidebar')).display === 'block'"), "sidebar cannot be opened when narrow");
  await page.ev("window.atomic.commands.run('sidebar.toggle'); true");
  assert(await page.ev("JSON.stringify(window.atomic.state.layout)") === saved, "narrow view changed the saved layout");
  await page.send("Emulation.clearDeviceMetricsOverride");
  assert(await until(() => page.ev("!document.querySelector('.tabs.compact') && !!document.querySelector('.split-row')"), 4000), "wide layout did not come back");
  assert(await page.ev("!!document.querySelector('.composer .chat-model')"), "the model picker did not stay in the composer");
  console.log("ok   Narrow screen shows one panel at a time without changing the layout");
});
