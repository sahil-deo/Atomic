import { writeFileSync } from "node:fs";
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
  // Saved drafts: listed by recipient, read in the pane, and sent from there.
  const mailbox = (name) => page.ev(`[...document.querySelectorAll('.panel-gmail .mail-filter-btn')].find((b) => b.textContent === '${name}').click(); true`);
  await mailbox("Drafts");
  assert(await until(() => page.ev("document.querySelector('.panel-gmail .mail-from')?.textContent === 'To: Sam'"), 4000), "Drafts did not list the saved draft by recipient");
  await page.ev("document.querySelector('.panel-gmail .mail-list li').click(); true");
  assert(await until(() => page.ev("document.querySelector('.panel-gmail .mail-body')?.textContent === 'See you at 5'"), 4000), "The draft did not open");
  assert(await page.ev("![...document.querySelectorAll('.panel-gmail .mail-view-head button')].some((b) => ['Reply', 'Archive'].includes(b.textContent))"), "A draft should not offer Reply or Archive");
  if (process.env.SHOT) writeFileSync(process.env.SHOT, Buffer.from((await page.send("Page.captureScreenshot", {})).result.data, "base64"));
  const click = (sel) => page.ev(`document.querySelector('.panel-gmail ${sel}').click(); true`);
  const set = (sel, value) => page.ev(`(() => { const x = document.querySelector('.panel-gmail ${sel}'); x.value = ${JSON.stringify(value)}; x.dispatchEvent(new Event('input', { bubbles: true })); })(); true`);
  const answer = async (label) => {
    assert(await until(() => page.ev("!!document.querySelector('.ui-dialog-overlay')"), 4000), `${label} did not ask first`);
    await page.ev(`[...document.querySelectorAll('.ui-dialog-overlay button')].find((b) => b.textContent === '${label}').click(); true`);
    await until(() => page.ev("!document.querySelector('.ui-dialog-overlay')"), 2000);
  };
  // Deleting one asks first, then it leaves the list.
  await click(".mail-delete-draft");
  await answer("Delete");
  assert(await until(() => page.ev("window.__deletedDraft === 'dm1' && document.querySelector('.panel-gmail .mail-list').textContent === 'No drafts.'"), 4000), "The draft was not deleted");
  // A new message is saved as a draft even without a recipient. Resume draft shows only while one is set aside.
  const resume = "getComputedStyle(document.querySelector('.panel-gmail .mail-resume')).display !== 'none'";
  assert(await page.ev(`!(${resume})`), "Resume draft shows with nothing to resume");
  await page.ev("[...document.querySelectorAll('.panel-gmail .mail-toolbar button')].find((b) => b.textContent === '+ Compose').click(); true");
  await set(".mail-compose-body", "Half a thought");
  await click(".pane-back-btn");
  assert(await until(() => page.ev("!document.querySelector('.panel-gmail .mail-resume').hidden"), 4000), "An unsent message cannot be resumed");
  await click(".mail-resume");
  await click(".mail-save-draft");
  assert(await until(() => page.ev("window.__saveArgs?.body === 'Half a thought' && !window.__saveArgs.id && !document.querySelector('.panel-gmail .mail-compose') && document.querySelector('.panel-gmail .mail-resume').hidden"), 4000), "The new message was not saved as a draft");
  await page.ev("window.__deletedDraft = null; true");
  await mailbox("Drafts");
  assert(await until(() => page.ev("!!document.querySelector('.panel-gmail .mail-item')"), 4000), "Drafts did not list again");
  await click(".mail-list li");
  await until(() => page.ev("!!document.querySelector('.panel-gmail .mail-edit-draft')"), 4000);
  // Editing one: a change is kept while reading other mail, saved to Gmail, and only what changed is sent.
  await click(".mail-edit-draft");
  assert(await until(() => page.ev("document.querySelector('.panel-gmail .mail-compose-body')?.value === 'See you at 5' && document.querySelector('.panel-gmail .mail-compose input').value === 'Sam <sam@example.com>'"), 4000), "The draft did not open for editing");
  await set(".mail-compose-body", "See you at 6");
  await click(".mail-compose .badge button");
  await click(".pane-back-btn");
  assert(await until(() => page.ev("!!document.querySelector('.panel-gmail .mail-edit-draft') && !document.querySelector('.panel-gmail .mail-resume').hidden"), 4000), "Leaving an edited draft did not offer to resume it");
  await click(".mail-edit-draft");
  assert(await until(() => page.ev("document.querySelector('.panel-gmail .mail-compose-body')?.value === 'See you at 6'"), 4000), "The unsaved edit was lost");
  await click(".mail-save-draft");
  assert(await until(() => page.ev("document.querySelector('.panel-gmail .mail-thread .mail-body')?.textContent === 'See you at 6'"), 4000), "The saved draft was not shown");
  assert(await page.ev("window.__saveArgs.id === 'dm1' && window.__saveArgs.html === null && window.__saveArgs.remove[0].filename === 'map.pdf'"), "The edit was not saved as made");
  // A formatted draft is edited as it looks; changing only the subject leaves the text alone.
  await page.ev("window.__savedDraft = null; window.__richDraft = '<p>See <b>you</b> at 5</p>'; document.querySelector('.panel-gmail .mail-list li').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-gmail .mail-thread iframe')"), 4000), "The formatted draft did not open");
  const frameText = "document.querySelector('.panel-gmail .mail-compose-html')?.contentDocument?.body";
  await click(".mail-edit-draft");
  assert(await until(() => page.ev(`${frameText}?.isContentEditable && ${frameText}.textContent === 'See you at 5'`), 4000), "The formatted draft is not editable");
  if (process.env.SHOT_EDIT) writeFileSync(process.env.SHOT_EDIT, Buffer.from((await page.send("Page.captureScreenshot", {})).result.data, "base64"));
  await set(".mail-compose input:nth-of-type(3)", "New plans");
  await click(".mail-save-draft");
  assert(await until(() => page.ev("window.__saveArgs.subject === 'New plans' && window.__saveArgs.html === null && window.__saveArgs.body === null && !document.querySelector('.panel-gmail .mail-compose')"), 4000), "Changing the subject touched the text");
  await until(() => page.ev("!!document.querySelector('.panel-gmail .mail-edit-draft')"), 4000);
  await click(".mail-edit-draft");
  await until(() => page.ev(`!!${frameText}?.isContentEditable`), 4000);
  await page.ev(`document.querySelector('.panel-gmail .mail-compose-html').contentDocument.body.querySelector('b').textContent = 'all'; true`);
  await click(".pane-back-btn");
  await until(() => page.ev("!!document.querySelector('.panel-gmail .mail-edit-draft')"), 4000);
  await click(".mail-resume");
  assert(await until(() => page.ev(`${frameText}?.textContent === 'See all at 5'`), 4000), "The unsaved formatted edit was lost");
  await click(".mail-save-draft");
  assert(await until(() => page.ev("window.__saveArgs.html === '<p>See <b>all</b> at 5</p>'"), 4000), "The formatted edit was not saved");
  await until(() => page.ev("!!document.querySelector('.panel-gmail .mail-send-draft')"), 4000);
  await page.ev("document.querySelector('.panel-gmail .mail-send-draft').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.ui-dialog-overlay')"), 4000), "Sending a draft did not ask first");
  await page.ev("[...document.querySelectorAll('.ui-dialog-overlay button')].find((b) => b.textContent === 'Send').click(); true");
  assert(await until(() => page.ev("window.__sentDraft === 'dm2' && document.querySelector('.panel-gmail .mail-list').textContent === 'No drafts.'"), 4000), "The draft was not sent");
  await mailbox("Inbox");
  assert(await until(() => page.ev("document.querySelectorAll('.panel-gmail .mail-subj').length === 2"), 4000), "Inbox did not come back");
  console.log("ok   Gmail drafts");
  // A list folded away while reading comes back when nothing is open, and folds again with the next email.
  const op = (name, args) => fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: name, args }) });
  await op("maximize", { panel: "gmail" });
  const listShown = "getComputedStyle(document.querySelector('.panel-gmail .mail-list')).display !== 'none'";
  await click(".mail-list li");
  assert(await until(() => page.ev("document.querySelector('.panel-gmail .pane-toggle')?.offsetWidth > 0"), 4000), "No strip to fold the list with");
  await click(".pane-toggle");
  assert(await until(() => page.ev(`!(${listShown})`), 4000), "The list did not fold");
  await click(".mail-view-head .icon-btn");
  assert(await until(() => page.ev(`${listShown} && document.querySelector('.panel-gmail .mail-list').offsetWidth === document.querySelector('.panel-gmail .mail-main').clientWidth`), 4000), "With no email open the list does not fill the panel");
  if (process.env.SHOT_LIST) writeFileSync(process.env.SHOT_LIST, Buffer.from((await page.send("Page.captureScreenshot", {})).result.data, "base64"));
  await click(".mail-list li");
  assert(await until(() => page.ev(`!(${listShown})`), 4000), "The fold was forgotten");
  assert(await page.ev(`!(${resume})`), "Resume draft stayed after everything was sent");
  await click(".pane-toggle");
  // A width the owner dragged applies beside an email, not to the list on its own.
  await page.ev("(() => { const m = document.querySelector('.panel-gmail .mail-main'); m.style.setProperty('--list-w', '260px'); m.classList.add('side-sized'); })(); true");
  assert(await until(() => page.ev("document.querySelector('.panel-gmail .mail-list').offsetWidth === 260"), 4000), "The dragged width was not used");
  await click(".mail-view-head .icon-btn");
  assert(await until(() => page.ev("document.querySelector('.panel-gmail .mail-list').offsetWidth === document.querySelector('.panel-gmail .mail-main').clientWidth"), 4000), "A dragged width left a gap");
  if (process.env.SHOT_LIST) writeFileSync(process.env.SHOT_LIST, Buffer.from((await page.send("Page.captureScreenshot", {})).result.data, "base64"));
  await op("maximize", {});
  console.log("ok   Gmail list folding");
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
