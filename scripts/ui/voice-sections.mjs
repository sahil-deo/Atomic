import { assert, PORT, until, wait, suite } from "./harness.mjs";
import { stubAccounts } from "./stubs.mjs";

// Live voice must be able to reach the sections inside every app, whoever opened Settings and however narrow the panel.
await suite("Live voice sections", async (page) => {
  const json = (url, method, body) => fetch(`http://127.0.0.1:${PORT}${url}`, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());
  const { models } = await json("/api/settings", "PUT", {});
  await json("/api/settings", "PUT", { models: { ...models, saved: { ...models.saved, gem: { provider: "gemini", model: "x", profile: "large" } } } });
  await stubAccounts(page);
  await page.ev("window.atomic.commands.run('voice.toggle'); true");
  assert(await until(() => page.ev("document.querySelector('.voice-label')?.textContent === 'Listening'")), "voice did not start");
  const call = async (name, args = {}) => { const r = await json("/test/gemini", "POST", { call: name, args }); return r.result ?? `ERROR ${r.error}`; };
  const wrong = [];
  // After going there, the section must be marked as in use, or `sign` must be on the screen.
  const go = async (panel, section, sign) => {
    const said = await call("screen_go", { panel, section });
    const text = await call("screen_read", { panel });
    const last = section.split(" > ").pop();
    const ok = !said.startsWith("ERROR") && (sign ? text.includes(sign) : new RegExp(`"${last}[^"]*"[^\\n]*\\((?:[^)]*, )?on`, "i").test(text));
    if (!ok) wrong.push(`${panel} → ${section}: ${said}\n${text.slice(0, 900)}`);
  };

  // Settings as the owner opens it, then as the assistant does. It is a pop-up either way.
  await page.ev("window.atomic.commands.run('settings.open'); true");
  for (const s of ["Models", "Accounts", "Shortcuts", "Personalize > Memory"]) await go("settings", s);
  await call("screen_key", { key: "Escape" });
  assert(await until(() => page.ev("!document.querySelector('.settings-modal')"), 2000), "Escape did not close the settings dialog");
  for (const s of ["General", "Models", "Personalize > Approvals", "Projects", "MCP servers", "Accounts", "Notifications", "Shortcuts", "Apps", "General > Appearance"]) await go("preferences", s, s.startsWith("General") ? "Theme mode" : undefined);
  await call("ui_open_panel", { panel: "settings", params: { section: "models" } });
  await wait(400);
  assert((await call("screen_read", { panel: "settings" })).match(/"Models" \(on/), "opening Settings with a section ignored it");
  assert(await page.ev("!!document.querySelector('.settings-modal') && !document.querySelector('.panel-settings')"), "Settings opened as a panel");
  await call("ui_close_panel", { panel: "settings" });
  assert(await until(() => page.ev("!document.querySelector('.settings-modal')"), 2000), "the assistant could not close Settings");
  await call("ui_open_panel", { panel: "settings" });
  assert(await until(() => page.ev("!!document.querySelector('.settings-modal')"), 2000), "the assistant could not open Settings");
  await call("ui_open_panel", { panel: "notes" });
  assert(await until(() => page.ev("!document.querySelector('.settings-modal')"), 2000), "Settings stayed over the panel that was asked for");
  await call("ui_close_panel", { panel: "notes" });
  console.log("ok   Live voice sections: Settings as a pop-up");

  // None of these is open yet, and the names are the owner's words for them.
  for (const [panel, sections] of Object.entries({
    calendar: ["Month", "Agenda view", "Day", "Week"], mail: ["Sent", "Starred", "Inbox"], "to-dos": ["Done", "All", "Open"],
    notes: ["Archive", "Notes"], automations: ["Rules", "Scripts", "Agents", "History", "All"], suggestions: ["History", "Looks", "Settings", "For you"],
  })) {
    for (const s of sections) await go(panel, s.replace(" view", ""));
    await call("ui_close_panel", { panel });
  }
  await call("screen_go", { panel: "github", section: "owner/atomic" });
  for (const s of ["Issues", "README"]) await go("github", s);
  assert(!wrong.length, `${wrong.length} sections not reached:\n${wrong.join("\n\n")}`);
  console.log("ok   Live voice sections: every app, from closed, by the owner's words");

  const missing = await call("screen_go", { panel: "gmail", section: "Nonsense" });
  assert(missing.startsWith("ERROR") && missing.includes("Sent"), `a wrong section is not explained: ${missing}`);
  // Squeezed until the toolbar folds.
  for (const p of ["calendar", "notes", "files"]) await call("ui_open_panel", { panel: p, where: "right" });
  await wait(400);
  await go("gmail", "Sent", "Sent");
  assert(!wrong.length, wrong.join("\n"));
  console.log("ok   Live voice sections: wrong names explained, narrow panels");
}, { server: "voice_server.py" });
