import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { PORT, assert, until, suite } from "./harness.mjs";
import { stubAccounts } from "./stubs.mjs";

const post = async (path, body) => {
  const r = await fetch(`http://127.0.0.1:${PORT}${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const json = await r.json();
  assert(r.ok, `${path}: ${JSON.stringify(json)}`);
  return json;
};
const call = async (app, tool, args) => (await post(`/api/apps/${app}/call/${tool}`, { args })).result;
const layoutOp = (op, args) => post("/api/layout/op", { op, args });

// Slack, Telegram and the GitHub items have no account either: answer their panels inside the page.
const STUB = `(() => {
  const orig = window.fetch.bind(window);
  const msg = (text) => ({ id: 1, ts: 1, from: 'Priya', text, day: 'Tuesday', time: '09:00', when: '', replies: 0, mentions: [], out: false, media: '', reply_to: null });
  const answers = {
    'slack/list_channels': () => [{ id: 'C1', name: 'general', kind: 'channel' }],
    'slack/list_people': () => [],
    'slack/read_channel': () => ({ channel: '#general', id: 'C1', messages: [msg('slack words')] }),
    'telegram/list_chats': () => [{ id: '10', name: 'Priya', kind: 'private', username: '', unread: 0, mentions: 0, can_send: true, last: null }],
    'telegram/read_chat': () => ({ chat: 'Priya', id: '10', kind: 'private', can_send: true, messages: [msg('telegram words')] }),
    'github/read_pr': (a) => ({ number: a.number, title: 'Add glass UI', state: 'open', author: 'sahil', body: 'pr words', files: [], thread: [] }),
  };
  window.fetch = async (url, opts) => {
    const answer = answers[String(url).replace('/api/apps/', '').replace('/call/', '/')];
    if (!answer) return orig(url, opts);
    return new Response(JSON.stringify({ result: answer(JSON.parse(opts?.body || '{}').args || {}) }), { status: 200, headers: { 'Content-Type': 'application/json' } });
  };
})(); true`;

await suite("Open items", async (page) => {
  await stubAccounts(page);
  await page.ev(STUB);
  const has = (js, why) => until(() => page.ev(js), 5000).then((ok) => assert(ok, why));

  // Notes: opens the panel on the page asked for, then moves the open panel to another one.
  await call("notes", "create_page", { title: "Alpha plan" });
  await call("notes", "create_page", { title: "Beta plan" });
  const noteTitle = (t) => `[...document.querySelectorAll('.panel-notes .notes-list li.sel')].some((li) => li.textContent.includes('${t}'))`;
  await call("notes", "open_page", { page: "alpha" });
  await has(noteTitle("Alpha plan"), "open_page did not open the note");
  await call("notes", "open_page", { page: "beta" });
  await has(noteTitle("Beta plan"), "open_page did not switch the open Notes panel");

  // To-dos: the asked one is selected, also again after the owner picked another.
  await call("reminders", "add_todo", { text: "buy milk" });
  await call("reminders", "add_todo", { text: "call dentist" });
  const picked = (t) => `document.querySelector('.panel-reminders li.sel')?.textContent.includes('${t}')`;
  await call("reminders", "open_todo", { todo: "dentist" });
  await has(picked("call dentist"), "open_todo did not select the to-do");
  await page.ev("[...document.querySelectorAll('.panel-reminders li')].find((li) => li.textContent.includes('buy milk')).click(); true");
  await has(picked("buy milk"), "clicking a to-do did not select it");
  await call("reminders", "open_todo", { todo: "dentist" });
  await has(picked("call dentist"), "open_todo did not reselect an already-requested to-do");

  // Files: a file, then a folder. Shared folders default to the real Documents, so share a throwaway one.
  const root = mkdtempSync(join(tmpdir(), "atomic-open-"));
  process.on("exit", () => rmSync(root, { recursive: true, force: true }));
  const shared = await fetch(`http://127.0.0.1:${PORT}/api/settings`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ folders: [root] }) });
  assert(shared.ok, "could not share the throwaway folder");
  await call("files", "write_file", { path: join(root, "open-me.txt"), text: "opened words" });
  await call("files", "create_folder", { path: join(root, "inner-folder") });
  await call("files", "open_file", { path: "open-me.txt" });
  await has("document.querySelector('.panel-files .files-text')?.textContent === 'opened words'", "open_file did not preview the file");
  await call("files", "open_file", { path: "inner-folder" });
  await has("!document.querySelector('.panel-files .files-text') && document.querySelector('.panel-files').textContent.includes('Empty folder.')", "open_file did not show the folder");

  // Gmail and Calendar have no account here, so set the params their open tools set.
  await layoutOp("open", { app: "gmail", where: "right", params: { thread: "tw1", account: "work@example.com" } });
  await has("!!document.querySelector('.panel-gmail .mail-thread') && window.__lastMailThreadAcct === 'work@example.com'", "Gmail did not open the thread it was given");
  await layoutOp("open", { app: "gcal", where: "bottom", params: { event: "ev2c", account: "me@example.com" } });
  await has("document.querySelector('.panel-gcal .cal-modal-wrap')?.textContent.includes('Cloud')", "Calendar did not open the event it was given");
  await layoutOp("open", { app: "slack", where: "right", params: { channel: "C1", ts: "" } });
  await has("document.querySelector('.panel-slack .slk-feed')?.textContent.includes('slack words')", "Slack did not open the channel it was given");
  await layoutOp("open", { app: "telegram", where: "right", params: { chat: "10" } });
  await has("document.querySelector('.panel-telegram .tg-feed')?.textContent.includes('telegram words')", "Telegram did not open the chat it was given");
  await layoutOp("open", { app: "github", where: "right", params: { repo: "owner/atomic", kind: "prs", number: 15 } });
  await has("document.querySelector('.panel-github .gh-view')?.textContent.includes('pr words')", "GitHub did not open the pull request it was given");

  // Automations, agents and jobs share one panel; switching kind must not leave the old one up.
  await call("scheduler", "schedule_script", { command: "echo hi", when: "daily at 9", name: "Backup job" });
  await call("scheduler", "open_job", { job: "backup" });
  await has("document.querySelector('.panel-automations .sched-item.sel')?.textContent.includes('Backup job')", "open_job did not open the job");
  console.log("ok   open tools show the item in its panel");
});
