import { PORT, assert, until, suite } from "./harness.mjs";

await suite("Settings", async (page) => {
  // Settings: the gear button opens the dialog; model profile overrides and a custom shortcut are saved.
  await page.ev("document.querySelector('button[title=\"Settings\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.settings')"), 5000), "Settings did not open via gear button");
  const click = (sel, name) => page.ev(`[...document.querySelectorAll('${sel} button')].find((b) => b.textContent === '${name}').click(); true`);
  const shows = (text) => until(() => page.ev(`(document.querySelector('.set-body')?.textContent || '').includes('${text}')`), 4000);
  for (const [section, tab, text] of [["General", "Server", "Address to listen on"], ["General", "Shared folders", "Save folders"], ["Accounts", "Slack", "User Token Scopes"], ["Accounts", "GitHub", "fine-grained"], ["Personalize", "Approvals", "Always allowed"]]) {
    await click(".set-nav", section);
    assert(await until(() => page.ev(`[...document.querySelectorAll('.set-tabs button')].some((b) => b.textContent === '${tab}')`), 4000), `${section} has no ${tab} tab`);
    await click(".set-tabs", tab);
    assert(await shows(text), `${section} → ${tab} did not render`);
  }
  await click(".set-nav", "Notifications");
  assert(await until(() => page.ev("!!document.querySelector('.notify-row[data-app=telegram] .ui-select')"), 4000), "Notification rows missing");
  await page.ev("document.querySelector('.notify-row[data-app=telegram] .ui-select').click(); true");
  await page.ev("document.querySelector('.ui-menu [data-value=off]').click(); true");
  assert(await until(async () => (await (await fetch(`http://127.0.0.1:${PORT}/api/settings`)).json()).notifications.apps.telegram === "off", 5000), "Notification choice was not saved");

  await page.ev("document.querySelector('[data-sound] .ui-select').click(); true");
  await page.ev("document.querySelector('.ui-menu [data-value=ping]').click(); true");
  assert(await until(async () => (await (await fetch(`http://127.0.0.1:${PORT}/api/settings`)).json()).notifications.sound === "ping", 5000), "Notification sound was not saved");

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
    const input = themeRow.querySelector('input');
    input.value = 'alt+t';
    input.dispatchEvent(new Event('change'));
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
  // Settings reopens where it was left, and typed text survives a change of page.
  await page.ev("document.querySelector('button[title=\"Settings\"]').click(); true");
  assert(await until(() => page.ev("document.querySelector('.set-nav button.active')?.textContent === 'Shortcuts'"), 4000), "Settings did not reopen on Shortcuts");
  const nav = (name) => page.ev(`[...document.querySelectorAll('.set-nav button')].find((b) => b.textContent === '${name}').click(); true`);
  await nav("General");
  assert(await until(() => page.ev("[...document.querySelectorAll('.set-tabs button')].some((b) => b.textContent === 'Shared folders')"), 4000), "General has no tabs");
  await page.ev("[...document.querySelectorAll('.set-tabs button')].find((b) => b.textContent === 'Shared folders').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.set-body textarea')"), 4000), "no folders box");
  await page.ev("(() => { const t = document.querySelector('.set-body textarea'); t.value = '/tmp/draft'; t.dispatchEvent(new Event('input', { bubbles: true })); })(); true");
  await nav("Apps");
  await nav("General");
  assert(await until(() => page.ev("document.querySelector('.set-body textarea')?.value === '/tmp/draft'"), 4000), "Typed text was lost");
  console.log("ok   Settings model overrides & custom shortcuts");
});
