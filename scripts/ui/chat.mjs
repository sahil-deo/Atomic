import { assert, until, wait, suite } from "./harness.mjs";

await suite("Concurrent conversations", async (page) => {
  // Concurrent conversations + replay on switching back.
  await page.ev("window.atomic.emit('ask', 'write note.txt'); true");
  assert(await until(() => page.ev("!!document.querySelector('.card.waiting')"), 8000), "approval card did not appear in Conv A");
  const convA = await page.ev("window.atomic.state.conversation");

  await page.ev("window.atomic.commands.run('chat.new'); true");
  await wait(150);
  await page.ev("window.atomic.emit('ask', 'say hello in B'); true");
  // While Conv B is running (mock waits 500ms), verify Conv A shows approve badge in sidebar and Conv B has a running status.
  assert(await until(() => page.ev("document.querySelectorAll('.conv-list li').length === 2"), 5000), "two conversations not listed");
  assert(await page.ev("!!document.querySelector('.conv-list .badge.wait')"), "waiting approval badge missing for Conv A");
  assert(await until(() => page.ev("(document.querySelector('.chat-list')?.textContent || '').includes('Hello from conversation B.')"), 8000), "Conv B did not complete");

  // Switch back to Conv A and verify replay shows the waiting approval card!
  await page.ev(`window.atomic.emit('open-conversation', ${JSON.stringify(convA)}); true`);
  assert(await until(() => page.ev("!!document.querySelector('.card.waiting')"), 5000), "approval card was not replayed when switching back to Conv A");
  await page.ev("document.querySelector('.card.waiting .primary').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.chat-list')?.textContent || '').includes('Saved note.txt successfully.')"), 8000), "Conv A did not finish after approval");
  console.log("ok   Concurrent conversations + replay on switch back");
});
