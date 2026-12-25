// Files panel: browse, create/delete files & folders, and preview text, markdown, images, video, audio, PDFs,
// word-processor documents, slide decks, spreadsheets and CSVs.

export function render(el, ctx) {
  const { h, md, icon } = ctx;
  let folder = ctx.params.folder || "";
  let selected = ctx.params.file || null;
  let items = [];
  let rawMd = false;
  let activeBlobUrl = null;
  let imageUrls = [];

  function revokeBlob() {
    if (activeBlobUrl) {
      URL.revokeObjectURL(activeBlobUrl);
      activeBlobUrl = null;
    }
    imageUrls.forEach((u) => URL.revokeObjectURL(u));
    imageUrls = [];
  }

  function makeUrl(b64, mime) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return URL.createObjectURL(new Blob([bytes], { type: mime }));
  }

  function toBlobUrl(b64, mime) {
    revokeBlob();
    activeBlobUrl = makeUrl(b64, mime);
    return activeBlobUrl;
  }

  function table(rows, cls = "files-table") {
    return h("table", { class: cls }, h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c) => h("td", {}, c))))));
  }

  function blocks(list) {
    return list.map((b) => {
      if (b.type === "h") return h(`h${Math.min(b.level + 1, 5)}`, {}, b.text);
      if (b.type === "li") return h("div", { class: "files-li" }, b.text);
      if (b.type === "table") return h("div", { class: "files-table-wrap" }, table(b.rows));
      if (b.type === "image") {
        const url = makeUrl(b.base64, b.mime_type);
        imageUrls.push(url);
        return h("img", { class: "files-doc-img", alt: "", src: url });
      }
      return h("p", {}, b.text);
    });
  }

  const emptyDoc = () => h("div", { class: "app-empty" }, "No readable content.");

  function renderDocument(r) {
    return h("div", { class: "files-doc" }, r.blocks.length ? blocks(r.blocks) : emptyDoc());
  }

  function renderSlides(r) {
    return h("div", { class: "files-slides" }, r.slides.length ? r.slides.map((s, n) => h("section", { class: "files-slide" },
      h("div", { class: "meta" }, `Slide ${n + 1} of ${r.slides.length}`),
      s.title ? h("h3", {}, s.title) : null,
      blocks(s.blocks),
      s.notes ? h("div", { class: "files-notes" }, `Notes: ${s.notes}`) : null)) : emptyDoc());
  }

  // Rows are spreadsheet-numbered, columns lettered; one sheet shows at a time.
  function renderSheets(r) {
    const letter = (i) => (i >= 26 ? letter(Math.floor(i / 26) - 1) : "") + String.fromCharCode(65 + (i % 26));
    const grid = h("div", { class: "files-table-wrap files-sheet" });
    const tabs = h("div", { class: "files-tabs", role: "tablist" });
    const draw = (index) => {
      const s = r.sheets[index];
      [...tabs.children].forEach((b, i) => b.setAttribute("aria-selected", String(i === index)));
      if (!s || !s.rows.length) return grid.replaceChildren(h("div", { class: "app-empty" }, "Empty sheet."));
      const width = Math.max(...s.rows.map((row) => row.length));
      const cols = [...Array(width).keys()];
      grid.replaceChildren(h("table", { class: "files-table" },
        h("thead", {}, h("tr", {}, h("th", {}), cols.map((i) => h("th", {}, letter(i))))),
        h("tbody", {}, s.rows.map((row, n) => h("tr", {}, h("th", {}, String(n + 1)), cols.map((i) => h("td", {}, row[i] || "")))))));
      if (s.truncated) grid.append(h("div", { class: "meta app-pad" }, "Only the first rows and columns are shown."));
    };
    if (r.sheets.length > 1) {
      tabs.append(...r.sheets.map((s, i) => h("button", { type: "button", role: "tab", onclick: () => draw(i) }, s.name)));
    }
    draw(0);
    return h("div", { class: "files-book" }, r.sheets.length > 1 ? tabs : null, grid);
  }

  // Off until a listing says there is a shared folder above this one.
  const upBtn = h("button", { type: "button", class: "icon-btn", title: "Up one folder", disabled: true, onclick: () => up() }, "↑");
  const crumbs = h("div", { class: "files-crumbs" });
  const list = h("ul", { class: "app-list files-list" });
  const preview = h("div", { class: "files-preview" });
  const mainBox = h("div", { class: "files-main" }, list, preview);
  ctx.collapsible(mainBox);
  const search = h("input", { placeholder: "Search names", "aria-label": "Search files", style: { flex: "1 1 110px", minWidth: "90px", maxWidth: "180px" } });
  el.append(h("div", { class: "files" },
    h("div", { class: "app-toolbar" },
      upBtn,
      crumbs,
      h("span", { class: "grow" }),
      h("button", { type: "button", title: "New file", onclick: () => createFile() }, "+ File"),
      h("button", { type: "button", title: "New folder", onclick: () => createFolder() }, "+ Folder"),
      search),
    mainBox));

  search.addEventListener("keydown", async (e) => {
    if (e.key !== "Enter") return;
    if (!search.value.trim()) return load();
    try {
      const r = await ctx.call("search_files", { query: search.value.trim(), folder });
      items = r.hits.map((x) => ({ name: x.path.slice(folder.length).replace(/^[\\/]/, "") || x.path, path: x.path, dir: false, size: x.match === "name" ? "" : x.match }));
      draw();
    } catch (err) { ctx.toast(err.message, true); }
  });

  const sep = () => (folder.includes("\\") ? "\\" : "/");
  const join = (a, b) => (a.endsWith(sep()) ? a + b : a + sep() + b);

  function up() {
    const parts = folder.split(/[\\/]/);
    open(parts.slice(0, -1).join(sep()) || sep());
  }

  function closePreview() {
    revokeBlob();
    selected = null;
    mainBox.classList.remove("has-detail");
    preview.replaceChildren();
    ctx.setParams({ folder });
    draw();
  }

  function open(path) {
    folder = path;
    upBtn.disabled = true;
    closePreview();
    load();
  }

  async function createFile() {
    if (!folder) return;
    const name = await ctx.uiPrompt({ title: "New file", placeholder: "e.g. notes.md", confirmLabel: "Create" });
    if (!name || !name.trim()) return;
    const target = join(folder, name.trim());
    try {
      await ctx.call("write_file", { path: target, text: "" });
      selected = target;
      await load();
    } catch (e) { ctx.toast(e.message, true); }
  }

  async function createFolder() {
    if (!folder) return;
    const name = await ctx.uiPrompt({ title: "New folder", placeholder: "Folder name", confirmLabel: "Create" });
    if (!name || !name.trim()) return;
    try {
      await ctx.call("create_folder", { path: join(folder, name.trim()) });
      await load();
    } catch (e) { ctx.toast(e.message, true); }
  }

  function renderPreviewBody(r, name) {
    if (r.kind === "doc") return renderDocument(r);
    if (r.kind === "slides") return renderSlides(r);
    if (r.kind === "sheet") return renderSheets(r);
    if (r.kind === "markdown" && !rawMd) {
      return h("div", { class: "reader bubble md", html: md(r.text) });
    }
    if (r.kind === "image") {
      return h("div", { class: "files-media-wrap" },
        h("img", { class: "files-media-img", alt: name, src: toBlobUrl(r.base64, r.mime_type) }));
    }
    if (r.kind === "video") {
      return h("div", { class: "files-media-wrap" },
        h("video", { class: "files-media-video", controls: true, src: toBlobUrl(r.base64, r.mime_type) }));
    }
    if (r.kind === "audio") {
      return h("div", { class: "files-media-wrap" },
        h("audio", { class: "files-media-audio", controls: true, src: toBlobUrl(r.base64, r.mime_type) }));
    }
    if (r.kind === "pdf") {
      return h("iframe", { class: "files-pdf", title: name, src: toBlobUrl(r.base64, r.mime_type) });
    }
    return h("pre", { class: "files-text" }, r.text || "");
  }

  // Pictures and PDFs: the words in them, with OCR for anything scanned.
  function textButton(path, r, bodySlot, name) {
    let showing = false;
    let text = null;
    const btn = h("button", {
      type: "button",
      title: "Get the words from this file (OCR)",
      onclick: async () => {
        if (showing) {
          showing = false;
          btn.textContent = "Extract text";
          return bodySlot.replaceChildren(renderPreviewBody(r, name));
        }
        if (text === null) {
          btn.disabled = true;
          btn.textContent = "Reading…";
          try {
            const o = await ctx.call("ocr_file", { path });
            text = o.text || o.note;
          } catch (e) {
            ctx.toast(e.message, true);
            btn.textContent = "Extract text";
            return;
          } finally {
            btn.disabled = false;
          }
        }
        if (selected !== path) return;
        showing = true;
        btn.textContent = "Show file";
        bodySlot.replaceChildren(h("pre", { class: "files-text" }, text));
      },
    }, "Extract text");
    return btn;
  }

  async function show(path) {
    selected = path;
    rawMd = false;
    mainBox.classList.add("has-detail");
    ctx.setParams({ folder, file: path });
    draw();
    preview.replaceChildren(ctx.skeleton("div", 4));
    try {
      const r = await ctx.call("preview", { path });
      const name = path.split(/[\\/]/).pop();
      const bodySlot = h("div", { style: r.kind === "pdf" ? { height: "100%" } : undefined }, renderPreviewBody(r, name));
      const rawBtn = r.kind === "markdown"
        ? h("button", {
            type: "button",
            onclick: () => {
              rawMd = !rawMd;
              rawBtn.textContent = rawMd ? "Preview" : "Raw";
              bodySlot.replaceChildren(renderPreviewBody(r, name));
            },
          }, "Raw")
        : null;
      const ocrBtn = r.kind === "pdf" || (r.kind === "image" && !/\.(svg|ico|avif)$/i.test(path)) ? textButton(path, r, bodySlot, name) : null;
      preview.replaceChildren(
        h("div", { class: "files-preview-head" },
          h("button", { type: "button", class: "pane-back-btn", title: "Back", "aria-label": "Back", onclick: closePreview }, "←"),
          h("strong", { style: { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } }, name),
          h("span", { class: "grow" }),
          rawBtn,
          ocrBtn,
          h("button", { type: "button", title: "Reference this file in chat", onclick: () => ctx.reference?.() }, "Ask AI"),
          h("button", { type: "button", onclick: () => rename(path) }, "Rename"),
          h("button", { type: "button", class: "danger", onclick: () => remove(path) }, "Trash"),
          h("button", { type: "button", class: "icon-btn", title: "Close preview", onclick: closePreview }, icon("x", 14))),
        bodySlot);
    } catch (e) {
      preview.replaceChildren(h("div", { class: "app-pad" },
        h("button", { type: "button", class: "pane-back-btn", style: { marginBottom: "8px" }, title: "Back", "aria-label": "Back", onclick: closePreview }, "←"),
        h("div", { class: "app-empty" }, e.message)));
    }
  }

  async function rename(path) {
    const cur = path.split(/[\\/]/).pop();
    const name = await ctx.uiPrompt({ title: "Rename", value: cur, placeholder: "New name", confirmLabel: "Rename" });
    if (!name || !name.trim() || name.trim() === cur) return;
    try { await ctx.call("move_file", { path, to: join(folder, name.trim()) }); load(); } catch (e) { ctx.toast(e.message, true); }
  }

  async function remove(path) {
    const name = path.split(/[\\/]/).pop();
    if (!(await ctx.uiConfirm({ title: "Move to trash", message: `Move "${name}" to the trash?`, confirmLabel: "Move to trash", danger: true }))) return;
    try {
      await ctx.call("delete_file", { path });
      if (selected === path) closePreview();
      load();
    } catch (e) { ctx.toast(e.message, true); }
  }

  function draw() {
    crumbs.replaceChildren(h("span", { class: "meta" }, folder));
    list.replaceChildren(...items.map((i) => h("li", { class: i.path === selected ? "sel" : "", ondblclick: () => i.dir && open(i.path),
      onclick: () => (i.dir ? open(i.path) : show(i.path)) },
      icon(i.dir ? "folder" : "box", 14),
      h("span", { style: { flex: "1", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } }, i.name),
      h("span", { class: "meta" }, i.size || ""),
      h("button", {
        type: "button",
        class: "icon-btn files-del-btn",
        title: "Move to trash",
        "aria-label": `Delete ${i.name}`,
        onclick: (e) => { e.stopPropagation(); remove(i.path); },
      }, icon("x", 13)))));
    if (!items.length) list.append(h("li", { class: "app-empty" }, "Empty folder."));
  }

  async function load() {
    try {
      if (!folder) folder = (await ctx.call("folders"))[0];
      const r = await ctx.call("list_files", { folder });
      folder = r.folder;
      upBtn.disabled = r.top;
      items = r.items.map((i) => ({ name: i.name.replace(/\/$/, ""), path: join(r.folder, i.name.replace(/\/$/, "")), dir: i.name.endsWith("/"), size: i.size }));
    } catch (e) {
      items = [];
      ctx.toast(e.message, true);
    }
    draw();
    if (selected) show(selected);
  }

  ctx.expose({
    refresh: () => load(),
    current: () => (selected ? `the file ${selected}` : folder ? `the folder ${folder}` : ""),
    context: () => (selected ? { label: selected.split(/[\\/]/).pop(), detail: `path=${selected}` } : folder ? { label: folder, detail: `folder=${folder}` } : null),
    navigate: (p) => {
      if (p.folder && p.folder !== folder) {
        folder = p.folder;
        upBtn.disabled = true;
        if (!p.file) closePreview();
        selected = p.file || null;
        if (selected) mainBox.classList.add("has-detail");
        load();
      } else if (p.file && p.file !== selected) show(p.file);
      else if (p.file === null && selected) closePreview();
    },
  });
  ctx.on("server:terminal_run", () => load());
  ctx.on("server:files_changed", ({ paths }) => {
    if (paths.some((p) => p === selected || p === folder || join(folder, p.split(/[\\/]/).pop()) === p)) load();
  });
  ctx.onClose(revokeBlob);
  load();
}
