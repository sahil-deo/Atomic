import { PORT, assert, until, suite } from "./harness.mjs";

await suite("One row for a lone tab and its toolbar", async (page) => {
  const send = (path, method, body) => fetch(`http://127.0.0.1:${PORT}${path}`, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const open = (app, args) => send("/api/layout/op", "POST", { op: "open", args: { app, ...args } });
  const joined = (app) => page.ev(`!!document.querySelector('.panel-${app}.one-row .beside-tab')`);
  await open("reminders", { where: "right" });
  assert(await until(() => page.ev("!!document.querySelector('.panel-reminders .app-toolbar')"), 5000), "to-dos did not open");
  assert(!(await joined("reminders")), "the rows were joined without being asked");
  await send("/api/prefs", "PUT", { theme: { toolbar: "beside" } });
  assert(await until(() => joined("reminders"), 3000), "the toolbar did not join the tab's row");
  assert(await page.ev(`(() => { const p = document.querySelector('.panel-reminders'), head = p.querySelector('.panel-head').getBoundingClientRect(), bar = p.querySelector('.app-toolbar').getBoundingClientRect();
    return head.top >= bar.top && head.bottom <= bar.bottom && p.querySelector('.app-toolbar > input').getBoundingClientRect().left >= head.right; })()`), "the tab covers the toolbar");
  await page.ev("window.atomic.commands.run('layout.edit'), true");
  assert(await until(async () => !(await joined("reminders")), 3000), "Edit layout has no room for its buttons");
  await page.ev("window.atomic.commands.run('layout.edit'), true");
  assert(await until(() => joined("reminders"), 3000), "the rows did not join again after Edit layout");
  await open("notes", { where: "tab", of: "reminders" });
  assert(await until(async () => (await page.ev("document.querySelectorAll('.tabbar .tab').length")) === 2 && !(await joined("reminders")) && !(await joined("notes")), 4000), "two tabs should have their own row");
  await send("/api/layout/op", "POST", { op: "close", args: { panel: "notes" } });
  assert(await until(() => joined("reminders"), 4000), "the rows did not join when one tab was left");
  await send("/api/prefs", "PUT", { theme: { toolbar: "below" } });
  assert(await until(async () => !(await joined("reminders")), 3000), "switching it off did nothing");
  console.log("ok   A lone tab shares its toolbar's row");
});
