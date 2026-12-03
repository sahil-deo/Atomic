import { PORT, assert, until, suite } from "./harness.mjs";

await suite("Settings", async (page) => {
  // Settings: the gear button opens the dialog; model profile overrides and a custom shortcut are saved.
  await page.ev("document.querySelector('button[title=\"Settings\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.settings')"), 5000), "Settings did not open via gear button");
  await page.ev("[...document.querySelectorAll('.set-nav button')].find((b) => b.textContent === 'Models').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('input[data-override=\"context\"]')"), 4000), "Models override inputs missing");
  await page.ev(`(() => {
    const body = document.querySelector('.set-body');
    const editBtn = [...body.querySelectorAll('button')].find((b) => b.textContent === 'Edit');
    editBtn.click();
    const ov = body.querySelector('input[data-override="context"]');
    ov.value = '8192';
    [...body.querySelectorAll('button')].find((b) => b.textContent === 'Save model').click();
  })(); true`);
  assert(await until(async () => {
    const s = await (await fetch(`http://127.0.0.1:${PORT}/api/settings`)).json();
    return s.models.saved.mock?.overrides?.context === 8192;
  }, 5000), "Model profile override was not saved");

  await page.ev("[...document.querySelectorAll('.set-nav button')].find((b) => b.textContent === 'Shortcuts').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.set-body')?.textContent || '').includes('Leader key')"), 4000), "Shortcuts settings tab did not render");
  await page.ev(`(() => {
    const rows = [...document.querySelectorAll('.set-table tr')];
    const themeRow = rows.find((r) => r.textContent.includes('theme.toggle'));
    themeRow.querySelector('input').value = 'alt+t';
    [...document.querySelectorAll('.set-body button')].find((b) => b.textContent === 'Save shortcuts').click();
  })(); true`);
  assert(await until(() => page.ev("window.atomic.state.prefs.keys['alt+t'] === 'theme.toggle'"), 4000), "Custom shortcut did not save");
  await page.key("Escape");
  assert(await until(() => page.ev("!document.querySelector('.settings-modal')"), 4000), "Settings dialog did not close on Escape");
  await page.ev("document.activeElement?.blur?.(); true");
  // Trigger Alt+t (modifiers: 1 in CDP) and verify theme switches!
  const themeBefore = await page.ev("document.documentElement.dataset.theme || ''");
  await page.send("Input.dispatchKeyEvent", { type: "rawKeyDown", key: "t", code: "KeyT", modifiers: 1 });
  await page.send("Input.dispatchKeyEvent", { type: "keyUp", key: "t", code: "KeyT", modifiers: 1 });
  assert(await until(async () => (await page.ev("document.documentElement.dataset.theme || ''")) !== themeBefore, 4000), "Custom shortcut alt+t did not toggle theme");
  console.log("ok   Settings model overrides & custom shortcuts");
});
