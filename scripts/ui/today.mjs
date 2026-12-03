import { assert, until, suite, PORT } from "./harness.mjs";
import { stubAccounts } from "./stubs.mjs";

await suite("Today view", async (page) => {
  await stubAccounts(page);
  await fetch(`http://127.0.0.1:${PORT}/api/apps/reminders/call/add_todo`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ args: { text: "Water the plants" } }) });
  await page.ev("document.querySelector('.statusbar .status-panel-sel').click(); true");
  await page.ev("document.querySelector('.ui-menu .ui-menu-item[data-value=\"today\"]').click(); true");
  assert(await until(() => page.ev("document.querySelector('.today-reminders')?.textContent.includes('Water the plants')"), 8000), "the to-do did not show");
  assert(await until(() => page.ev("document.querySelector('.today-gmail')?.textContent.includes('Combined Inbox Spec')"), 8000), "unread mail did not show");
  assert(await until(() => page.ev("!document.querySelector('.today-gcal .skel')"), 8000), "events did not load");
  await page.ev("document.querySelector('.today-reminders input[type=checkbox]').click(); true");
  assert(await until(() => page.ev("document.querySelector('.today-reminders').textContent.includes('Nothing to do.')"), 8000), "ticking the to-do did not clear it");
  await page.ev("document.querySelector('.today-ask input').value = 'hello'; document.querySelector('.today-ask button').click(); true");
  assert(await until(() => page.ev("document.querySelector('.chat-list')?.textContent.includes('hello')"), 8000), "the question did not reach the chat");
});
