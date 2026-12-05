// Panels are taken out of the page and put back on every layout change; what was scrolled must stay where it was.
import { PORT, assert, until, suite, wait } from "./harness.mjs";

const STUB = `(() => {
  const orig = window.fetch.bind(window);
  const now = Math.floor(Date.now() / 1000);
  const messages = Array.from({ length: 80 }, (_, i) => ({ id: i + 1, ts: now - (80 - i) * 400, from: 'Priya', text: 'Message ' + (i + 1), out: false, media: '', reply_to: null, mentioned: false }));
  const answers = {
    list_chats: () => [{ id: '10', name: 'Priya', kind: 'private', username: '', unread: 0, mentions: 0, pinned: false, muted: false, can_send: true, last: null }],
    read_chat: () => ({ chat: 'Priya', id: '10', kind: 'private', can_send: true, messages }),
  };
  window.fetch = async (url, opts) => {
    const u = String(url);
    if (!u.startsWith('/api/apps/telegram/call/')) return orig(url, opts);
    return new Response(JSON.stringify({ result: answers[u.split('/').pop()]() }), { status: 200, headers: { 'Content-Type': 'application/json' } });
  };
})(); true`;

await suite("Scroll", async (page) => {
  await page.ev(STUB);
  const op = (name, args) => fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: name, args }) });
  const gap = () => page.ev("(() => { const f = document.querySelector('.panel-telegram .tg-feed'); return f ? Math.round(f.scrollHeight - f.scrollTop - f.clientHeight) : -1; })()");
  const top = () => page.ev("Math.round(document.querySelector('.panel-telegram .tg-feed').scrollTop)");
  await op("open", { app: "telegram", where: "right" });
  assert(await until(() => page.ev("!!document.querySelector('.panel-telegram [data-id=\"10\"]')"), 5000), "chats did not load");
  await page.ev("document.querySelector('.panel-telegram [data-id=\"10\"]').click(); true");
  assert(await until(() => page.ev("document.querySelectorAll('.panel-telegram .tg-row').length === 80"), 5000), "messages did not load");
  await wait(800);   // choosing a chat saves it in the layout, which draws the layout again
  assert(await gap() < 5, `opening a chat did not stay at the latest message (${await gap()}px above it)`);
  await op("open", { app: "notes", where: "down" });
  await wait(900);
  assert(await gap() < 5, `a layout change lost the latest message (${await gap()}px above it)`);
  await page.ev("document.querySelector('.panel-telegram .tg-feed').scrollTop = 300; true");
  await wait(200);
  await op("close", { panel: "notes" });
  await wait(900);
  assert(Math.abs(await top() - 300) < 5, `a layout change lost the reading position (at ${await top()})`);
  console.log("ok   Scroll positions survive layout changes");
});
