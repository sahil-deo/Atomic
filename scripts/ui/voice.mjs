import { assert, drag, PORT, until, wait, suite } from "./harness.mjs";
import { writeFileSync } from "node:fs";

await suite("Live voice", async (page) => {
  const base = `http://127.0.0.1:${PORT}`;
  const json = (url, method, body) => fetch(base + url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());
  const gemini = (body) => json("/test/gemini", "POST", body);
  const call = async (name, args = {}) => { const r = await gemini({ call: name, args }); return r.result ?? `ERROR ${r.error}`; };
  const label = () => page.ev("document.querySelector('.voice-label')?.textContent");
  const shot = async (n) => process.env.SHOTS && writeFileSync(`${process.env.SHOTS}/${n}.png`, Buffer.from((await page.send("Page.captureScreenshot", { format: "png" })).result.data, "base64"));
  const click = async (sel) => {
    const [x, y] = await page.ev(`(() => { const r = document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()`);
    for (const type of ["mousePressed", "mouseReleased"]) await page.send("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
  };
  const has = (text, part, what) => assert(text.includes(part), `${what}: ${text}`);

  // A Gemini model must be saved; its key is already there.
  const { models } = await json("/api/settings", "PUT", {});
  await json("/api/settings", "PUT", { models: { ...models, saved: { ...models.saved, gem: { provider: "gemini", model: "x", profile: "large" } } } });

  // Chrome runs muted, which silences its fake microphone too, so the page makes its own: a tone nobody hears.
  await page.ev(`navigator.mediaDevices.getUserMedia = async () => {
    const ctx = new AudioContext(), tone = ctx.createOscillator(), mic = ctx.createMediaStreamDestination();
    tone.connect(mic);
    tone.start();
    return mic.stream;
  }; true`);

  // The shortcut starts it, with no chat.
  await page.key("j", await page.ev("navigator.platform.includes('Mac')") ? 4 : 2);
  assert(await until(async () => (await label()) === "Listening"), `voice did not start: ${await label()}`);
  assert(await page.ev("!!document.querySelector('.orb') && document.querySelector('.voice-btn').classList.contains('on') && !window.atomic.state.conversation"), "no orb, or it opened a chat");
  assert(await until(async () => (await gemini({})).loud > 2), "microphone audio was not sent");
  await gemini({ speak: 5 });
  assert(await until(async () => (await label()) === "Speaking", 3000), "not shown as speaking");
  await wait(300);
  assert(Number(await page.ev("document.querySelector('.orb').style.getPropertyValue('--level')")) > 0.05, "the orb does not move with the voice");
  await gemini({ interrupt: true });
  assert(await until(async () => (await label()) === "Listening", 2000), "interrupting did not stop the speech");
  await click(".voice-mute");
  assert((await label()) === "Microphone off", "mute is not shown");
  await wait(300); await gemini({}); await wait(1000);
  const quiet = await gemini({});
  assert(quiet.loud === 0 && quiet.chunks > 10, `muted microphone: ${JSON.stringify(quiet)}`);
  await click(".voice-mute");
  const orbX = () => page.ev("document.querySelector('.orb').getBoundingClientRect().x");
  const x0 = await orbX();
  await drag(page, 700, await page.ev("(() => { const r = document.querySelector('.orb').getBoundingClientRect(); return r.y + r.height / 2; })()"), 900, 500);
  assert(Math.abs((await orbX()) - x0 - 200) < 25, "the orb cannot be dragged");
  console.log("ok   Live voice: shortcut, orb, microphone, speech, interrupting, mute, dragging");

  // Open a note, dictate into it, read it back.
  await json("/api/apps/notes/call/create_note", "POST", { args: { title: "Shopping", text: "Milk" } });
  await call("ui_open_panel", { panel: "notes", where: "right" });
  assert(await until(async () => (await call("screen_read", { panel: "notes" })).includes("Shopping")), "cannot read the notes panel");
  has(await call("screen_click", { target: "Shopping", panel: "notes" }), "Edit note", "clicking a note by its name");
  has(await call("screen_type", { field: "Note text", text: "and eggs." }), "Typed it", "typing in a named field");
  has(await call("screen_type", { text: "Then bread." }), "Typed it", "carrying on where the cursor is");
  has(await call("screen_key", { key: "Enter" }), "Pressed", "pressing Enter");
  await call("screen_type", { text: "Butter" });
  has(await call("screen_look"), 'cursor is in the field "Note text"', "where the cursor is");
  await shot("dictation");
  const noteText = async () => (await json("/api/apps/notes/call/list_notes", "POST", { args: {} })).result;
  assert(await until(async () => JSON.stringify(await noteText()).includes("Milk and eggs. Then bread.\\nButter")), `the note was not saved: ${JSON.stringify(await noteText())}`);
  has(await call("screen_read", { panel: "notes" }), "Then bread.", "reading the open note");
  await call("screen_key", { key: "Escape" });
  console.log("ok   Live voice: read the screen, open a note, dictate into it");

  // Clicking something that needs approval waits for the owner, and voice cannot approve it.
  const c = await json("/api/conversations", "POST", { title: "Old chat" });
  const deleting = page.ev(`import('/static/js/api.js').then(({ api, setActor }) => { setActor(true); return api.del('/api/conversations/${c.id}'); }).then(() => 'deleted', (e) => e.message)`);
  assert(await until(() => page.ev("!!document.querySelector('.voice-cards .card')"), 4000), "no approval card on the orb");
  assert((await page.ev("document.querySelector('.voice-cards .card-title').textContent")).includes("Old chat"), "the card does not say what will be deleted");
  await shot("card");
  has(await call("screen_click", { target: "Approve" }), "ERROR", "voice clicked Approve");
  has(await call("screen_key", { key: "mod+enter" }), "Pressed", "key");
  await wait(300);
  assert(await page.ev("!!document.querySelector('.voice-cards .card')"), "voice approved its own card with the shortcut");
  page.errors.splice(0, page.errors.length, ...page.errors.filter((e) => !(e.includes("403") && e.includes("/api/approvals/"))));   // that refusal
  await click(".voice-cards .primary");
  assert((await deleting) === "deleted", `approving did not let it through: ${await deleting}`);
  assert(await until(() => page.ev("!document.querySelector('.voice-cards .card')"), 2000), "the card stayed");

  // The terminal: shown first, then typed.
  await call("ui_open_panel", { panel: "terminal", where: "right" });
  await until(() => page.ev("!!document.querySelector('.panel-terminal .xterm-helper-textarea')"));
  await wait(700);
  const typing = call("screen_type", { panel: "terminal", text: "echo spoken-$((40+2))", enter: true });
  assert(await until(() => page.ev("document.querySelector('.voice-cards .cmd')?.textContent.includes('echo spoken-')"), 4000), "typing in the terminal did not ask");
  await click(".voice-cards .primary");
  has(await typing, "Typed in the terminal", "typing in the terminal");
  assert(await until(() => page.ev("document.querySelector('.panel-terminal .xterm-rows').innerText.includes('spoken-42')"), 5000), "the command did not run");
  console.log("ok   Live voice: approvals stay with the owner, in panels and the terminal");

  // Windows close, and a click ends it.
  await call("ui_close_panel", { panel: "terminal" });
  assert(await until(() => page.ev("!document.querySelector('.panel-terminal')"), 3000), "the terminal panel did not close");
  await click(".voice-btn");
  assert(await until(() => page.ev("!document.querySelector('.voice-ui') && !document.querySelector('.voice-btn').classList.contains('on')"), 3000), "voice did not end");
  console.log("ok   Live voice: closes panels, ends from the bar");

  await page.ev("document.querySelectorAll('.toast-close').forEach((x) => x.click()); true");   // the refusal from before
  // Asked to hang up, it finishes its goodbye first.
  await page.ev("window.atomic.commands.run('voice.toggle'); true");
  assert(await until(async () => (await label()) === "Listening"), "voice did not start again");
  await call("ui_open_panel", { panel: "today" });
  assert(await until(() => page.ev("!!document.querySelector('.panel-today')"), 3000), "Today did not open");
  await gemini({ speak: 2 });
  await gemini({ call: "voice_hang_up", wait: false, turn: true });
  await wait(1000);
  assert((await label()) === "Speaking", `the goodbye was cut off: ${await label()}`);
  assert(await until(() => page.ev("!!document.querySelector('.voice-ui.leaving')"), 4000), "it did not hang up, or the orb did not animate away");
  // Hold the closing animation still at a few moments, so it can be looked at.
  if (process.env.SHOTS) for (const ms of [0, 150, 320, 450, 570]) {
    await page.ev(`(() => { const ui = (window.__old ||= document.querySelector('.voice-ui.leaving').cloneNode(true)); document.body.append(ui); for (const a of ui.getAnimations({ subtree: true })) if (/Close/.test(a.animationName)) { a.pause(); a.currentTime = ${ms}; } else if (a.animationName === 'popIn') a.finish(); return true; })()`);
    await wait(60);
    await shot(`close-${ms}`);
  }
  await page.ev("window.__old?.remove(); true");
  assert(await until(() => page.ev("!document.querySelector('.voice-ui')"), 2000), "the orb stayed after hanging up");
  const shown = await page.ev("[...document.querySelectorAll('.toast.error')].map((t) => t.innerText).join(' | ')");
  assert(!shown, `hanging up showed an error: ${shown}`);
  console.log("ok   Live voice: opens Today, hangs up when asked");
}, { server: "voice_server.py" });
