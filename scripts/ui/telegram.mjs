import { writeFileSync } from "node:fs";
import { PORT, assert, until, suite, wait } from "./harness.mjs";

const STUB = `(() => {
  const orig = window.fetch.bind(window);
  window.__tgSent = [];
  const now = Math.floor(Date.now() / 1000);
  const msg = (id, ago, from, text, extra = {}) => ({ id, ts: now - ago, from, text, out: from === 'You', media: '', reply_to: null, mentioned: false, ...extra });
  const history = [
    msg(1, 90000, 'Priya Shah', 'Are we still on for Saturday?'),
    msg(2, 89900, 'You', 'Yes. I will book the table.'),
    msg(3, 4000, 'Priya Shah', 'Great. Menu is at https://example.com/menu', { reply_to: 2 }),
    msg(4, 3900, 'Priya Shah', '', { media: 'Photo' }),
    msg(5, 600, 'Priya Shah', 'Can you make it 8 pm instead of 7? Sam is running late from work.'),
  ];
  const chat = (id, name, kind, ago, text, extra = {}) => ({ id, name, kind, username: '', unread: 0, mentions: 0, pinned: false, muted: false, can_send: true, last: { id: 9, ts: now - ago, out: false, text }, ...extra });
  const chats = [
    chat('1', 'Saved Messages', 'saved', 200000, 'Passport renewal checklist', { pinned: true }),
    chat('10', 'Priya Shah', 'private', 600, 'Can you make it 8 pm instead of 7?', { unread: 2, username: 'priya' }),
    chat('11', 'Weekend Trek', 'group', 3000, 'Sam: weather looks clear', { unread: 14, mentions: 1 }),
    chat('12', 'Tech Daily', 'channel', 8000, 'Five things that shipped this week', { unread: 120, muted: true, can_send: false }),
    chat('13', 'Dad', 'private', 90000, 'Call me when free'),
  ];
  const answers = {
    list_chats: () => chats,
    read_chat: (a) => { const c = chats.find((x) => x.id === a.chat); return { chat: c.name, id: c.id, kind: c.kind, can_send: c.can_send, messages: history }; },
    load_older: () => ({ messages: [] }),
    search_messages: () => [{ ...history[0], chat: 'Priya Shah', chat_id: '10' }],
    send_message: (a) => { window.__tgSent.push(a); return { sent_to: 'Priya Shah' }; },
    reply_message: (a) => { window.__tgSent.push(a); return { sent_to: 'Priya Shah' }; },
  };
  window.fetch = async (url, opts) => {
    const u = String(url);
    if (!u.startsWith('/api/apps/telegram/call/')) return orig(url, opts);
    const result = answers[u.split('/').pop()](JSON.parse(opts?.body || '{}').args || {});
    return new Response(JSON.stringify({ result }), { status: 200, headers: { 'Content-Type': 'application/json' } });
  };
})(); true`;

await suite("Telegram", async (page) => {
  await page.ev(STUB);
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "telegram", where: "right" } }),
  });
  const has = (sel, text) => until(() => page.ev(`(document.querySelector('.panel-telegram ${sel}')?.textContent || '').includes(${JSON.stringify(text)})`), 5000);
  const click = (sel) => page.ev(`document.querySelector('.panel-telegram ${sel}').click(); true`);
  const shot = async (name) => {
    if (!process.env.SHOTS) return;
    await wait(500);
    writeFileSync(`${process.env.SHOTS}/${name}.png`, Buffer.from((await page.send("Page.captureScreenshot", {})).result.data, "base64"));
  };
  assert(await has(".tg-list", "Weekend Trek"), "chats did not load");
  await click('[data-id="10"]');
  assert(await has(".tg-feed", "8 pm"), "messages did not load");
  assert(await has(".tg-quote", "book the table"), "reply quote missing");
  await shot("chat");
  await click(".tg-row:last-child .tg-reply");
  assert(await has(".tg-replying", "Replying to Priya Shah"), "reply bar missing");
  await page.ev("(() => { const t = document.querySelector('.panel-telegram .tg-composer textarea'); t.value = '8 works'; t.dispatchEvent(new Event('input')); t.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })); return true; })()");
  assert(await until(() => page.ev("window.__tgSent.length === 1 && window.__tgSent[0].message_id === 5"), 4000), "reply was not sent");
  await click('[data-filter="channel"]');
  assert(await page.ev("document.querySelectorAll('.panel-telegram .tg-chat').length === 1"), "channel filter did not narrow the list");
  await click('[data-id="12"]');
  assert(await has(".tg-readonly", "Only admins"), "channel should be read only");
  await click('[data-filter="all"]');
  await page.ev("(() => { const s = document.querySelector('.panel-telegram .tg-search'); s.value = 'saturday'; s.dispatchEvent(new Event('input')); s.form.requestSubmit(); return true; })()");
  assert(await has(".tg-results", "Saturday"), "search results missing");
  await shot("search");
  await click(".tg-result");
  assert(await has(".tg-head", "Priya Shah"), "a result did not open its chat");
  if (process.env.SHOTS) {
    await page.ev("document.documentElement.dataset.theme = 'dark'; true");
    await shot("dark");
  }
  console.log("ok   Telegram list, filters, replies, read-only channels, search");
});
