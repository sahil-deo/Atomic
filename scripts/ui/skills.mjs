import { assert, until, suite } from "./harness.mjs";

await suite("Skills", async (page) => {
  // Create a skill in Settings, pick it from the / menu in chat, and send it.
  await page.ev("document.querySelector('button[title=\"Settings\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.settings-modal .set-nav')"), 5000), "Settings did not open");
  await page.ev("[...document.querySelectorAll('.set-nav button')].find((b) => b.textContent === 'Personalize').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('[aria-label=\"Skill name\"]')"), 4000), "Skills page did not render");
  await page.ev(`(() => {
    document.querySelector('[aria-label="Skill name"]').value = 'greet';
    document.querySelector('[aria-label="Skill instructions"]').value = 'Say hello.';
    [...document.querySelectorAll('.set-body button')].find((b) => b.textContent === 'Create skill').click();
  })(); true`);
  assert(await until(() => page.ev("[...document.querySelectorAll('.set-body summary')].some((s) => s.textContent === '/greet')"), 4000), "Skill was not saved");
  await page.key("Escape");
  assert(await until(() => page.ev("!document.querySelector('.settings-modal') && window.atomic.state.skills.length === 1"), 4000), "Chat did not learn the skill");
  await page.ev(`(() => {
    const i = document.querySelector('.chat-input');
    i.focus(); i.value = '/gr'; i.setSelectionRange(3, 3); i.dispatchEvent(new Event('input'));
  })(); true`);
  assert(await until(() => page.ev("(document.querySelector('.ui-menu')?.textContent || '').includes('/greet')"), 4000), "The / menu did not offer the skill");
  await page.ev("document.querySelector('.chat-input').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); true");
  assert(await until(() => page.ev("document.querySelector('.chat-input').value === '/greet ' && !document.querySelector('.ui-menu')"), 4000), "Picking did not fill in the skill");
  await page.ev("document.querySelector('.send-btn').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.chat-list')?.textContent || '').includes('Hello from conversation B.')"), 8000), "The skill run did not answer");
  assert(await page.ev("document.querySelector('.chat-list .msg.user').textContent === '/greet'"), "The chat should show what was typed");
  await page.ev("document.querySelector('button[title=\"Settings\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.set-nav button')"), 5000), "Settings did not reopen");
  await page.ev("[...document.querySelectorAll('.set-nav button')].find((b) => b.textContent === 'Personalize').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.set-tabs')"), 5000), "Personalize has no tabs");
  await page.ev("[...document.querySelectorAll('.set-tabs button')].find((b) => b.textContent === 'Memory').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.set-body h3')?.textContent || '').includes('Remembered facts') && !document.querySelector('[aria-label=\"Skill name\"]')"), 4000), "The Memory tab did not render");
  console.log("ok   Skills (create in settings, pick from the / menu, run)");
});
