import { PORT, assert, until, suite } from "./harness.mjs";
import { stubAccounts } from "./stubs.mjs";

await suite("Calendar", async (page) => {
  // Calendar UI: Month & Agenda views, + New event, clicking an event for details and editing.
  await stubAccounts(page);
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "gcal", where: "right" } }),
  });
  assert(await until(() => page.ev("!!document.querySelector('.panel-gcal .cal-pill')"), 5000), "Calendar panel did not render event");
  // Verify Week view cards fit their day columns cleanly and show colored .acct-dot circles (without tinting cards).
  assert(await page.ev("[...document.querySelectorAll('.panel-gcal .cal-day-items')].every((d) => d.scrollWidth <= d.clientWidth + 1) && [...document.querySelectorAll('.panel-gcal .cal-pill')].every((c) => c.scrollWidth <= c.clientWidth + 1)"), "Calendar week view event cards overflowed or clipped horizontally");
  assert(await page.ev("(() => { const cs = [...document.querySelectorAll('.panel-gcal .cal-pill .acct-dot')].map((d) => getComputedStyle(d).getPropertyValue('--acct-color').trim()); return cs.some((v) => v) && new Set(cs).size >= 2; })()"), "Calendar account colors were not restricted to .acct-dot circle indicators");
  // Verify Calendar hides account bar/dropdown from main toolbar, and provides combined account toggles via its app settings modal.
  assert(await page.ev("!document.querySelector('.panel-gcal select[aria-label=\"Account\"]') && !document.querySelector('.panel-gcal .acct-bar') && !!document.querySelector('.panel-gcal .cal-acct-btn')"), "Calendar toolbar should have gear button instead of account dropdown or inline bar");
  await page.ev("document.querySelector('.panel-gcal [data-m=\"agenda\"]').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-gcal .cal-agenda')?.textContent || '').includes('Work Standup') && (document.querySelector('.panel-gcal .cal-agenda')?.textContent || '').includes('From AI-Generated')"), 4000), "Combined calendar did not show events from both accounts");
  // Open Calendar account settings modal -> toggle work account off -> Work Standup disappears -> toggle back on -> closes modal.
  await page.ev("document.querySelector('.panel-gcal .cal-acct-btn').click(); true");
  assert(await until(() => page.ev("document.querySelectorAll('.app-acct-modal .acct-switch.active').length === 2"), 4000), "Calendar account settings modal did not show 2 active account switches");
  await page.ev("document.querySelector('.app-acct-modal .acct-switch[data-account=\"work@example.com\"]').click(); true");
  assert(await until(() => page.ev("!(document.querySelector('.panel-gcal .cal-agenda')?.textContent || '').includes('Work Standup') && (document.querySelector('.panel-gcal .cal-agenda')?.textContent || '').includes('From AI-Generated')"), 4000), "Toggling work account off in Calendar settings did not filter calendar events");
  await page.ev("document.querySelector('.app-acct-modal .acct-switch[data-account=\"work@example.com\"]').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-gcal .cal-agenda')?.textContent || '').includes('Work Standup')"), 4000), "Toggling work account back on did not restore combined events");
  await page.ev("document.querySelector('.app-acct-modal .primary').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.app-acct-modal')"), 4000), "Calendar account settings modal did not close");
  await page.ev("document.querySelector('.panel-gcal [data-m=\"month\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-gcal .cal-month') && document.querySelectorAll('.panel-gcal .cal-day').length >= 28"), 4000), "Month view did not render");
  assert(await page.ev("[...document.querySelectorAll('.panel-gcal .cal-more')].some((b) => /\\+\\d more/.test(b.textContent) && b.style.display !== 'none')"), "Month view did not collapse combined overflow events into +N more");
  assert(await page.ev("document.querySelectorAll('.panel-gcal .cal-span').length >= 1 && ![...document.querySelectorAll('.panel-gcal .cal-pill-title')].some((t) => t.textContent === 'Team offsite' && !t.closest('.cal-span'))"), "Multi-day event was not drawn as one bar across days");
  await page.ev("document.querySelector('.panel-gcal [data-m=\"agenda\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-gcal .cal-agenda-row')"), 4000), "Agenda view did not render");
  assert(await page.ev("document.querySelector('.panel-gcal .cal-agenda-loc')?.textContent === 'Map link' && document.querySelector('.panel-gcal .cal-agenda-title').getBoundingClientRect().width > 180"), "Agenda title squished or map URL not shortened");
  // Click event -> check details modal is unclipped -> click Edit -> save changes.
  await page.ev("[...document.querySelectorAll('.panel-gcal .cal-agenda-row')].find((r) => r.textContent.includes('From AI-Generated')).click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-gcal .cal-detail')?.textContent || '').includes('Review mocks')"), 4000), "Clicking event did not open details");
  assert(await page.ev("(() => { const p = document.querySelector('.panel-gcal').getBoundingClientRect(); const d = document.querySelector('.panel-gcal .cal-detail').getBoundingClientRect(); return d.left >= p.left && d.right <= p.right && d.width >= 260; })()"), "Calendar detail modal is clipped");
  await page.ev("[...document.querySelectorAll('.panel-gcal .cal-detail button')].find((b) => b.textContent === 'Edit').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-gcal .cal-form')"), 4000), "Edit form did not open");
  await page.ev(`(() => {
    const f = document.querySelector('.panel-gcal .cal-form');
    f.querySelector('input').value = 'Design Sync v2';
    f.querySelector('button[type="submit"]').click();
  })(); true`);
  assert(await until(() => page.ev("(document.querySelector('.panel-gcal .cal-detail')?.textContent || '').includes('Design Sync v2')"), 4000), "Edited event did not update details");
  // Click + New event -> create event.
  await page.ev("document.querySelector('.panel-gcal .cal-new-btn').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-gcal .cal-form')"), 4000), "+ New event form did not open");
  await page.ev(`(() => {
    const f = document.querySelector('.panel-gcal .cal-form');
    f.querySelector('input').value = 'Coffee Chat';
    f.querySelector('button[type="submit"]').click();
  })(); true`);
  assert(await until(() => page.ev("(document.querySelector('.panel-gcal .cal-agenda')?.textContent || '').includes('Coffee Chat')"), 4000), "Created event did not appear in Calendar");
  console.log("ok   Calendar combined accounts toggles, Month & Agenda views, + New event, details & edit");
});
