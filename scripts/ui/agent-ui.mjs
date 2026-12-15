import { PORT, assert, until, suite } from "./harness.mjs";

await suite("Agent UI control", async (page) => {
  // Agent UI control: open/focus hidden tab, maximize app, close all other panels except app.
  await page.ev("window.atomic.commands.run('chat.new'); true");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "files", where: "right" } }),
  });
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "reminders", where: "tab", of: "files" } }),
  });
  assert(await until(() => page.ev("document.querySelector('.panel-files')?.classList.contains('tab-hidden')"), 4000), "Files tab did not hide behind Reminders");
  await page.ev("window.atomic.emit('ask', 'focus the files panel'); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-files.focused') && !document.querySelector('.panel-files').classList.contains('tab-hidden') && !window.atomic.state.running[window.atomic.state.conversation]"), 5000), "Agent did not focus Files and unhide its tab");
  await page.ev("window.atomic.emit('ask', 'maximize the files panel'); true");
  assert(await until(() => page.ev("!!document.querySelector('.maximized .panel-files') && !window.atomic.state.running[window.atomic.state.conversation]"), 5000), "Agent did not maximize Files panel");
  await page.ev("window.atomic.emit('ask', 'close all other panels except files'); true");
  assert(await until(() => page.ev("!document.querySelector('.maximized') && !!document.querySelector('.panel-files') && !!document.querySelector('.panel-chat') && !document.querySelector('.panel-reminders') && !document.querySelector('.panel-gcal') && !window.atomic.state.running[window.atomic.state.conversation]"), 5000), "Agent did not close all other panels except Files and Chat");
  console.log("ok   Agent UI control (focus tab, maximize, close other panels except target)");
});
