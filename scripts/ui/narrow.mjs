import { writeFileSync } from "node:fs";
import { PORT, assert, until, suite, wait } from "./harness.mjs";
import { stubAccounts } from "./stubs.mjs";

await suite("Narrow split", async (page) => {
  await stubAccounts(page);
  // Narrow split workspace responsiveness (3+ columns -> container queries adapt every panel).
  await page.ev("window.atomic.commands.run('layout.reset'); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-github')"), 4000), "layout.reset failed before narrow split check");
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "gmail", where: "right" } }) });
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "notes", where: "right", of: "gmail" } }) });
  assert(await until(() => page.ev("!!document.querySelector('.panel-gmail .mail-item') && !!document.querySelector('.panel-notes .panel-body')"), 5000), "3-column split did not render Gmail and Notes");
  assert(await until(() => page.ev("(() => { const gm = document.querySelector('.panel-gmail'); const ml = gm.querySelector('.mail-list'); const mv = gm.querySelector('.mail-view'); return gm.getBoundingClientRect().width < 480 && getComputedStyle(ml).display !== 'none' && getComputedStyle(mv).display === 'none'; })()"), 3000), "Narrow split did not switch Gmail to single-pane list");
  await page.ev("document.querySelector('.panel-gmail .mail-list li').click(); true");
  assert(await until(() => page.ev("(() => { const gm = document.querySelector('.panel-gmail'); const bk = gm.querySelector('.pane-back-btn'); const ml = gm.querySelector('.mail-list'); const mv = gm.querySelector('.mail-view'); return !!bk && getComputedStyle(bk).display !== 'none' && getComputedStyle(ml).display === 'none' && getComputedStyle(mv).display !== 'none'; })()"), 4000), "Clicking email in narrow split did not switch to full-width view with Back button");
  await page.ev("document.querySelector('.panel-gmail .pane-back-btn').click(); true");
  assert(await until(() => page.ev("getComputedStyle(document.querySelector('.panel-gmail .mail-list')).display !== 'none'"), 4000), "Back button in narrow Gmail panel did not return to inbox list");
  console.log("ok   Narrow split responsiveness (container-queried master-detail)");

  // The bottom bar's buttons never overlap or run off it, with the sidebar open or hidden.
  for (const hidden of [false, true]) {
    if (hidden) {
      await page.send("Emulation.clearDeviceMetricsOverride", {});   // on a narrow window the sidebar is a drawer instead
      await wait(400);
      await page.ev("window.atomic.commands.run('sidebar.toggle'); true");
      assert(await until(() => page.ev("document.body.classList.contains('hide-sidebar') && document.querySelector('.status-side-btn').offsetWidth > 0"), 3000), "the sidebar did not hide");
    }
    for (const width of [1400, 900, 721, 390, 340]) {
      await page.send("Emulation.setDeviceMetricsOverride", { width, height: 800, deviceScaleFactor: 1, mobile: false });
      await wait(400);
      const bad = await page.ev(`(() => {
        const bar = document.querySelector('.statusbar').getBoundingClientRect();
        const r = [...document.querySelectorAll('.statusbar button, .status-dot, .status-conn')].map((e) => [e.title || e.className, e.getBoundingClientRect()]).filter(([, b]) => b.width).sort((a, b) => a[1].left - b[1].left);
        return r.filter(([, b], i) => b.left < bar.left || b.right > bar.right || (i && b.left < r[i - 1][1].right - 1)).map(([n]) => n).join(", ");
      })()`);
      if (process.env.SHOTS) writeFileSync(`${process.env.SHOTS}/bar-${hidden ? "hidden" : "open"}-${width}.png`, Buffer.from((await page.send("Page.captureScreenshot", {})).result.data, "base64"));
      assert(!bad, `the bottom bar is crowded at ${width}px: ${bad}`);
    }
  }
  console.log("ok   Bottom bar fits every width");
});
