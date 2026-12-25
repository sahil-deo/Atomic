import { writeFileSync } from "node:fs";
import { assert, PORT, until, wait, suite } from "./harness.mjs";

await suite("Live updates and pop-ups", async (page) => {
  const json = (url, method, body) => fetch(`http://127.0.0.1:${PORT}${url}`, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());
  const { models } = await json("/api/settings", "PUT", {});
  await json("/api/settings", "PUT", { models: { ...models, saved: { ...models.saved, gem: { provider: "gemini", model: "x", profile: "large" } } } });
  const shot = async (n) => process.env.SHOTS && writeFileSync(`${process.env.SHOTS}/${n}.png`, Buffer.from((await page.send("Page.captureScreenshot", { format: "png" })).result.data, "base64"));
  const notes = async () => (await json("/api/apps/notes/call/list_notes", "POST", { args: {} })).result;
  const value = (label) => page.ev(`document.querySelector('.keep-modal textarea[aria-label="${label}"]')?.value`);
  const call = async (name, args = {}) => { const r = await json("/test/gemini", "POST", { call: name, args }); return r.result ?? `ERROR ${r.error}`; };

  for (const [title, text] of [["Plan", "First draft"], ["Shopping", "Milk"], ["Ideas", "A pop-up"]]) await json("/api/apps/notes/call/create_note", "POST", { args: { title, text } });
  const id = (await notes()).find((n) => n.title === "Plan").id;
  await json("/api/layout/op", "POST", { op: "open", args: { app: "notes", where: "right", params: { note: id } } });
  assert(await until(async () => (await value("Note text")) === "First draft"), "the note did not open");
  await page.ev("window.atomic.commands.run('voice.toggle'); true");
  assert(await until(() => page.ev("document.querySelector('.voice-label')?.textContent === 'Listening'")), "voice did not start");

  // The assistant changes the note that is open.
  await json("/api/apps/notes/call/save_note", "POST", { args: { note_id: id, fields: { text: "Second draft" } } });
  assert(await until(async () => (await value("Note text")) === "Second draft", 3000), `the open note did not update: ${await value("Note text")}`);
  // The owner is typing in one field while it changes another: both are kept.
  await page.ev(`(() => { const t = document.querySelector('.keep-modal textarea[aria-label="Note title"]'); t.focus(); t.value = 'Plan B'; t.setSelectionRange(2, 2); t.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  await json("/api/apps/notes/call/save_note", "POST", { args: { note_id: id, fields: { text: "Third draft" } } });
  assert(await until(async () => (await value("Note text")) === "Third draft", 3000), "the change did not show while typing");
  assert((await value("Note title")) === "Plan B" && await page.ev("document.activeElement.getAttribute('aria-label') === 'Note title' && document.activeElement.selectionStart === 2"), "typing was lost, or the cursor moved");
  await page.ev("[...document.querySelectorAll('.keep-modal button')].find((b) => b.textContent === 'Done').click(); true");
  assert(await until(async () => { const n = (await notes()).find((x) => x.id === id); return n.title === "Plan B" && n.text === "Third draft"; }, 3000), `closing the note undid a change: ${JSON.stringify(await notes())}`);
  console.log("ok   Live updates: an open note takes in changes, and typing is kept");

  // Asked to show some of what it found.
  await call("notes_list_notes");
  await call("screen_show", { title: "Two notes", last_result: true, pick: [1, 2] });
  assert(await until(() => page.ev("!!document.querySelector('.popup')"), 2000), "no pop-up");
  const shown = await page.ev("document.querySelector('.popup').innerText");
  assert(shown.includes("Two notes") && ["Plan B", "Shopping", "Ideas"].filter((t) => shown.includes(t)).length === 2, `wrong contents: ${shown}`);
  assert(await page.ev("(() => { const r = document.querySelector('.popup').getBoundingClientRect(); return Math.abs(r.x + r.width / 2 - innerWidth / 2) < 2; })()"), "the pop-up is not in the middle");
  await wait(350);
  await shot("popup");
  assert((await call("screen_look")).includes("Two notes"), "voice does not know the pop-up is open");
  await call("screen_show", { title: "Address", text: "**12 Long Street**\n\n| a | b |\n|---|---|\n| 1 | 2 |" });
  assert(await until(() => page.ev("document.querySelectorAll('.popup').length === 1 && document.querySelector('.popup').innerText.includes('12 Long Street')"), 2000), "a second pop-up did not replace the first");
  await page.key("Escape");
  assert(await until(() => page.ev("!document.querySelector('.popup')"), 2000), "Escape did not close it");
  await call("screen_show", { title: "Again", text: "x" });
  await call("screen_hide");
  assert(await until(() => page.ev("!document.querySelector('.popup')"), 2000), "voice did not close it");

  // The apps themselves, each a button.
  await call("screen_show", { title: "Your apps", apps: true });
  await wait(350);
  await shot("apps");
  assert(await page.ev("document.querySelector('.popup').getBoundingClientRect().bottom < document.querySelector('.orb').getBoundingClientRect().top"), "the orb covers the pop-up");
  assert(await page.ev("document.querySelectorAll('.popup-app').length === Object.keys(window.atomic.state.panels).length"), "some apps are missing");
  await page.ev("document.querySelector('.popup-app[aria-label=\"Open Today\"]').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.panel-today') && !document.querySelector('.popup')"), 3000), "an app did not open from the list");

  // It stays after hanging up.
  await call("screen_show", { title: "Stays", text: "x" });
  await page.ev("window.atomic.commands.run('voice.toggle'); true");
  await until(() => page.ev("!document.querySelector('.voice-ui')"), 3000);
  assert(await page.ev("!!document.querySelector('.popup')"), "the pop-up went away with the voice session");
  console.log("ok   Pop-ups: chosen items, replacing, closing, staying after hanging up");
}, { server: "voice_server.py" });
