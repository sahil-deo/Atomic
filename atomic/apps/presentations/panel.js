// Presentations panel: the decks (markdown files), one slide at a time, an editor with a live slide, presenting and PDF.
//
// The slides arrive as HTML the core has already made safe (core/markdown.py). Pictures kept beside the deck come
// with data-src and links to other files with data-link; both are filled in here.

// The ids are THEMES in app.py; the looks are .deck-slide[data-deck] in app.css.
const THEMES = { auto: "Match app", light: "Light", dark: "Dark", paper: "Paper", terminal: "Terminal", bold: "Bold" };

export function render(el, ctx) {
  const { h, icon } = ctx;
  let decks = [];
  let deck = null;          // {path, text, modified, exact, title, theme, slides}
  let at = 0;               // the slide shown, from 0
  let editing = false;
  let dirty = false;
  let printing = null;      // ends the PDF export under way
  let show = null;          // the running presentation: {draw, close}
  let turn = 0;             // which open() is the latest
  let saveTimer = null;
  let previewTimer = null;
  let saving = Promise.resolve();
  const pictures = new Map();   // "path\nsrc" -> promise of an object URL

  const list = h("ul", { class: "app-list files-list" });
  const view = h("div", { class: "files-preview deck-view" });
  const main = h("div", { class: "files-main" }, list, view);
  ctx.collapsible(main);
  el.append(h("div", { class: "files" },
    h("div", { class: "app-toolbar" },
      h("button", { type: "button", onclick: () => create() }, icon("plus", 14), "New presentation"),
      h("button", { type: "button", title: "Show any markdown file as slides", onclick: () => openOther() }, icon("folder", 14), "Open file")),
    main));

  const fail = (e) => ctx.toast(e.message, true);
  const fileName = (path) => path.split(/[\\/]/).pop();
  const count = (n) => `${n} slide${n === 1 ? "" : "s"}`;
  const decode = (s) => { try { return decodeURIComponent(s); } catch { return s; } };
  const slug = (text) => text.toLowerCase().trim().replace(/[^\p{L}\p{N}\s_-]/gu, "").replace(/\s/g, "-");

  // ---- one slide

  function pictureUrl(path, src) {
    const key = `${path}\n${src}`;
    if (!pictures.has(key)) {
      pictures.set(key, ctx.call("picture", { path, src }).then((r) => {
        const bytes = Uint8Array.from(atob(r.base64), (c) => c.charCodeAt(0));
        return URL.createObjectURL(new Blob([bytes], { type: r.mime_type }));
      }));
    }
    return pictures.get(key);
  }

  function dropPictures() {
    for (const p of pictures.values()) p.then((u) => URL.revokeObjectURL(u), () => {});
    pictures.clear();
  }

  function missing(img) {
    const src = img.dataset.src || img.getAttribute("src") || "";
    img.replaceWith(h("span", { class: "deck-missing" }, icon("x", 14), `Picture not found: ${img.alt || (src.startsWith("data:") ? "embedded" : src)}`));
  }

  // Text is sized to the slide, so it looks the same at any size. A slide with too much on it gets smaller text.
  function fit(body) {
    if (!body.clientHeight) return;
    let size = 1;
    body.style.setProperty("--fit", size);
    while (size > 0.4 && (body.scrollHeight > body.clientHeight + 1 || body.scrollWidth > body.clientWidth + 1)) {
      size -= 0.05;
      body.style.setProperty("--fit", size.toFixed(2));
    }
  }

  const sizes = new ResizeObserver((all) => all.forEach((x) => fit(x.target)));

  const look = () => (deck && deck.theme !== "auto" ? deck.theme : null);

  function slideEl(slide) {
    const body = h("div", { class: "deck-body", html: slide?.html || "" });
    const kids = [...body.children];
    if (kids.length && kids.length < 5 && kids[0].matches("h1") && kids.every((k) => k.matches("h1, h2, h3, p:not(:has(img))"))) body.classList.add("lead");
    if (kids.some((k) => k.matches("p") && k.children.length === 1 && k.firstElementChild.matches("img") && !k.textContent.trim())) body.classList.add("pictured");
    for (const img of body.querySelectorAll("img")) {
      img.addEventListener("load", () => fit(body));
      img.addEventListener("error", () => missing(img));
      if (img.dataset.src) pictureUrl(deck.path, img.dataset.src).then((u) => { img.src = u; }, () => { missing(img); fit(body); });
    }
    body.addEventListener("click", (e) => {
      const a = e.target.closest("a");
      if (!a) return;
      e.stopPropagation();   // a link does not also turn the page
      if (a.dataset.link === undefined) return;
      e.preventDefault();
      follow(a.dataset.link);
    });
    sizes.observe(body);
    return h("div", { class: "deck-slide", "data-deck": look() }, body);
  }

  function swap(box, ...slides) {
    box.querySelectorAll(".deck-body").forEach((b) => sizes.unobserve(b));
    box.replaceChildren(...slides);
  }

  function slideFor(anchor) {
    const want = slug(anchor);
    const to = deck.slides.findIndex((s) => [...h("div", { html: s.html }).querySelectorAll("h1,h2,h3,h4,h5,h6")].some((x) => slug(x.textContent) === want));
    return to < 0 && /^(slide-?)?\d+$/.test(want) ? Number(want.replace(/\D/g, "")) - 1 : to;
  }

  /** A link inside the deck (#3 or #a-heading), to another markdown file, or to any other file. */
  function follow(link) {
    let [file, anchor = ""] = link.split("#");
    file = decode(file);
    anchor = decode(anchor);
    if (!file) {
      const to = slideFor(anchor);
      if (deck.slides[to]) go(to);
      else ctx.toast(`No slide is called ${anchor || "that"}.`, true);
      return;
    }
    const folder = deck.path.slice(0, deck.path.length - fileName(deck.path).length);
    const path = /^([\\/]|[a-z]:)/i.test(file) ? file : folder + file;
    if (/\.(md|markdown)$/i.test(file)) return open(path, 0);
    show?.close();
    ctx.open("files", { folder: path.replace(/[\\/][^\\/]*$/, ""), file: path });
  }

  // ---- the open deck

  const stage = h("div", { class: "deck-stage", tabindex: "0", "aria-label": "Slide" });
  const notes = h("div", { class: "deck-notes" });
  const strip = h("div", { class: "deck-strip" });
  const where = h("span", { class: "meta deck-where", "aria-live": "polite" });
  const prev = h("button", { type: "button", class: "icon-btn", title: "Previous slide", "aria-label": "Previous slide", onclick: () => go(at - 1) }, icon("chevron_left", 14));
  const next = h("button", { type: "button", class: "icon-btn", title: "Next slide", "aria-label": "Next slide", onclick: () => go(at + 1) }, icon("chevron_right", 14));
  const present = h("button", { type: "button", class: "primary", onclick: () => start() }, "Present");
  const name = h("strong", { class: "deck-name" });
  const modes = h("div", { class: "segmented" },
    h("button", { type: "button", onclick: () => setEditing(false) }, "Slides"),
    h("button", { type: "button", onclick: () => setEditing(true) }, "Edit"));
  const ACTIONS = { theme: pickTheme, pdf: exportPdf, picture: () => pick.click(), ask: () => ctx.reference(), rename, remove };
  const more = ctx.uiSelect({
    icon: "more", iconOnly: true, actionLabel: "Actions", title: "Presentation actions", ariaLabel: "Presentation actions",
    options: [{ value: "theme", label: "Slide theme", icon: "sun" }, { value: "pdf", label: "Export as PDF", icon: "save" }, { value: "picture", label: "Add a picture", icon: "plus" }, { value: "ask", label: "Ask AI", icon: "at" },
      { value: "rename", label: "Rename", icon: "edit" }, { value: "remove", label: "Move to trash", icon: "trash" }],
    onchange: ({ value }) => ACTIONS[value](),
  });
  const themes = ctx.uiSelect({   // a second menu, opened from the first
    options: Object.entries(THEMES).map(([value, label]) => ({ value, label })),
    onchange: ({ value }) => setTheme(value),
  });
  const pick = h("input", { type: "file", accept: "image/*", multiple: true, hidden: true, onchange: async () => { await addPictures([...pick.files]); pick.value = ""; } });
  const text = h("textarea", { class: "deck-text", spellcheck: "true", "aria-label": "Markdown", placeholder: "# Title\n\n---\n\n## Next slide" });
  const body = h("div", { class: "deck-main" }, text, h("div", { class: "deck-side" }, stage, notes, strip));
  const head = h("div", { class: "files-preview-head" },
    h("button", { type: "button", class: "pane-back-btn", title: "Back", "aria-label": "Back", onclick: () => close() }, "←"),
    name, h("span", { class: "grow" }), prev, where, next, modes, present, more, pick);

  const step = { ArrowRight: 1, ArrowDown: 1, PageDown: 1, " ": 1, ArrowLeft: -1, ArrowUp: -1, PageUp: -1 };
  function turnKey(e) {
    if (e.metaKey || e.ctrlKey || e.altKey) return false;
    if (e.target.closest?.("a, button") && (e.key === " " || e.key === "Enter")) return false;
    if (e.key === "Home") go(0);
    else if (e.key === "End") go(deck.slides.length - 1);
    else if (step[e.key]) go(at + (e.key === " " && e.shiftKey ? -1 : step[e.key]));
    else return false;
    e.preventDefault();
    e.stopPropagation();
    return true;
  }
  stage.addEventListener("keydown", turnKey);

  function go(n, move = true) {
    if (!deck) return;
    const to = Math.max(0, Math.min(n, deck.slides.length - 1));
    if (to === at) return;
    at = to;
    drawSlide();
    if (move && editing && document.activeElement !== text) toLine(deck.slides[at].line);
    ctx.setParams({ file: deck.path, slide: at + 1 });
  }

  function drawSlide() {
    const s = deck.slides[at];
    swap(stage, s ? slideEl(s) : h("div", { class: "app-empty" }, "This file is empty. Choose Edit to write the first slide."));
    notes.replaceChildren(...(s?.notes ? [h("span", { class: "meta" }, "Notes"), h("div", {}, s.notes)] : []));
    where.textContent = deck.slides.length ? `${at + 1} / ${deck.slides.length}` : "";
    prev.disabled = at <= 0;
    next.disabled = at >= deck.slides.length - 1;
    present.disabled = !deck.slides.length;
    [...strip.children].forEach((b, i) => {
      b.classList.toggle("on", i === at);
      if (i === at) { b.setAttribute("aria-current", "true"); strip.scrollLeft = b.offsetLeft - (strip.clientWidth - b.offsetWidth) / 2; } else b.removeAttribute("aria-current");
    });
    show?.draw();
  }

  function drawDeck() {
    name.textContent = deck.title || fileName(deck.path);
    name.title = deck.path;
    themes.value = deck.theme;
    at = Math.max(0, Math.min(at, deck.slides.length - 1));
    [...modes.children].forEach((b, i) => b.classList.toggle("active", editing === !!i));
    body.classList.toggle("editing", editing);
    swap(strip, ...(editing || deck.slides.length < 2 ? [] : deck.slides.map((s, i) => {
      const small = slideEl(s);
      small.inert = true;
      return h("button", { type: "button", class: "deck-thumb", title: s.title || `Slide ${i + 1}`, "aria-label": `Slide ${i + 1}${s.title ? `: ${s.title}` : ""}`, onclick: () => go(i) }, small);
    })));
    drawSlide();
  }

  function drawList() {
    list.replaceChildren(...decks.map((d) => h("li", { class: d.path === deck?.path ? "sel" : "", title: d.path, onclick: () => open(d.path, 0) },
      icon("slides", 14), h("span", { class: "deck-name grow" }, d.title), h("span", { class: "meta" }, count(d.slides)))));
    if (!decks.length) list.append(h("li", { class: "app-empty" }, "No presentations yet. Make one, or ask the assistant for one."));
  }

  function pickTheme() {
    const r = more.getBoundingClientRect();
    themes.openAt(r.left, r.bottom);
  }

  async function setTheme(theme) {
    const mine = deck;
    await save();
    if (deck !== mine) return;
    if (!dirty) {   // else it could not be saved, and said why
      try { await ctx.call("set_slide_theme", { presentation: mine.path, theme }); } catch (e) { fail(e); }
      if (deck === mine) return open(mine.path, at, true);
    }
    themes.value = mine.theme;
  }

  // ---- editing

  function setEditing(on) {
    if (on && !deck.exact) return ctx.toast("This file is too large, or not plain UTF-8 text, so it cannot be edited here.", true);
    editing = on;
    drawDeck();
    if (on) { text.focus({ preventScroll: true }); toLine(deck.slides[at]?.line || 0); }
  }

  function toLine(line) {
    const pos = text.value.split("\n").slice(0, line).join("\n").length + (line ? 1 : 0);
    text.setSelectionRange(pos, pos);
    text.scrollTop = Math.max(0, text.scrollHeight * (line / Math.max(1, text.value.split("\n").length)) - 40);
  }

  /** The slide the cursor is in. */
  function here() {
    const line = text.value.slice(0, text.selectionStart).split("\n").length - 1;
    return Math.max(0, deck.slides.findLastIndex((s) => s.line <= line));
  }

  async function redraw() {
    const mine = deck;
    const sent = text.value;
    try {
      const r = await ctx.call("preview", { text: sent });
      if (deck !== mine || text.value !== sent) return;
      Object.assign(deck, r);
      at = here();
      drawDeck();
    } catch (e) { fail(e); }
  }

  text.addEventListener("input", () => {
    dirty = true;
    clearTimeout(previewTimer);
    previewTimer = setTimeout(redraw, 180);
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 800);
  });
  for (const ev of ["keyup", "click"]) text.addEventListener(ev, () => { if (deck && here() !== at) go(here(), false); });
  text.addEventListener("paste", (e) => takeFiles(e, e.clipboardData));
  text.addEventListener("dragover", (e) => { if ([...e.dataTransfer.types].includes("Files")) e.preventDefault(); });
  text.addEventListener("drop", (e) => takeFiles(e, e.dataTransfer));

  function takeFiles(e, data) {
    const files = [...(data?.files || [])].filter((f) => f.type.startsWith("image/"));
    if (!files.length) return;
    e.preventDefault();
    addPictures(files);
  }

  async function addPictures(files) {
    if (!files.length || !deck) return;
    const mine = deck;
    if (!editing) setEditing(true);
    if (!editing) return;
    for (const f of files) {
      try {
        const url = await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => no(new Error(`Could not read ${f.name}.`)); r.readAsDataURL(f); });
        const { src } = await ctx.call("add_picture", { path: mine.path, name: f.name, base64: url.split(",")[1] || "" });
        if (deck !== mine) return;
        const alt = f.name.replace(/\.[^.]*$/, "").replace(/[[\]\\]/g, "");
        // In a fresh slide the cursor is at its top; the picture goes at the end of the slide instead, below its heading.
        const lines = text.value.split("\n");
        let line = deck.slides[at + 1]?.line ?? lines.length;
        while (line > 0 && /^(-{3,})?\s*$/.test(lines[line - 1])) line--;
        lines.splice(line, 0, "", `![${alt}](${src})`);
        text.value = lines.join("\n");
        text.setSelectionRange(...Array(2).fill(lines.slice(0, line + 2).join("\n").length));
        dirty = true;
        await redraw();
      } catch (e) { fail(e); }
    }
    await save();
  }

  /** Save what was typed. One at a time, so each knows the file's time after the one before. */
  function save() {
    clearTimeout(saveTimer);
    const mine = deck;
    saving = saving.then(async () => {
      if (!mine || deck !== mine || !dirty) return;
      const sent = text.value;
      try {
        const r = await ctx.call("save", { path: mine.path, text: mine.crlf ? sent.replace(/\n/g, "\r\n") : sent, modified: mine.modified });
        mine.modified = r.modified;
        dirty = text.value !== sent;
      } catch (e) {
        fail(e);
        if (!/changed or removed/.test(e.message)) return;
        const over = await ctx.uiConfirm({ title: "The file changed", message: "Something else changed this file while you were editing. Keep your version, or load the other one?", confirmLabel: "Keep mine", cancelLabel: "Load the other" });
        if (deck !== mine) return;
        if (!over) { dirty = false; return void open(mine.path, at, true); }
        try {
          const r = await ctx.call("save", { path: mine.path, text: mine.crlf ? text.value.replace(/\n/g, "\r\n") : text.value });
          mine.modified = r.modified;
          dirty = false;
        } catch (err) { fail(err); }
      }
    });
    return saving;
  }

  // ---- presenting

  function start() {
    if (show || !deck?.slides.length) return;
    const page = h("div", { class: "deck-page" });
    const num = h("div", { class: "deck-num" });
    const box = h("div", { class: "deck-show", role: "dialog", "aria-modal": "true", "aria-label": "Presentation", tabindex: "-1",
      onclick: (e) => { if (!getSelection().toString()) go(at + (e.clientX < innerWidth / 4 ? -1 : 1)); } }, page, num,
    h("button", { type: "button", class: "icon-btn deck-end", title: "End (Esc)", "aria-label": "End presentation", onclick: (e) => { e.stopPropagation(); show.close(); } }, icon("x", 16)));
    let idle = null;
    const wake = () => { box.classList.remove("idle"); clearTimeout(idle); idle = setTimeout(() => box.classList.add("idle"), 2000); };
    const onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); show.close(); }
      else if (e.key === "Tab") { e.preventDefault(); e.stopPropagation(); const stops = [box, ...box.querySelectorAll("a[href], button")]; stops[(stops.indexOf(document.activeElement) + (e.shiftKey ? -1 : 1) + stops.length) % stops.length].focus(); }
      else if (!turnKey(e) && !e.metaKey && !e.ctrlKey && e.key !== "Enter") e.stopPropagation();   // the app's own shortcuts wait
    };
    const onFull = () => { if (!document.fullscreenElement) show?.close(); };
    show = {
      draw() {
        if (look()) box.dataset.deck = look(); else delete box.dataset.deck;
        swap(page, slideEl(deck.slides[at]));
        num.textContent = `${at + 1} / ${deck.slides.length}`;
      },
      close() {
        show = null;
        clearTimeout(idle);
        document.removeEventListener("keydown", onKey, true);
        document.removeEventListener("fullscreenchange", onFull);
        if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
        swap(page);
        box.remove();
        stage.focus({ preventScroll: true });
      },
    };
    document.body.append(box);
    document.addEventListener("keydown", onKey, true);
    box.addEventListener("pointermove", wake);
    show.draw();
    wake();
    box.focus();
    // Without full screen (a browser that refuses it) the slides still fill the window.
    box.requestFullscreen?.().then(() => document.addEventListener("fullscreenchange", onFull), () => {});
  }

  // ---- PDF

  /** Every slide on a page of its own, handed to the browser's print window, which saves PDFs with real text and links. */
  async function exportPdf() {
    if (printing || !deck?.slides.length) return;
    const title = document.title;
    const pages = h("div", { class: "deck-print", "aria-hidden": "true" }, ...deck.slides.map((s, i) => {
      const page = slideEl(s);
      page.id = `deck-print-${i + 1}`;
      for (const a of page.querySelectorAll("a[data-link]")) {   // only links within the deck mean something in a PDF
        const to = a.dataset.link.startsWith("#") ? slideFor(decode(a.dataset.link.slice(1))) : -1;
        if (deck.slides[to]) a.setAttribute("href", `#deck-print-${to + 1}`); else a.removeAttribute("href");
      }
      return page;
    }));
    const paper = h("style", {}, "@page { size: 1280px 720px; margin: 0; }");
    const done = printing = () => {
      printing = null;
      removeEventListener("afterprint", done);
      document.body.classList.remove("deck-printing");
      document.title = title;
      swap(pages);
      pages.remove();
      paper.remove();
    };
    const named = deck.title || fileName(deck.path);
    document.body.append(pages);
    const ready = () => [...pages.querySelectorAll("img")].every((x) => x.getAttribute("src") && x.complete);
    for (let n = 0; n < 150 && !ready(); n++) await new Promise((r) => setTimeout(r, 100));
    await document.fonts.ready;
    if (printing !== done) return;   // the panel was closed meanwhile
    pages.querySelectorAll(".deck-body").forEach(fit);
    document.head.append(paper);
    document.body.classList.add("deck-printing");
    document.title = named;   // the file name the print window offers
    addEventListener("afterprint", done);
    ctx.toast("Choose “Save as PDF” in the print window.");
    window.print();
  }

  // ---- files

  async function open(path, slide = 0, again = false) {
    if (!again && deck?.path === path) return go(slide);
    const mine = ++turn;
    if (dirty) await save();
    if (dirty) return;   // it could not be saved, and said why; stay with what was typed
    try {
      const r = await ctx.call("load", { path });
      if (mine !== turn) return;
      dropPictures();
      deck = { ...r, crlf: r.text.includes("\r\n") };
      at = slide;
      dirty = false;
      if (!again || !deck.exact) editing = false;
      text.value = r.text;
      main.classList.add("has-detail");
      if (!head.isConnected) view.replaceChildren(head, body);
      drawDeck();
      drawList();
      ctx.setParams({ file: deck.path, slide: at + 1 });
    } catch (e) {
      if (mine !== turn) return;
      fail(e);
      if (again || !deck) close();
    }
  }

  async function close() {
    if (dirty) await save();
    if (dirty) return;
    turn++;
    show?.close();
    deck = null;
    dirty = editing = false;
    swap(stage);
    swap(strip);
    view.replaceChildren();
    main.classList.remove("has-detail");
    ctx.setParams({});
    load();
  }

  async function create() {
    const title = (await ctx.uiPrompt({ title: "New presentation", placeholder: "Title", confirmLabel: "Create" }))?.trim();
    if (!title) return;
    try {
      const r = await ctx.call("new_presentation", { title });
      await open(r.path);
      setEditing(true);
      load();
    } catch (e) { fail(e); }
  }

  async function openOther() {
    const path = (await ctx.uiPrompt({ title: "Open a markdown file", message: "A file in your shared folders, such as Projects/notes.md.", placeholder: "Path to a .md file", confirmLabel: "Open" }))?.trim();
    if (path) open(path);
  }

  async function rename() {
    const old = fileName(deck.path).replace(/\.[^.]*$/, "");
    const to = (await ctx.uiPrompt({ title: "Rename the file", value: old, confirmLabel: "Rename" }))?.trim();
    if (!to || to === old) return;
    await save();
    try {
      const r = await ctx.call("rename", { path: deck.path, name: to });
      deck.path = r.path;
      ctx.setParams({ file: deck.path, slide: at + 1 });
      drawDeck();
      load();
    } catch (e) { fail(e); }
  }

  async function remove() {
    if (!await ctx.uiConfirm({ title: "Move to trash", message: `Move "${fileName(deck.path)}" to the trash? Its pictures stay.`, confirmLabel: "Move to trash", danger: true })) return;
    clearTimeout(saveTimer);
    dirty = false;
    await saving;
    try { await ctx.call("delete", { path: deck.path }); close(); } catch (e) { fail(e); }
  }

  async function load() {
    try { decks = await ctx.call("list_presentations"); } catch (e) { fail(e); }
    drawList();
  }

  async function refresh() {
    load();
    if (deck && !dirty) await open(deck.path, at, true);
  }

  let listTimer = null;
  ctx.on("server:files_changed", async ({ paths }) => {
    if (paths.some((p) => /\.(md|markdown)$/i.test(p))) { clearTimeout(listTimer); listTimer = setTimeout(load, 400); }
    if (!deck || dirty) return;
    await saving;   // our own save says so too, before it has told us the file's new time
    if (!deck || dirty) return;
    const folder = deck.path.slice(0, deck.path.length - fileName(deck.path).length);
    if (!paths.some((p) => p === deck.path || (p.startsWith(folder) && !/\.(md|markdown)$/i.test(p)))) return;
    const mine = deck;
    const now = await ctx.call("load", { path: mine.path }).catch(() => null);
    if (deck === mine && !dirty && (!now || now.modified !== mine.modified)) open(mine.path, at, true);
    else if (deck === mine && !editing) { dropPictures(); drawDeck(); }   // a picture was replaced
  });
  ctx.onClose(() => {
    if (dirty) save();
    clearTimeout(previewTimer);
    clearTimeout(listTimer);
    show?.close();
    printing?.();
    sizes.disconnect();
    dropPictures();
  });
  ctx.expose({
    refresh,
    current: () => (deck ? `the presentation ${deck.path}, slide ${at + 1} of ${deck.slides.length}` : ""),
    context: () => (deck ? { label: deck.title || fileName(deck.path), detail: `path=${deck.path}, slide ${at + 1}` } : null),
    navigate: (p) => { if (p.file) open(p.file, (p.slide || 1) - 1); else if (deck) close(); },
  });
  list.append(ctx.skeleton("li", 4));
  load();
  if (ctx.params.file) open(ctx.params.file, (ctx.params.slide || 1) - 1);
}
