import { PORT, assert, until, suite } from "./harness.mjs";
import { stubAccounts } from "./stubs.mjs";

await suite("Gmail", async (page) => {
  await stubAccounts(page);
  // Gmail combined inbox + account toggles inside app settings (clean main toolbar, no dropdown or inline toggle strip).
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "gmail", where: "right" } }),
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
  assert(await until(() => page.ev("!!document.querySelector('.settings-modal')"), 4000), "Settings did not open");
  await page.ev("[...document.querySelectorAll('.set-nav button')].find((b) => b.textContent === 'Apps').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('input[data-app-account=\"gmail:me@example.com\"]') && !document.querySelector('input[data-app-account=\"gmail:me@example.com\"]').checked"), 4000), "Settings -> Apps did not reflect Gmail account toggle state");
  console.log("ok   Gmail combined inbox & app settings account toggles");
});
