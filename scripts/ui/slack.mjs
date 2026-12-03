import { writeFileSync } from "node:fs";
import { PORT, assert, until, suite, wait } from "./harness.mjs";

const STUB = `(() => {
  const orig = window.fetch.bind(window);
  window.__slackSent = [];
  const msg = (ts, from, time, text, extra = {}) => ({ ts, from, time, text, day: 'Tuesday, 01 December', when: 'Tue 01 Dec ' + time, replies: 0, mentions: [], ...extra });
  const history = [
    msg('100', 'Priya Shah', '09:12', 'Morning! The build is green.'),
    msg('160', 'Priya Shah', '09:13', 'Notes are at https://example.com/notes'),
    msg('900', 'Sam Lee', '09:40', '@Priya Shah can you review the release PR today?', { replies: 3, mentions: ['Priya Shah'] }),
  ];
  const answers = {
    list_channels: () => [{ id: 'C1', name: 'general', kind: 'channel' }, { id: 'C2', name: 'design', kind: 'channel' }, { id: 'D1', name: 'Priya Shah', kind: 'dm' }],
    list_people: () => [{ id: 'U2', name: 'Priya Shah', real_name: 'Priya Shah', handle: 'priya' }, { id: 'U3', name: 'Sam Lee', real_name: 'Sam Lee', handle: 'sam' }],
    read_channel: () => ({ channel: '#general', id: 'C1', messages: history }),
    read_thread: () => ({ channel: '#general', id: 'C1', messages: history.slice(2) }),
    send_message: (a) => { window.__slackSent.push(a); return { sent_to: '#general' }; },
  };
  window.fetch = async (url, opts) => {
    const u = String(url);
    if (!u.startsWith('/api/apps/slack/call/')) return orig(url, opts);
    const result = answers[u.split('/').pop()](JSON.parse(opts?.body || '{}').args || {});
    return new Response(JSON.stringify({ result }), { status: 200, headers: { 'Content-Type': 'application/json' } });
  };
})(); true`;

await suite("Slack", async (page) => {
  await page.ev(STUB);
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "slack", where: "right" } }),
  });
  const has = (sel, text) => until(() => page.ev(`(document.querySelector('.panel-slack ${sel}')?.textContent || '').includes(${JSON.stringify(text)})`), 5000);
  assert(await has(".slk-side", "Channels (2)"), "no Channels section");
  assert(await has(".slk-side", "Direct messages (1)"), "no Direct messages section");
  await page.ev("document.querySelector('.panel-slack [data-id=\"C1\"]').click(); true");
  assert(await has(".slk-feed", "release PR"), "messages did not load");
  assert(await has(".slk-mention", "@Priya Shah"), "mention not highlighted");
  assert(await has(".slk-replies", "3 replies"), "reply count missing");
  const type = (v) => page.ev(`(() => { const t = document.querySelector('.panel-slack .slk-composer textarea'); t.focus(); t.value = ${JSON.stringify(v)}; t.setSelectionRange(t.value.length, t.value.length); t.dispatchEvent(new Event('input')); return true; })()`);
  const press = (key) => page.ev(`document.querySelector('.panel-slack .slk-composer textarea').dispatchEvent(new KeyboardEvent('keydown', { key: '${key}', bubbles: true, cancelable: true })); true`);
  await type("hi @pr");
  assert(await has(".slk-suggest", "Priya Shah"), "typing @ did not suggest people");
  if (process.env.SHOT) {
    await wait(500);
    writeFileSync(process.env.SHOT, Buffer.from((await page.send("Page.captureScreenshot", {})).result.data, "base64"));
  }
  await press("Enter");
  assert(await page.ev("document.querySelector('.panel-slack .slk-composer textarea').value === 'hi @Priya Shah '"), "Enter did not complete the mention");
  await press("Enter");
  assert(await until(() => page.ev("window.__slackSent.length === 1 && window.__slackSent[0].text === 'hi @Priya Shah'"), 4000), "message was not sent");
  assert(await has(".slk-feed", "release PR"), "feed did not reload after sending");
  await page.ev("document.querySelector('.panel-slack .slk-replies').click(); true");
  assert(await has(".slk-head", "Thread in #general"), "thread did not open");
  console.log("ok   Slack sections, mentions, sending, threads");
});
