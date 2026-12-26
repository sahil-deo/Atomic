// Code: a file tree and search beside split editors (Monaco, in web/vendor/monaco), with problems and an Ask bar.
// Open files are shared by every Code panel on the page, as the editor library shares their text.

const VENDOR = "/static/vendor/monaco/";
const DRAFTS = "code:drafts";      // unsaved text, so closing the panel or the page loses nothing
const LABELS = { json: "json", css: "css", scss: "css", less: "css", html: "html", handlebars: "html", typescript: "ts", javascript: "ts" };
const base = (p) => p.split(/[\\/]/).pop();
const parent = (p) => p.slice(0, Math.max(1, p.length - base(p).length - 1));
const join = (dir, name) => dir.replace(/[\\/]$/, "") + (dir.includes("\\") ? "\\" : "/") + name;

async function loadMonaco() {
  if (!document.querySelector(`link[href="${VENDOR}monaco.css"]`)) {
    const l = document.createElement("link");
    l.rel = "stylesheet";
    l.href = `${VENDOR}monaco.css`;
    document.head.append(l);
  }
  self.MonacoEnvironment ||= { getWorker: (_, label) => new Worker(`${VENDOR}${LABELS[label] || "editor"}.worker.js`) };
  const monaco = await import(`${VENDOR}monaco.js`);
  const ts = monaco.typescript || monaco.languages.typescript;
  for (const lang of [ts.typescriptDefaults, ts.javascriptDefaults]) {
    lang.setCompilerOptions({ target: ts.ScriptTarget.ESNext, module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.NodeJs, jsx: ts.JsxEmit.ReactJSX, allowJs: true, allowNonTsExtensions: true, esModuleInterop: true });
    // Only open files are known here, so what an import points at cannot be checked.
    lang.setDiagnosticsOptions({ diagnosticCodesToIgnore: [2307, 2792, 7016, 2875, 5097, 2691] });
  }
  return monaco;
}

// The theme's own colours, whatever notation they are in, as the #rrggbbaa the editor wants.
function themeFrom(root) {
  const probe = document.createElement("i");
  probe.style.setProperty("transition", "none", "important");   // a theme change fades, and the colours wanted are the final ones
  root.append(probe);
  const dot = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d", { willReadFrequently: true });
  const hex = (css) => {
    probe.style.color = "";
    probe.style.color = css;
    dot.clearRect(0, 0, 1, 1);
    dot.fillStyle = getComputedStyle(probe).color;
    dot.fillRect(0, 0, 1, 1);
    return [...dot.getImageData(0, 0, 1, 1).data].map((v) => v.toString(16).padStart(2, "0")).join("");
  };
  const v = (name, part) => `#${hex(part ? `color-mix(in srgb, var(--${name}) ${part}%, transparent)` : `var(--${name})`)}`;
  const t = (css) => hex(`color-mix(in srgb, ${css} 100%, transparent)`).slice(0, 6);
  const dark = document.documentElement.dataset.theme === "dark";
  const ink = dark ? "#d4d4d4" : "#37352f";
  const theme = {
    base: dark ? "vs-dark" : "vs", inherit: true,
    rules: [
      { token: "", foreground: t(ink) }, { token: "comment", foreground: t(dark ? "#7d7d7a" : "#8f8d86"), fontStyle: "italic" },
      { token: "keyword", foreground: t(dark ? "#b7a6f0" : "#6b4fbb") }, { token: "string", foreground: t(dark ? "#7fc3a6" : "#3f7f5f") },
      { token: "number", foreground: t(dark ? "#e0b072" : "#a8641e") }, { token: "type", foreground: t(dark ? "#7fb8dc" : "#2f6fa7") },
      { token: "tag", foreground: t(dark ? "#e59a8e" : "#b8503f") }, { token: "attribute.name", foreground: t(dark ? "#7fb8dc" : "#2f6fa7") },
    ],
    colors: {
      "editor.background": v("paper"), "editor.foreground": `#${t(ink)}`, "editorLineNumber.foreground": v("muted", 60), "editorLineNumber.activeForeground": v("text"),
      "editor.lineHighlightBackground": v("hover"), "editor.lineHighlightBorder": "#00000000", "editor.selectionBackground": v("accent", 34), "editor.inactiveSelectionBackground": v("accent", 18),
      "editorCursor.foreground": v("accent"), "editorIndentGuide.background1": v("border"), "editorIndentGuide.activeBackground1": v("border-2"),
      "editorWidget.background": v("float"), "editorWidget.border": v("border-2"), "editorHoverWidget.background": v("float"), "editorHoverWidget.border": v("border-2"),
      "editorSuggestWidget.background": v("float"), "editorSuggestWidget.border": v("border-2"), "editorSuggestWidget.selectedBackground": v("accent", 24),
      "input.background": v("surface"), "input.border": v("border-2"), "focusBorder": v("accent", 60), "editorError.foreground": v("bad"), "editorWarning.foreground": v("warn"),
      "editorOverviewRuler.border": "#00000000", "scrollbarSlider.background": v("muted", 22), "scrollbarSlider.hoverBackground": v("muted", 40), "scrollbar.shadow": "#00000000",
    },
  };
  probe.remove();
  return theme;
}

export async function render(el, ctx) {
  const { h, icon } = ctx;
  const before = () => ctx.state.byProject?.[project || ""] || {};   // how this project was left
  let project;                                     // the open project's id, null for a file outside any
  let root = "";
  const open = new Set();      // folders shown open
  const kids = new Map();                          // folder -> its items
  let marked = null;                               // the row new files go beside, and that Rename and Trash act on
  let sideTab = "files";
  let found = null;                                // results of Go to file
  let groups = [];                                 // {el, strip, host, editor, paths, active}
  let current = null;                              // the group in use
  let column = false;                    // groups one above the other
  let showProblems = false;
  let closed = false;

  // ---- layout ----
  const sideTabs = h("div", { class: "segmented" });
  const iconBtn = (name, title, run) => h("button", { type: "button", class: "icon-btn", title, "aria-label": title, onclick: run }, icon(name, 15));
  const menu = ctx.uiSelect({ actionLabel: "Actions", class: "code-menu", options: [], onchange: ({ value }) => ROW_ACTIONS[value]?.(marked) });
  const filter = h("input", { class: "code-find", type: "search", placeholder: "Go to file", "aria-label": "Go to file" });
  const rootName = h("button", { type: "button", class: "code-root-name", title: "Switch project", onclick: () => ctx.command("project.switch") });
  const tree = h("ul", { class: "code-tree", role: "tree", "aria-label": "Files" });
  const filesPane = h("div", { class: "code-pane" }, filter,
    h("div", { class: "code-root" }, rootName, h("span", { class: "grow" }), iconBtn("plus", "New file", () => newFile()), iconBtn("folder_plus", "New folder", () => newFolder())), tree, menu);
  const query = h("input", { class: "code-find", type: "search", placeholder: "Search in files", "aria-label": "Search in files" });
  const caseBtn = h("button", { type: "button", class: "code-opt", title: "Match case", "aria-label": "Match case", "aria-pressed": "false", onclick: () => flip(caseBtn) }, "Aa");
  const regexBtn = h("button", { type: "button", class: "code-opt", title: "Use a regular expression", "aria-label": "Use a regular expression", "aria-pressed": "false", onclick: () => flip(regexBtn) }, ".*");
  const results = h("div", { class: "code-results" });
  const searchPane = h("div", { class: "code-pane" }, h("div", { class: "code-search-row" }, query, caseBtn, regexBtn), results);
  const side = h("aside", { class: "code-side" }, h("div", { class: "code-side-head" }, sideTabs), filesPane, searchPane);
  const area = h("div", { class: "code-groups" });
  const problems = h("div", { class: "code-problems", role: "region", "aria-label": "Problems" });
  const askInput = h("input", { class: "code-ask-input", placeholder: "Ask about this code, or say what to change", "aria-label": "Ask Atomic about this code" });
  const askBar = h("form", { class: "code-ask", hidden: true, onsubmit: (e) => { e.preventDefault(); ask(); } }, icon("spark", 14), askInput, h("button", { type: "submit", class: "primary" }, "Ask"));
  const problemsBtn = h("button", { type: "button", class: "code-stat", "aria-label": "Problems", onclick: () => { showProblems = !showProblems; drawProblems(); remember(); } });
  const where = h("span", { class: "code-stat-text" });
  const note = h("span", { class: "code-stat-text", role: "status" });
  const askBtn = h("button", { type: "button", class: "code-stat", title: "Ask Atomic about this code", onclick: () => { askBar.hidden = !askBar.hidden; if (!askBar.hidden) askInput.focus(); } }, icon("spark", 13), "Ask");
  const sideBtn = h("button", { type: "button", class: "code-stat code-side-btn", onclick: () => view.classList.toggle("show-side") }, icon("folder", 13), "Files");
  const status = h("div", { class: "code-status" }, sideBtn, problemsBtn, note, h("span", { class: "grow" }), where,
    h("button", { type: "button", class: "code-stat", onclick: () => ctx.open("terminal") }, icon("terminal", 13), "Terminal"), askBtn);
  const main = h("div", { class: "code-main" }, area, problems, askBar, status);
  const view = h("div", { class: "code-view" }, side, main);
  const chooser = ctx.projectChooser();
  const start = h("div", { class: "code-start" }, chooser);
  view.hidden = true;
  el.append(h("div", { class: "code" }, start, view));
  ctx.collapsible(view);

  // Which project: asked when the panel opens, unless a file was asked for or this panel had one before a reload.
  const known = (id) => ctx.projects.some((p) => p.id === id && !p.missing);
  let wanted = [ctx.params.project, ctx.state.project].find(known);
  let ready = false;
  ctx.on("project-changed", (id) => { wanted = id; if (ready && id !== project) enter(id); });
  ctx.on("projects-changed", chooser.draw);

  const monaco = await loadMonaco();
  if (closed) return;
  const docs = (self.atomicCodeDocs ||= new Map());  // path -> {path, model, modified, exact, clean, users, changed: Set}
  const paint = () => { monaco.editor.defineTheme("atomic", themeFrom(el)); monaco.editor.setTheme("atomic"); };
  paint();
  let painting = 0;
  const themeWatch = new MutationObserver(() => { cancelAnimationFrame(painting); painting = requestAnimationFrame(() => { paint(); for (const g of groups) g.editor.updateOptions(look()); }); });
  themeWatch.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "data-style", "style"] });
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const look = () => ({ fontSize: Math.max(11, parseFloat(css("--fs")) - 1 || 13), fontFamily: css("--mono") || "monospace" });

  function remember() {
    if (project === undefined) return;
    ctx.state.byProject = { ...ctx.state.byProject, [project || ""]: { expanded: [...open], side: sideTab, column, problems: showProblems, at: groups.indexOf(current), groups: groups.map((g) => ({ paths: g.paths, active: g.active })) } };
    if (current?.active) ctx.setParams({ file: current.active });
  }

  // ---- open files ----
  const dirty = (d) => d.model.getAlternativeVersionId() !== d.clean;
  const drafts = () => { try { return JSON.parse(localStorage.getItem(DRAFTS)) || {}; } catch { return {}; } };
  function setDraft(d) {
    const all = drafts();
    if (dirty(d)) all[d.path] = { text: d.model.getValue(undefined, true), modified: d.modified };
    else if (!(d.path in all)) return;
    else delete all[d.path];
    try { localStorage.setItem(DRAFTS, JSON.stringify(all)); } catch { /* too large to keep */ }
  }

  async function docFor(path) {
    if (docs.has(path)) return docs.get(path);
    const f = await ctx.call("load", { path });
    if (docs.has(f.path)) return docs.get(f.path);
    const model = monaco.editor.createModel(f.text, undefined, monaco.Uri.file(f.path));
    const d = { path: f.path, model, modified: f.modified, exact: f.exact, users: 0, changed: new Set(), timer: 0 };
    d.clean = model.getAlternativeVersionId();
    docs.set(d.path, d);
    const draft = drafts()[d.path];
    if (draft && draft.text !== f.text) { setText(d, draft.text); d.modified = draft.modified; }
    model.onDidChangeContent(() => {
      clearTimeout(d.timer);
      d.timer = setTimeout(() => { if (docs.get(d.path) === d) { setDraft(d); lint(d); } }, 500);
      for (const fn of d.changed) fn();
    });
    lint(d);
    return d;
  }

  // An edit rather than a new value, so undo still works and the cursor stays.
  function setText(d, text) {
    d.model.pushEditOperations([], [{ range: d.model.getFullModelRange(), text }], () => null);
  }

  function release(path, always) {
    const d = docs.get(path);
    if (!d) return;
    d.changed.delete(refresh);
    if (--d.users > 0 && !always) return;
    clearTimeout(d.timer);
    docs.delete(path);
    d.model.dispose();
  }

  async function lint(d) {
    if (!/\.(pyi?|toml)$/i.test(d.path)) return;   // the editor checks JavaScript, TypeScript, JSON, CSS and HTML itself
    const version = d.model.getVersionId();
    let r;
    try { r = await ctx.call("lint", { path: d.path, text: d.model.getValue() }); } catch { return; }
    if (d.model.isDisposed() || d.model.getVersionId() !== version) return;
    monaco.editor.setModelMarkers(d.model, "check", r.problems.map((p) => ({ startLineNumber: p.line, startColumn: p.column, endLineNumber: p.end_line, endColumn: p.end_column,
      message: p.message, code: p.code || undefined, severity: p.severity === "error" ? monaco.MarkerSeverity.Error : monaco.MarkerSeverity.Warning })));
  }

  // The file changed outside the editor: the assistant, another panel or another program wrote it.
  async function fromDisk(d) {
    let f;
    try { f = await ctx.call("load", { path: d.path }); }
    catch { if (!dirty(d)) for (const g of [...groups]) if (g.paths.includes(d.path)) drop(g, d.path); return; }
    if (docs.get(d.path) !== d || f.modified === d.modified) return;
    if (f.text === d.model.getValue(undefined, true)) { d.modified = f.modified; d.clean = d.model.getAlternativeVersionId(); refresh(); return; }
    if (dirty(d)) { say(`${base(d.path)} also changed outside this editor.`); return; }
    const before = d.model.getLinesContent();
    setText(d, f.text);
    d.modified = f.modified;
    d.exact = f.exact;
    d.clean = d.model.getAlternativeVersionId();
    setDraft(d);
    const after = d.model.getLinesContent();
    let a = 0, b = 0;
    while (a < before.length && a < after.length && before[a] === after[a]) a++;
    while (b < before.length - a && b < after.length - a && before[before.length - 1 - b] === after[after.length - 1 - b]) b++;
    const first = Math.min(a + 1, after.length), last = Math.max(first, after.length - b);
    for (const g of groups) if (g.active === d.path) {
      const glow = g.editor.createDecorationsCollection([{ range: new monaco.Range(first, 1, last, 1), options: { isWholeLine: true, className: "code-changed" } }]);
      g.editor.revealLineInCenterIfOutsideViewport(first);
      setTimeout(() => glow.clear(), 2600);
    }
    refresh();
  }

  async function save(d = docs.get(current?.active)) {
    if (!d || !dirty(d)) return true;
    if (!d.exact) { ctx.toast("This file is too large, or not plain UTF-8 text, so it is read-only here.", true); return false; }
    const version = d.model.getAlternativeVersionId();
    const text = d.model.getValue(undefined, true);
    say("Saving…");
    let r;
    try { r = await ctx.call("save", { path: d.path, text, modified: d.modified }); }
    catch (e) {
      say("");
      if (!/changed or removed/.test(e.message)) { ctx.toast(e.message, true); return false; }
      const over = await ctx.uiConfirm({ title: `${base(d.path)} changed outside this editor`, message: "Saving now replaces what is on disk with what you have here.", confirmLabel: "Replace it", danger: true });
      if (!over) return false;
      try { r = await ctx.call("save", { path: d.path, text }); } catch (again) { ctx.toast(again.message, true); return false; }
    }
    d.modified = r.modified;
    d.clean = version;
    setDraft(d);
    say("Saved", 1500);
    for (const fn of d.changed) fn();
    return true;
  }

  async function format() {
    const d = docs.get(current?.active);
    if (!d) return;
    if (!/\.pyi?$/i.test(d.path)) { await current.editor.getAction("editor.action.formatDocument")?.run(); return; }
    try { const r = await ctx.call("tidy", { path: d.path, text: d.model.getValue() }); if (r.text !== d.model.getValue()) setText(d, r.text); } catch (e) { ctx.toast(e.message, true); }
  }

  // ---- groups of tabs ----
  function makeGroup(after) {
    const strip = h("div", { class: "code-tabs", role: "tablist" });
    const host = h("div", { class: "code-host" });
    const blank = h("div", { class: "code-blank" }, icon("code", 26), h("div", {}, "Open a file from the list, or ask Atomic to write one."));
    const g = { strip, host, blank, paths: [], active: null, views: new Map() };
    const tools = h("div", { class: "code-tools" }, iconBtn("format", "Format this file", () => { use(g); format(); }),
      iconBtn("split_right", "Split right", () => split(g, false)), iconBtn("split_down", "Split down", () => split(g, true)));
    g.el = h("section", { class: "code-group" }, h("div", { class: "code-bar" }, strip, tools), h("div", { class: "code-body" }, host, blank));
    g.editor = monaco.editor.create(host, { ...look(), model: null, theme: "atomic", automaticLayout: true, editContext: false, minimap: { enabled: false }, scrollBeyondLastLine: false, fixedOverflowWidgets: true,
      padding: { top: 8, bottom: 8 }, smoothScrolling: true, renderLineHighlight: "line", lineNumbersMinChars: 3, stickyScroll: { enabled: false }, scrollbar: { verticalScrollbarSize: 9, horizontalScrollbarSize: 9 }, tabSize: 2, detectIndentation: true });
    g.editor.onDidFocusEditorText(() => use(g));
    g.editor.onDidChangeCursorPosition(() => { if (g === current) drawWhere(); });
    g.el.addEventListener("dragover", (e) => { if (!e.dataTransfer.types.includes("text/code-tab")) return; e.preventDefault(); g.el.classList.toggle("drop-side", atEdge(g, e)); g.el.classList.add("drop"); });
    g.el.addEventListener("dragleave", (e) => { if (!g.el.contains(e.relatedTarget)) g.el.classList.remove("drop", "drop-side"); });
    g.el.addEventListener("drop", (e) => {
      if (!e.dataTransfer.types.includes("text/code-tab")) return;
      e.preventDefault();
      g.el.classList.remove("drop", "drop-side");
      const { from, path } = JSON.parse(e.dataTransfer.getData("text/code-tab"));
      const source = groups[from];
      if (!source?.paths.includes(path)) return;
      const to = atEdge(g, e) ? makeGroup(g) : g;
      if (to === source) return;
      put(to, docs.get(path));
      drop(source, path);
      activate(to, path);
    });
    groups.splice(after ? groups.indexOf(after) + 1 : groups.length, 0, g);
    arrange();
    return g;
  }
  const atEdge = (g, e) => { const r = g.el.getBoundingClientRect(); return column ? e.clientY > r.bottom - r.height / 4 : e.clientX > r.right - r.width / 4; };

  // Groups side by side with a strip between them to drag.
  function arrange() {
    area.classList.toggle("column", column);
    area.replaceChildren(...groups.flatMap((g, i) => (i ? [divider(groups[i - 1], g), g.el] : [g.el])));
  }
  function divider(a, b) {
    const bar = h("div", { class: "code-divider", role: "separator" });
    bar.onpointerdown = (e) => {
      const size = (g) => g.el.getBoundingClientRect()[column ? "height" : "width"];
      const from = column ? e.clientY : e.clientX, one = size(a), both = one + size(b);
      const share = (parseFloat(a.el.style.flexGrow) || 1) + (parseFloat(b.el.style.flexGrow) || 1);
      bar.setPointerCapture(e.pointerId);
      bar.onpointermove = (m) => {
        const part = Math.max(0.12, Math.min(0.88, (one + (column ? m.clientY : m.clientX) - from) / both));
        a.el.style.flexGrow = share * part;
        b.el.style.flexGrow = share * (1 - part);
      };
      bar.onlostpointercapture = () => { bar.onpointermove = null; };
    };
    return bar;
  }

  function use(g) {
    if (current === g) return;
    current = g;
    refresh();
    remember();
  }

  function split(g, down) {
    const path = g.active;
    if (groups.length === 1) column = down;
    const to = makeGroup(g);
    if (column !== down) { column = down; arrange(); }
    if (path) { put(to, docs.get(path)); activate(to, path); } else use(to);
  }

  function put(g, d) {
    if (g.paths.includes(d.path)) return;
    g.paths.splice(g.active ? g.paths.indexOf(g.active) + 1 : g.paths.length, 0, d.path);
    d.users++;
    d.changed.add(refresh);
  }

  function activate(g, path, line, column_) {
    if (g.active && g.active !== path) g.views.set(g.active, g.editor.saveViewState());
    const d = docs.get(path);
    if (g.editor.getModel() !== d.model) {
      g.editor.setModel(d.model);
      if (g.views.has(path)) g.editor.restoreViewState(g.views.get(path));
    }
    g.active = path;
    g.editor.updateOptions({ readOnly: !d.exact, ariaLabel: `${base(path)} editor` });
    if (line) {
      g.editor.setPosition({ lineNumber: line, column: column_ || 1 });
      g.editor.revealLineInCenter(line);
    }
    current = g;
    marked = { path, dir: false };
    view.classList.remove("show-side");
    refresh();
    reveal(path);
    remember();
  }

  async function openFile(path, { line, column: col, group, focus = true } = {}) {
    let d;
    try { d = await docFor(path); } catch (e) { ctx.toast(e.message, true); return; }
    if (closed) return;
    const g = group || groups.find((x) => x === current) || groups[0];
    const there = g.paths.includes(d.path) ? g : groups.find((x) => x.active === d.path) || g;
    put(there, d);
    activate(there, d.path, line, col);
    if (focus) there.editor.focus();
  }

  // Take a tab away without asking.
  function drop(g, path) {
    const i = g.paths.indexOf(path);
    if (i < 0) return;
    g.paths.splice(i, 1);
    g.views.delete(path);
    const next = g.paths[Math.min(i, g.paths.length - 1)];
    if (g.active === path) {
      g.active = null;
      g.editor.setModel(null);
      if (next) activate(g, next);
    }
    if (groups.some((x) => x !== g && x.paths.includes(path))) docs.get(path).users--;
    else release(path);
    if (!g.paths.length && groups.length > 1) {
      groups = groups.filter((x) => x !== g);
      g.editor.dispose();
      arrange();
      if (current === g) { current = null; use(groups[Math.max(0, groups.length - 1)]); }
    }
    refresh();
    remember();
  }

  async function closeTab(g, path) {
    const d = docs.get(path);
    if (d && dirty(d) && d.users === 1) {
      const gone = await ctx.uiConfirm({ title: `${base(path)} is not saved`, message: "Closing it throws away your changes.", confirmLabel: "Close without saving", danger: true });
      if (!gone) return;
      d.clean = d.model.getAlternativeVersionId();
      setDraft(d);
    }
    drop(g, path);
  }

  // ---- drawing ----
  let frame = 0;
  const refresh = () => { frame ||= requestAnimationFrame(() => { frame = 0; if (!closed) { drawTabs(); drawProblems(); drawWhere(); drawTree(); } }); };

  function worst(path) {
    const d = docs.get(path);
    return d ? Math.max(0, ...monaco.editor.getModelMarkers({ resource: d.model.uri }).map((m) => m.severity)) : 0;
  }
  const level = (s) => (s >= 8 ? " bad" : s >= 4 ? " warn" : "");

  function drawTabs() {
    for (const [n, g] of groups.entries()) {
      g.el.classList.toggle("current", g === current && groups.length > 1);
      g.blank.hidden = !!g.active;
      g.host.hidden = !g.active;
      const twins = (p) => g.paths.filter((x) => base(x) === base(p)).length > 1;
      g.strip.replaceChildren(...g.paths.map((p) => {
        const d = docs.get(p);
        return h("div", { class: `code-tab${p === g.active ? " active" : ""}${level(worst(p))}`, role: "tab", tabindex: "0", "aria-selected": String(p === g.active), title: p, draggable: "true",
          onclick: () => { activate(g, p); g.editor.focus(); }, onkeydown: (e) => { if (e.key === "Enter") activate(g, p); },
          onauxclick: (e) => { if (e.button === 1) closeTab(g, p); },
          ondragstart: (e) => { e.dataTransfer.setData("text/code-tab", JSON.stringify({ from: n, path: p })); e.dataTransfer.effectAllowed = "move"; } },
        h("span", {}, base(p)), twins(p) ? h("span", { class: "code-dim" }, base(parent(p))) : null,
        h("button", { type: "button", class: `code-x${dirty(d) ? " dirty" : ""}`, title: dirty(d) ? "Not saved. Close" : "Close", "aria-label": `Close ${base(p)}`, onclick: (e) => { e.stopPropagation(); closeTab(g, p); } }, icon("x", 11)));
      }));
      g.strip.querySelector(".active")?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }

  const openPaths = () => [...new Set(groups.flatMap((g) => g.paths))];
  function drawProblems() {
    const all = openPaths().flatMap((p) => monaco.editor.getModelMarkers({ resource: docs.get(p).model.uri }).filter((m) => m.severity >= 4).map((m) => [p, m]));
    all.sort(([, a], [, b]) => b.severity - a.severity);
    const errors = all.filter(([, m]) => m.severity >= 8).length;
    problemsBtn.replaceChildren(h("span", { class: errors ? "bad" : "" }, `${errors} error${errors === 1 ? "" : "s"}`), h("span", { class: all.length - errors ? "warn" : "" }, `${all.length - errors} warning${all.length - errors === 1 ? "" : "s"}`));
    problemsBtn.setAttribute("aria-expanded", String(showProblems));
    problemsBtn.title = showProblems ? "Hide problems" : "Show problems";
    problems.hidden = !showProblems;
    if (!showProblems) return;
    problems.replaceChildren(...(all.length ? all.map(([p, m]) => h("button", { type: "button", class: "code-problem", onclick: () => openFile(p, { line: m.startLineNumber, column: m.startColumn }) },
      h("i", { class: `code-mark${level(m.severity)}` }), h("span", { class: "code-problem-text" }, m.message), h("span", { class: "code-dim" }, `${m.code ? `${m.code.value || m.code} · ` : ""}${base(p)}:${m.startLineNumber}`)))
      : [h("div", { class: "code-none" }, openPaths().length ? "No problems in the open files." : "Problems in open files show here.")]));
  }

  let quiet = 0;
  function say(text, ms) {
    clearTimeout(quiet);
    note.textContent = text;
    if (ms) quiet = setTimeout(() => { note.textContent = ""; }, ms);
  }

  function drawWhere() {
    const at = current?.active && current.editor.getPosition();
    const d = docs.get(current?.active);
    where.textContent = at ? `Ln ${at.lineNumber}, Col ${at.column}  ·  ${d.model.getLanguageId()}${d.exact ? "" : "  ·  read-only"}` : "";
  }

  // ---- files ----
  async function list(folder) {
    const r = await ctx.call("tree", { folder });
    kids.set(r.folder, r.items);
    return r;
  }

  async function loadTree() {
    try { root = (await list(root)).folder; } catch (e) { ctx.toast(e.message, true); return; }
    await Promise.all([...open].filter((f) => f !== root && f.startsWith(root)).map((f) => list(f).catch(() => open.delete(f))));
    drawTree();
  }

  async function toggle(folder) {
    if (open.has(folder)) open.delete(folder);
    else {
      open.add(folder);
      if (!kids.has(folder)) { try { await list(folder); } catch (e) { open.delete(folder); ctx.toast(e.message, true); } }
    }
    drawTree();
    remember();
  }

  // Open the folders above a file, so it can be seen in the list.
  async function reveal(path) {
    if (!root || !path.startsWith(root) || path === root) return;
    const above = [];
    for (let f = parent(path); f.length > root.length; f = parent(f)) above.unshift(f);
    for (const f of above) if (!open.has(f)) { open.add(f); if (!kids.has(f)) await list(f).catch(() => open.delete(f)); }
    if (!above.length) return;
    drawTree();
    tree.querySelector(".sel")?.scrollIntoView({ block: "nearest" });
  }

  function row(i, depth) {
    const on = current?.active === i.path;
    return h("li", { class: `code-row${on ? " sel" : ""}${marked?.path === i.path ? " marked" : ""}${level(worst(i.path))}`, role: "treeitem", tabindex: "0", title: i.path, "aria-label": i.name, "aria-selected": String(on), "aria-expanded": i.dir ? String(open.has(i.path)) : null,
      style: { paddingLeft: `${8 + depth * 13}px` },
      onclick: () => { marked = i; i.dir ? toggle(i.path) : openFile(i.path); },
      onkeydown: (e) => { if (e.key === "Enter") { marked = i; i.dir ? toggle(i.path) : openFile(i.path); } },
      oncontextmenu: (e) => {
        e.preventDefault();
        marked = i;
        drawTree();
        menu.setOptions([...(i.dir ? [{ value: "root", label: "Open as a project" }] : []), { value: "file", label: "New file here" }, { value: "folder", label: "New folder here" },
          { value: "rename", label: "Rename" }, { value: "trash", label: "Move to trash" }]);
        menu.openAt(e.clientX, e.clientY);
      } },
    i.dir ? icon(open.has(i.path) ? "chevron_down" : "chevron_right", 12) : h("i", { class: "code-gap" }), icon(i.dir ? "folder" : "file", 13), h("span", {}, i.name));
  }

  function drawTree() {
    rootName.replaceChildren(h("span", {}, root ? base(root) : "No project"), icon("chevron_down", 11));
    rootName.title = root ? `${root}. Click to switch project` : "Open a project";
    if (!root) { tree.replaceChildren(h("li", { class: "code-none" }, "This file is not in a project.")); return; }
    if (found) {
      tree.replaceChildren(...found.map((p) => h("li", { class: "code-row", role: "treeitem", tabindex: "0", title: p, "aria-label": base(p), onclick: () => { openFile(p); }, onkeydown: (e) => { if (e.key === "Enter") openFile(p); } },
        icon("file", 13), h("span", {}, base(p)), h("span", { class: "code-dim" }, parent(p).slice(root.length + 1)))), ...(found.length ? [] : [h("li", { class: "code-none" }, "No file has that name.")]));
      return;
    }
    const rows = [];
    const walk = (folder, depth) => { for (const i of kids.get(folder) || []) { rows.push(row(i, depth)); if (i.dir && open.has(i.path)) walk(i.path, depth + 1); } };
    walk(root, 0);
    tree.replaceChildren(...(rows.length ? rows : [h("li", { class: "code-none" }, "This folder is empty.")]));
  }

  const here = () => (!marked || !marked.path.startsWith(root) ? root : marked.dir ? marked.path : parent(marked.path));
  async function make(title, run) {
    const folder = here();
    const name = (await ctx.uiPrompt({ title, message: `In ${base(folder)}`, placeholder: "Name", confirmLabel: "Create" }))?.trim();
    if (!name) return;
    try { if (folder !== root) open.add(folder); await run(join(folder, name)); await list(folder); drawTree(); } catch (e) { ctx.toast(e.message, true); }
  }
  const newFile = () => make("New file", async (path) => { await ctx.call("save", { path, text: "", modified: 0 }); await openFile(path); });
  const newFolder = () => make("New folder", (path) => ctx.call("new_folder", { path }));
  const within = (p, folder) => p === folder || p.startsWith(join(folder, ""));

  const ROW_ACTIONS = {
    root: (i) => ctx.addProject(i.path).catch((e) => ctx.toast(e.message, true)),
    file: newFile,
    folder: newFolder,
    async rename(i) {
      const name = (await ctx.uiPrompt({ title: "Rename", value: i.name, confirmLabel: "Rename" }))?.trim();
      if (!name || name === i.name) return;
      const to = join(parent(i.path), name);
      const moved = openPaths().filter((p) => within(p, i.path));
      for (const p of moved) if (dirty(docs.get(p)) && !(await save(docs.get(p)))) return;
      try { await ctx.call("move", { path: i.path, to }); } catch (e) { ctx.toast(e.message, true); return; }
      for (const p of moved) for (const g of [...groups]) if (g.paths.includes(p)) {
        const was = g.active === p;
        await openFile(to + p.slice(i.path.length), { group: g, focus: was });
        drop(g, p);
      }
      await list(parent(i.path));
      drawTree();
    },
    async trash(i) {
      if (!(await ctx.uiConfirm({ title: "Move to trash", message: `Move "${i.name}" to the trash?`, confirmLabel: "Move to trash", danger: true }))) return;
      try { await ctx.call("delete", { path: i.path }); } catch (e) { ctx.toast(e.message, true); return; }
      for (const p of openPaths().filter((x) => within(x, i.path))) for (const g of [...groups]) drop(g, p);
      marked = null;
      await list(parent(i.path));
      drawTree();
    },
  };

  // ---- finding ----
  function showSide(tab, focus) {
    sideTab = tab;
    sideTabs.replaceChildren(...[["files", "Files"], ["search", "Search"]].map(([id, name]) => h("button", { type: "button", class: id === tab ? "active" : "", "aria-pressed": String(id === tab), onclick: () => showSide(id, true) }, name)));
    filesPane.hidden = tab !== "files";
    searchPane.hidden = tab !== "search";
    if (focus) {
      if (view.classList.contains("side-collapsed")) view.querySelector(":scope > .pane-toggle")?.click();
      view.classList.add("show-side");
      const box = tab === "files" ? filter : query;
      box.focus();
      box.select();
    }
    remember();
  }
  function flip(btn) { btn.setAttribute("aria-pressed", String(btn.getAttribute("aria-pressed") !== "true")); btn.classList.toggle("active"); searchNow(); }

  // Runs after typing pauses, and only the newest answer is drawn.
  function later(run) {
    let timer = 0, n = 0;
    return () => { clearTimeout(timer); const mine = ++n; timer = setTimeout(() => run(() => mine === n && !closed), 250); };
  }
  const findNow = later(async (newest) => {
    const q = filter.value.trim();
    if (!q) { found = null; drawTree(); return; }
    try { const r = await ctx.call("find_file", { query: q, folder: root }); if (newest()) { found = r.paths; drawTree(); } } catch (e) { ctx.toast(e.message, true); }
  });
  const searchNow = later(async (newest) => {
    if (!query.value.trim()) { results.replaceChildren(); return; }
    let r;
    try { r = await ctx.call("find_text", { query: query.value, folder: root, case: caseBtn.classList.contains("active"), regex: regexBtn.classList.contains("active") }); }
    catch (e) { if (newest()) results.replaceChildren(h("div", { class: "code-none" }, e.message)); return; }
    if (!newest()) return;
    const files = Map.groupBy(r.hits, (x) => x.path);
    results.replaceChildren(h("div", { class: "code-count" }, r.hits.length ? `${r.hits.length} in ${files.size} file${files.size === 1 ? "" : "s"}${r.note ? `. ${r.note}` : ""}` : "Nothing found."),
      ...[...files].map(([p, hits]) => h("div", { class: "code-hits" }, h("div", { class: "code-hit-file", title: p }, base(p), h("span", { class: "code-dim" }, parent(p).slice(root.length + 1))),
        ...hits.map((x) => {
          const a = x.column - 1, from = Math.max(0, a - 24);
          return h("button", { type: "button", class: "code-hit", onclick: () => openFile(p, { line: x.line, column: x.column }) }, h("span", { class: "code-dim" }, String(x.line)),
            h("span", {}, from ? "…" : "", x.text.slice(from, a).trimStart(), h("mark", {}, x.text.slice(a, a + x.length)), x.text.slice(a + x.length)));
        }))));
  });
  filter.addEventListener("input", findNow);
  filter.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && found?.length) { openFile(found[0]); filter.value = ""; found = null; }
    if (e.key === "Escape" && filter.value) { e.stopPropagation(); filter.value = ""; found = null; drawTree(); }
  });
  query.addEventListener("input", searchNow);

  // ---- the assistant ----
  function selection() {
    const s = current?.active && current.editor.getSelection();
    return s && !s.isEmpty() ? { from: s.startLineNumber, to: s.endLineNumber, text: current.editor.getModel().getValueInRange(s) } : null;
  }
  function about() {
    if (!current?.active) return root ? `the code folder ${root}` : "";
    const s = selection();
    return `the code file ${current.active}${s ? `, lines ${s.from} to ${s.to} selected` : `, cursor at line ${current.editor.getPosition()?.lineNumber || 1}`}`;
  }
  async function ask() {
    const text = askInput.value.trim();
    if (!text) return;
    for (const p of openPaths()) if (dirty(docs.get(p)) && !(await save(docs.get(p)))) return;   // it reads the files on disk
    askInput.value = "";
    askBar.hidden = true;
    ctx.reference();
    ctx.ask(text);
  }

  // ---- wiring ----
  view.addEventListener("keydown", (e) => {
    if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
    const key = e.key.toLowerCase();
    const run = key === "s" ? () => save() : key === "p" && !e.shiftKey ? () => showSide("files", true) : key === "f" && e.shiftKey ? () => showSide("search", true)
      : key === "i" && !e.shiftKey ? () => askBtn.click() : null;
    if (!run) return;
    e.preventDefault();
    e.stopPropagation();
    run();
  }, true);

  const markers = monaco.editor.onDidChangeMarkers(refresh);
  const recheck = () => { for (const p of openPaths()) fromDisk(docs.get(p)); };
  const relist = async (folders) => { await Promise.all(folders.filter((f) => kids.has(f)).map((f) => list(f).catch(() => kids.delete(f)))); if (!closed) drawTree(); };
  const onFocus = () => { recheck(); relist([...kids.keys()]); };
  window.addEventListener("focus", onFocus);
  ctx.on("server:files_changed", ({ paths }) => {
    if (project === undefined) return;
    for (const p of openPaths()) if (paths.some((x) => within(p, x))) fromDisk(docs.get(p));
    relist([...new Set(paths.map(parent))]);
  });
  ctx.on("server:terminal_run", onFocus);
  ctx.onClose(() => {
    closed = true;
    window.removeEventListener("focus", onFocus);
    themeWatch.disconnect();
    markers.dispose();
    leave();
  });
  ctx.expose({
    refresh: onFocus,
    current: about,
    context: () => (current?.active ? { label: base(current.active), detail: `${about()}${selection() ? `: ${selection().text.slice(0, 1500)}` : ""}` } : root ? { label: base(root), detail: about() } : null),
    navigate: (p) => {
      if (p.project && p.project !== project) ctx.openProject(p.project);
      if (p.file && (p.line || p.file !== current?.active)) show(p.file, { line: p.line });
    },
    // Live voice types here: the editor is not an ordinary text field.
    typeText: (text, replace) => {
      const e = current?.editor;
      if (!e?.getModel() || e.getOption(monaco.editor.EditorOption.readOnly)) return false;
      if (replace) e.setSelection(e.getModel().getFullModelRange());
      e.pushUndoStop();
      e.executeEdits("voice", [{ range: e.getSelection(), text, forceMoveMarkers: true }]);
      e.pushUndoStop();
      return true;
    },
  });

  // Put everything away. Unsaved text stays as drafts and comes back with the file.
  function leave() {
    for (const p of openPaths()) setDraft(docs.get(p));
    for (const g of groups) {
      for (const p of g.paths) { const d = docs.get(p); if (d && --d.users <= 0) { clearTimeout(d.timer); docs.delete(p); d.model.dispose(); } else d?.changed.delete(refresh); }
      g.editor.dispose();
    }
    groups = [];
    current = null;
  }

  let entering = 0;
  /** Open a project as it was left, or with null and `bare` an editor with no project. null alone asks which. */
  async function enter(id, bare) {
    const mine = ++entering;
    if (project !== undefined) remember();
    leave();
    project = known(id) ? id : bare ? null : undefined;
    ctx.state.project = project || null;
    start.hidden = project !== undefined;
    view.hidden = project === undefined;
    if (project === undefined) { area.replaceChildren(); chooser.draw(); return; }
    const was = before();
    root = ctx.projects.find((p) => p.id === project)?.path || "";
    open.clear();
    for (const f of was.expanded || []) open.add(f);
    kids.clear();
    marked = found = null;
    filter.value = query.value = "";
    results.replaceChildren();
    column = !!was.column;
    showProblems = !!was.problems;
    sideTab = was.side === "search" ? "search" : "files";
    const first = was.groups?.length ? was.groups : [{ paths: [] }];
    const read = await Promise.all(first.map((g) => Promise.all(g.paths.map((p) => docFor(p).catch(() => null)))));   // null: it is gone
    if (closed || mine !== entering) return;
    for (const [i, g] of first.entries()) {
      const there = read[i].filter(Boolean);
      if (!there.length && i) continue;
      const to = makeGroup();
      for (const d of there) put(to, d);
      to.active = null;
      const on = there.find((d) => d.path === g.active) || there[0];
      if (on) activate(to, on.path);
    }
    if (groups.length > 1 && !groups[0].paths.length) { groups.shift().editor.dispose(); arrange(); }
    current = groups[was.at] || groups[0];
    showSide(sideTab);
    if (root) await loadTree(); else drawTree();
    refresh();
  }

  // Show a file, in the project it belongs to.
  async function show(path, at) {
    const home = ctx.projectOf(path);
    if (home && home.id !== project) { const going = enter(home.id); ctx.openProject(home.id); await going; }
    else if (project === undefined) await enter(null, true);
    await openFile(path, at);
  }

  ready = true;
  if (ctx.params.file && !known(wanted)) await show(ctx.params.file, { line: ctx.params.line, focus: false });
  else {
    await enter(wanted ?? null);
    if (project && ctx.params.file && ctx.params.file !== current?.active) await show(ctx.params.file, { line: ctx.params.line, focus: false });
  }
}
