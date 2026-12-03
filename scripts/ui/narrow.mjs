import { PORT, assert, until, suite } from "./harness.mjs";
import { stubAccounts } from "./stubs.mjs";

await suite("Narrow split", async (page) => {
  await stubAccounts(page);
  // Narrow split workspace responsiveness (3+ columns -> container queries adapt every panel).
  await page.ev("window.atomic.commands.run('layout.reset'); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-github')"), 4000), "layout.reset failed before narrow split check");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "gmail", where: "right" } }) });
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "settings", where: "right", of: "gmail" } }) });
  assert(await until(() => page.ev("!!document.querySelector('.panel-gmail .mail-item') && !!document.querySelector('.panel-settings .set-nav')"), 5000), "3-column split did not render Gmail and Settings");
  assert(await until(() => page.ev("(() => { const gm = document.querySelector('.panel-gmail'); const ml = gm.querySelector('.mail-list'); const mv = gm.querySelector('.mail-view'); const sn = document.querySelector('.panel-settings .set-nav'); return gm.getBoundingClientRect().width < 480 && getComputedStyle(ml).display !== 'none' && getComputedStyle(mv).display === 'none' && getComputedStyle(sn).flexDirection === 'row'; })()"), 3000), "Narrow split did not switch Gmail to single-pane list or Settings nav to horizontal");
  await page.ev("document.querySelector('.panel-gmail .mail-list li').click(); true");
  assert(await until(() => page.ev("(() => { const gm = document.querySelector('.panel-gmail'); const bk = gm.querySelector('.pane-back-btn'); const ml = gm.querySelector('.mail-list'); const mv = gm.querySelector('.mail-view'); return !!bk && getComputedStyle(bk).display !== 'none' && getComputedStyle(ml).display === 'none' && getComputedStyle(mv).display !== 'none'; })()"), 4000), "Clicking email in narrow split did not switch to full-width view with Back button");
  await page.ev("document.querySelector('.panel-gmail .pane-back-btn').click(); true");
  assert(await until(() => page.ev("getComputedStyle(document.querySelector('.panel-gmail .mail-list')).display !== 'none'"), 4000), "Back button in narrow Gmail panel did not return to inbox list");
  console.log("ok   Narrow split responsiveness (container-queried master-detail + compact Settings)");
});
