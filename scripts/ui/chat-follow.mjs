// The chat follows new content, however tall, until the owner scrolls up.
import { assert, until, wait, suite } from "./harness.mjs";

await suite("Chat follows new content", async (page) => {
  const gap = () => page.ev("(() => { const l = document.querySelector('.chat-list'); return Math.round(l.scrollHeight - l.scrollTop - l.clientHeight); })()");
  const top = () => page.ev("Math.round(document.querySelector('.chat-list').scrollTop)");
  const latest = () => page.ev("!document.querySelector('.jump-latest').hidden");
  await page.ev(`(() => { const s = document.createElement('style'); s.textContent = '.chat-list > .msg.user { min-height: 1200px; } .chat-list > .card { min-height: 420px; }'; document.head.append(s); return true; })()`);
  await page.ev("window.atomic.emit('ask', 'write note.txt'); true");
  assert(await until(() => page.ev("!!document.querySelector('.card.waiting')"), 8000), "no approval card");
  await wait(500);
  assert(await gap() < 5 && !(await latest()), `a tall approval card arrived out of sight (${await gap()}px above it)`);
  assert(await page.ev("document.querySelector('.card.waiting .primary').getBoundingClientRect().bottom <= document.querySelector('.chat-foot').getBoundingClientRect().top"), "the message box covers the card's buttons");

  // A longer message makes the box taller; the card stays clear of it.
  await page.ev("(() => { const i = document.querySelector('.chat-input'); i.value = 'a\\n'.repeat(6); i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()");
  await wait(400);
  assert(await gap() < 5, `a taller message box hid the end of the chat (${await gap()}px)`);

  // Reading further up: the answer must not pull the owner down.
  const [x, y] = await page.ev("(() => { const r = document.querySelector('.chat-list').getBoundingClientRect(); return [r.left + r.width / 2, r.top + 80]; })()");
  await page.send("Input.dispatchMouseEvent", { type: "mouseWheel", x, y, deltaX: 0, deltaY: -600 });
  await wait(500);
  const read = await top();
  assert(await latest(), "Latest is missing after scrolling up");
  await page.ev("document.querySelector('.card.waiting .primary').click(); true");
  assert(await until(() => page.ev("document.querySelector('.chat-list').textContent.includes('Saved note.txt successfully.')"), 8000), "no answer after approval");
  await wait(300);
  assert(Math.abs(await top() - read) < 5, `new content moved the chat while reading (${read} to ${await top()})`);
  await page.ev("document.querySelector('.jump-latest').click(); true");
  await wait(200);
  assert(await gap() < 5 && !(await latest()), "Latest did not go to the end");
  console.log("ok   Chat follows tall cards and a growing message box, and stays put while reading further up");
});
