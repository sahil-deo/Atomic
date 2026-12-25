import { mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { assert, PORT, until, wait, suite } from "./harness.mjs";

const dir = mkdtempSync(join(realpathSync(tmpdir()), "atomic-code-"));
process.on("exit", () => rmSync(dir, { recursive: true, force: true }));
mkdirSync(join(dir, "src"));
writeFileSync(join(dir, "src", "app.py"), "import os\n\n\ndef add(a, b):\n    return a + b\n");
writeFileSync(join(dir, "src", "web.ts"), "const n: number = \"text\";\nexport function greet(name: string) {\n  return `hi ${name}`;\n}\n");
writeFileSync(join(dir, "README.md"), "# Demo\n\nadd numbers\n");

await suite("Code", async (page) => {
  const json = (url, method, body) => fetch(`http://127.0.0.1:${PORT}${url}`, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => r.json());
  const { models } = await json("/api/settings", "PUT", {});
  await json("/api/settings", "PUT", { folders: [join(dir, "none")], models: { ...models, saved: { ...models.saved, gem: { provider: "gemini", model: "x", profile: "large" } } } });
  const shot = async (n) => process.env.SHOTS && writeFileSync(`${process.env.SHOTS}/${n}.png`, Buffer.from((await page.send("Page.captureScreenshot", { format: "png" })).result.data, "base64"));
  const text = (sel) => page.ev(`[...document.querySelectorAll(${JSON.stringify(sel)})].map((e) => e.innerText.replace(/\\u00a0/g, ' ')).join('\\n')`);
  const click = (sel, words) => page.ev(`(() => { const e = [...document.querySelectorAll(${JSON.stringify(sel)})].find((x) => !${JSON.stringify(words || "")} || x.innerText.includes(${JSON.stringify(words || "")}) || x.getAttribute('aria-label') === ${JSON.stringify(words || "")}); if (!e) throw new Error('no ${sel} ${words || ""}'); e.click(); return true; })()`);
  const sees = async (sel, words, what, ms = 6000) => assert(await until(async () => (await text(sel)).includes(words), ms), `${what}: ${(await text(sel)).slice(0, 400)}`);
  const type = (t) => page.send("Input.insertText", { text: t });
  const press = async (k, modifiers) => { for (const kind of ["rawKeyDown", "keyUp"]) await page.send("Input.dispatchKeyEvent", { type: kind, key: k, code: `Key${k.toUpperCase()}`, windowsVirtualKeyCode: k.toUpperCase().charCodeAt(0), modifiers }); };
  const mod = (await page.ev("navigator.platform.includes('Mac')")) ? 4 : 2;

  await json("/api/layout/op", "POST", { op: "open", args: { app: "code", where: "right", size: 0.72 } });
  // A new Code panel asks for a project. Browse to the folder and open it.
  await sees(".panel-code .proj-chooser", "Open a project", "the project chooser");
  await click(".proj-browse");
  assert(await until(() => page.ev("!!document.querySelector('.folder-list li')"), 4000), "the folder browser did not open");
  await page.ev(`(() => { const i = document.querySelector('.folder-path'); i.value = ${JSON.stringify(dir)}; i.form.requestSubmit(); return true; })()`);
  await sees(".folder-list", "src", "going to a typed folder");
  await wait(250);
  await shot("browse");
  await click(".folder-dialog .primary");
  await until(() => page.ev("!!document.querySelector('.code-row, .panel-code .panel-error')"), 12000);
  const broken = await text(".panel-code .panel-error");
  assert(!broken, `the panel did not open: ${broken} ${page.errors.join(" ")}`);
  await sees(".code-tree", "src", "the file tree", 15000);
  await click(".code-row", "src");
  await sees(".code-tree", "app.py", "opening a folder");
  await click(".code-row", "app.py");
  await sees(".view-lines", "def add(a, b):", "opening a file");
  await sees(".code-status", "1 warning", "Python warnings");
  await click(".code-row", "web.ts");
  await sees(".code-status", "1 error", "TypeScript errors", 15000);
  await click(".code-stat", "Problems");
  await sees(".code-problems", "not assignable to type 'number'", "the problems list");
  await sees(".code-problems", "`os` imported but unused", "problems of every open file");
  assert((await text(".code-root-name")).trim() === basename(dir), `the Code panel does not name the project: ${await text(".code-root-name")}`);
  console.log("ok   Code: choosing a folder, files, tabs, Python and TypeScript problems");

  // Edit and save with the keyboard; a typo shows at once.
  await click(".code-problem", "os");
  await sees(".code-tab.active", "app.py", "going to a problem");
  await until(() => page.ev("document.activeElement?.closest('.monaco-editor') != null"));
  await type("bad(");
  assert(await until(async () => /[1-9]\d* error/.test(await text(".code-status")), 6000), `a mistake while typing is not shown: ${await text(".code-status")} / ${await text(".view-lines")}`);
  assert(await until(() => page.ev("!!document.querySelector('.code-x.dirty')"), 2000), "an unsaved file is not marked");
  await press("a", mod);
  await type("def add(a, b):\n    return a + b\n");
  await press("s", mod);
  assert(await until(() => readFileSync(join(dir, "src", "app.py"), "utf8").startsWith("def add")), `saving did not write the file: ${JSON.stringify(readFileSync(join(dir, "src", "app.py"), "utf8"))} / ${await text(".view-lines")}`);
  assert(await until(() => page.ev("!document.querySelector('.code-x.dirty')"), 3000), "the saved file is still marked unsaved");
  console.log("ok   Code: typing, live checks, saving");

  // Split, then search and jump to a result.
  await click(".code-tools .icon-btn", "Split right");
  assert(await until(() => page.ev("document.querySelectorAll('.code-group').length === 2")), "splitting");
  await click(".code-row", "README.md");
  await sees(".code-group.current .code-tab.active", "README.md", "opening into the split");
  await shot("code");
  await click(".code-side .segmented button", "Search");
  await page.ev("(() => { const q = document.querySelector('[aria-label=\"Search in files\"]'); q.value = 'return'; q.dispatchEvent(new Event('input')); return true; })()");
  await sees(".code-count", "2 in 2 files", "searching in files");
  await click(".code-hit", "return `hi");
  await sees(".code-group.current .code-tab.active", "web.ts", "opening a result");
  await sees(".code-status", "Ln 3", "jumping to the line");
  await click(".code-side .segmented button", "Files");
  await click(".pane-toggle", "Hide list");
  assert(await until(() => page.ev("getComputedStyle(document.querySelector('.code-side')).display === 'none'"), 3000), "the sidebar did not collapse");
  await click(".pane-toggle", "Show list");
  const paper = () => page.ev("parseInt(getComputedStyle(document.querySelector('.monaco-editor')).getPropertyValue('--vscode-editor-background').trim().slice(1, 3), 16)");
  const ink = () => page.ev("Math.max(...[...document.querySelectorAll('.view-line span span')].map((s) => Number(getComputedStyle(s).color.match(/\\d+/)[0])))");
  for (const [mode, fits] of [["dark", async () => (await paper()) < 60 && (await ink()) > 150], ["light", async () => (await paper()) > 220 && (await ink()) < 200]]) {
    await json("/api/prefs", "PUT", { theme: { mode } });
    assert(await until(fits, 4000), `the editor does not follow ${mode} mode: paper ${await paper()}, ink ${await ink()}`);
  }
  console.log("ok   Code: split, search, collapsible sidebar, light and dark");

  // Something else changes an open file: it shows here, and unsaved work is never lost.
  writeFileSync(join(dir, "README.md"), "# Changed outside\n");
  await json("/api/apps/code/call/edit_code", "POST", { args: { path: "README.md", old: "outside", new: "by the assistant" }, project: await page.ev("window.atomic.state.project") });
  await click(".code-tab", "README.md");
  await sees(".view-lines", "# Changed by the assistant", "a change made by the assistant");
  await page.ev("(() => { const r = document.querySelector('.code-group.current textarea.inputarea'); r.focus(); return true; })()");
  await type("draft ");
  await wait(700);
  await page.send("Page.reload");
  assert(await until(() => page.ev("!!document.querySelector('.code-x.dirty')"), 15000), "unsaved text was lost on reload");
  await sees(".view-lines", "draft", "unsaved text after a reload");
  assert(await page.ev("document.querySelectorAll('.code-group').length === 2"), "the split was not restored");
  console.log("ok   Code: outside changes, drafts and splits survive a reload");

  // A second project has its own files; coming back finds the first as it was left, unsaved text included.
  const two = join(dir, "..", `${basename(dir)}-two`);
  mkdirSync(two);
  process.on("exit", () => rmSync(two, { recursive: true, force: true }));
  writeFileSync(join(two, "other.py"), "y = 2\n");
  const second = await json("/api/projects", "POST", { path: two });
  const swap = (id) => page.ev(`import('/static/js/projects.js').then((m) => { m.openProject(${JSON.stringify(id)}); return true; })`);
  await until(() => page.ev(`window.atomic.state.projects.length === 2`));
  const first = await page.ev("window.atomic.state.project");
  await swap(second.id);
  await sees(".code-tree", "other.py", "the second project's files");
  assert(!(await text(".code-tree")).includes("README.md") && await page.ev("!document.querySelector('.code-tab')"), "the first project is still showing");
  await swap(first);
  await sees(".code-tree", "README.md", "coming back");
  assert(await until(() => page.ev("document.querySelectorAll('.code-group').length === 2 && !!document.querySelector('.code-x.dirty')"), 4000), "the first project was not as it was left");
  // Opened again, the panel asks again, with the last project first.
  await json("/api/layout/op", "POST", { op: "close", args: { panel: "code" } });
  await until(() => page.ev("!document.querySelector('.panel-code')"));
  await json("/api/layout/op", "POST", { op: "open", args: { app: "code", where: "right", size: 0.72 } });
  await sees(".proj-chooser", basename(dir), "asking again");
  await wait(400);
  await shot("chooser");
  assert(await page.ev("(() => { const b = document.querySelector('.panel-code .panel-body'); return b.scrollHeight <= b.clientHeight; })()"), "the chooser scrolls for no reason");
  assert((await page.ev("document.querySelector('.proj-open').getAttribute('aria-label')")) === basename(dir), "the last project is not first");
  await click(".proj-open", basename(dir));
  await sees(".code-tree", "README.md", "opening a recent project");
  await click(".code-row", "README.md");
  await sees(".view-lines", "draft", "unsaved text after closing the panel");
  console.log("ok   Code: switching projects, asking each time it opens");

  // Asking hands over the file; voice types at the cursor, and can save.
  await page.ev("window.__asked = null; (() => { const f = window.fetch; window.fetch = (u, o) => { if (String(u).endsWith('/send')) window.__asked = JSON.parse(o.body); return f(u, o); }; })(); true");
  await click(".code-stat", "Ask");
  await page.ev("(() => { const i = document.querySelector('.code-ask-input'); i.value = 'explain this'; i.form.requestSubmit(); return true; })()");
  assert(await until(() => page.ev("window.__asked?.text === 'explain this'"), 6000), "asking did not reach the chat");
  assert((await page.ev("window.__asked.screen.describe")).includes("README.md"), `the open file was not handed over: ${await page.ev("window.__asked.screen.describe")}`);
  assert(readFileSync(join(dir, "README.md"), "utf8").includes("draft"), "asking did not save first");
  await until(() => page.ev("!Object.keys(window.atomic.state.running).length"), 5000);

  await page.ev("window.atomic.commands.run('voice.toggle'); true");
  assert(await until(() => page.ev("document.querySelector('.voice-label')?.textContent === 'Listening'")), "voice did not start");
  const call = async (name, args) => { const r = await json("/test/gemini", "POST", { call: name, args }); return r.result ?? `ERROR ${r.error}`; };
  const opened = await call("code_open_code", { path: "web.ts", line: 4 });
  assert(opened.startsWith("{"), opened);
  await sees(".code-tab.active", "web.ts", "voice opening a file");
  const typed = await call("screen_type", { field: "web.ts editor", text: "// spoken" });
  assert(typed.includes("code editor"), typed);
  await sees(".view-lines", "// spoken", "dictating code");
  const look = await call("screen_go", { panel: "vs code", section: "Search" });
  assert(look.includes("Search in Code"), look);
  await page.ev("window.atomic.commands.run('voice.toggle'); true");
  console.log("ok   Code: asking about the open file, and voice");
}, { server: "voice_server.py" });
