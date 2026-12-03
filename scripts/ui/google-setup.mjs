import { assert, until, suite } from "./harness.mjs";

await suite("Google setup", async (page) => {
  await page.ev("document.querySelector('button[title=\"Settings\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.settings-modal .set-nav')"), 5000), "Settings did not open");
  await page.ev("[...document.querySelectorAll('.set-nav button')].find((b) => b.textContent === 'Accounts').click(); true");
  assert(await until(() => page.ev("document.querySelectorAll('.google-setup[open] .setup-steps > li').length === 6"), 5000), "The checklist did not open for a new setup");
  const add = "[...document.querySelectorAll('.set-body button')].find((b) => b.textContent === 'Add a Google account')";
  assert(await page.ev(`${add}.disabled`), "Sign-in should wait for a client");
  // Import a client file the way choosing one in the file picker would.
  await page.ev(`(() => {
    const input = document.querySelector('[aria-label="Google client file"]');
    const data = new DataTransfer();
    data.items.add(new File([JSON.stringify({ installed: { client_id: 'test-id', client_secret: 'test-secret' } })], 'client.json'));
    input.files = data.files;
    input.dispatchEvent(new Event('change'));
  })(); true`);
  assert(await until(() => page.ev(`!!document.querySelector('.google-setup:not([open])') && !${add}.disabled`), 5000), "Importing the file did not enable sign-in");
  console.log("ok   Google setup checklist and client file import");
});
