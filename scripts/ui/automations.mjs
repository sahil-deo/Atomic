import { PORT, assert, until, suite } from "./harness.mjs";

await suite("Automations", async (page) => {
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "automations", where: "right" } }),
  });
  const P = ".panel-automations";
  const text = (sel) => page.ev(`document.querySelector('${P} ${sel}')?.textContent || ''`);
  const click = (label) => page.ev(`[...document.querySelectorAll('${P} button')].find((b) => b.textContent === ${JSON.stringify(label)}).click(); true`);
  const has = (label) => page.ev(`[...document.querySelectorAll('${P} button')].some((b) => b.textContent === ${JSON.stringify(label)})`);
  const choose = (value) => page.ev(`document.querySelector('.ui-menu [data-value="${value}"]').click(); true`);
  const type = (sel, value) => page.ev(`(() => { const i = document.querySelector('${P} ${sel}'); i.value = ${JSON.stringify(value)}; i.dispatchEvent(new Event('input')); })(); true`);
  const create = async (kind) => { await page.ev(`document.querySelector('${P} .auto-new').click(); true`); await choose(kind); };
  const titled = (sel, want) => until(async () => (await text(sel)) === want, 5000);

  assert(await until(() => page.ev(`!!document.querySelector('${P} .auto-new')`), 5000), "Automations panel did not render");
  await page.ev("window.atomic.commands.run('layout.reset'); true");
  assert(await until(() => page.ev(`!document.querySelector('${P}')`), 5000), "reset did not close the panel");
  await page.ev("document.querySelector('.side-automations').click(); true");
  assert(await until(() => page.ev(`!!document.querySelector('${P} .auto-new')`), 5000), "The sidebar button did not open Automations");

  // A rule. Nothing is connected here, so the sender is typed and it is only saved, not run.
  await create("rule");
  await page.ev(`document.querySelector('${P} .auto-form [aria-label="When"]').click(); true`);
  await choose("email");
  await type(".auto-form input", "priya");
  await click("Save");
  assert(await titled(".sched-title", "New email from priya"), "Saved rule did not show");
  assert(await has("Turn on") && !(await has("Run now")), "A rule that is off should offer Turn on, not Run now");
  // GitHub is not connected here, so its repository list refuses (400) and the field is typed instead.
  page.errors.splice(0, page.errors.length, ...page.errors.filter((e) => !/status of 400 .*\/api\/apps\/github\/call\//.test(e)));
  console.log("ok   Rule (build, save)");

  // A script: create with a preset, turn off and on, edit.
  await create("script");
  await type(".sched-form input", "Daily Backup");
  await type(".sched-form textarea", "echo backup");
  await click("Weekdays 8am");
  await click("Save");
  assert(await titled(".sched-title", "Daily Backup"), "Created script did not show");
  await click("Turn off");
  assert(await until(() => has("Turn on"), 4000), "Turn off did not pause the script");
  await click("Turn on");
  assert(await until(() => has("Turn off"), 4000), "Turn on did not resume the script");
  await click("Edit");
  await type(".sched-form input", "Evening Backup");
  await click("Daily 9am");
  await click("Save");
  assert(await titled(".sched-title", "Evening Backup"), "Edited script did not update");
  console.log("ok   Script (new, presets, off, on, edit)");

  // An agent: off until turned on, then it runs and takes a multi-line message.
  await create("agent");
  assert(await until(() => page.ev(`document.querySelectorAll('${P} .agent-check').length > 0`), 4000), "Apps to choose did not load");
  await type(".agent-form textarea", "Keep my notes tidy");
  await click("Save");
  assert(await titled(".agent-chat .chat-title", "Keep my notes tidy"), "Saved agent did not show");
  assert(await page.ev(`document.querySelector('${P} .agent-chat .composer').hidden`), "An agent that is off took messages");
  await click("Turn on");
  assert(await until(() => page.ev(`!document.querySelector('${P} .agent-chat .composer').hidden`), 4000), "Turn on did not open the composer");
  await page.ev(`document.querySelector('${P} .agent-menu').click(); true`);
  await choose("run");
  assert(await until(() => page.ev(`document.querySelectorAll('${P} .agent-log').length > 0`), 8000), "The run left no activity");
  await type(".agent-chat textarea", "Role: engineer\nSkills: Python");
  await page.ev(`document.querySelector('${P} .agent-chat .send-btn').click(); true`);
  assert(await until(() => page.ev(`[...document.querySelectorAll('${P} .msg.user .bubble')].some((p) => p.textContent === 'Role: engineer\\nSkills: Python')`), 8000), "A multi-line message lost its lines");
  assert(await page.ev(`(() => { const l = document.querySelector('${P} .agent-chat .chat-list'); for (let i = 0; i < 60; i++) l.append(Object.assign(document.createElement('p'), { textContent: 'line', style: 'flex:none' })); l.scrollTop = 9999; return l.scrollTop > 0 && l.getBoundingClientRect().bottom <= l.closest('.panel').getBoundingClientRect().bottom; })()`), "A long chat did not scroll");
  await page.ev(`[...document.querySelectorAll('${P} .agent-tab')][1].click(); true`);
  assert(await until(() => page.ev(`document.querySelectorAll('${P} .agent-run').length === 2`), 5000), "Past runs did not list");
  console.log("ok   Agent (build, turn on, run, multi-line message, runs)");

  // One list, one filter, one history.
  const rows = () => page.ev(`document.querySelectorAll('${P} .sched-item').length`);
  assert(await until(async () => (await rows()) === 3, 4000), `the list showed ${await rows()} items`);
  await page.ev(`document.querySelector('${P} [data-filter="script"]').click(); true`);
  assert(await rows() === 1, "The filter did not narrow the list");
  await page.ev(`document.querySelector('${P} [data-filter="all"]').click(); true`);
  await click("History");
  assert(await until(() => page.ev(`document.querySelectorAll('${P} .auto-past').length === 2`), 5000), "History did not list the runs");
  await page.ev(`document.querySelector('${P} .auto-past').click(); true`);
  assert(await titled(".agent-chat .chat-title", "Keep my notes tidy"), "A history line did not open its item");
  console.log("ok   One list, filter and history");

  await page.ev(`[...document.querySelectorAll('${P} .sched-item')].find((li) => li.dataset.type === 'script').click(); true`);
  assert(await titled(".sched-title", "Evening Backup"), "The script did not open again");
  await click("Delete");
  assert(await until(() => page.ev(`!!document.querySelector('.ui-dialog button.danger')`), 3000), "Delete did not ask first");
  await page.ev(`document.querySelector('.ui-dialog button.danger').click(); true`);
  assert(await until(async () => (await rows()) === 2, 4000), "Delete did not remove the script");
  console.log("ok   Delete asks, then removes");

  // An agent that follows steps: a trigger, a wait for a file, a notification. It is saved off, and takes no messages.
  await create("agent");
  await click("Build steps");
  await type(".flow-form input", "me/app");
  await type(".flow-form textarea", "New pull request {title}");
  await page.ev(`document.querySelector('${P} [aria-label="Add a step"]').click(); true`);
  await choose("wait_file");
  await type(".flow-form [aria-label=\"Folder\"]", "~/reports");
  await type(".flow-form [aria-label=\"File name\"]", "pr-{number}.md");
  await type(".agent-form [aria-label=\"Name\"]", "PR review");
  page.errors.splice(0, page.errors.length, ...page.errors.filter((e) => !/status of 400 .*\/api\/apps\/github\/call\//.test(e)));
  await click("Save");
  assert(await titled(".agent-chat .chat-title", "PR review"), "Saved flow did not show");
  assert(await page.ev(`document.querySelector('${P} .agent-chat .composer').hidden`), "A flow that is off took messages");
  await click("Turn on");
  assert(await until(() => page.ev(`document.querySelector('${P} .agent-chat .badge')?.textContent === 'Watching'`), 4000), "A flow that is on did not say it was watching");
  assert(await page.ev(`document.querySelector('${P} .agent-chat .composer').hidden`), "A flow took messages");
  console.log("ok   Flow agent (steps, save, watching)");
});
