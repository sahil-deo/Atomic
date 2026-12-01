// Files panel: browse, create/delete files & folders, and preview text, markdown, images, video, audio & PDFs.

export function render(el, ctx) {
  const { h, md, icon } = ctx;
  let folder = ctx.params.folder || "";
  let selected = ctx.params.file || null;
  let items = [];
  let rawMd = false;
  let activeBlobUrl = null;

  function revokeBlob() {
    if (activeBlobUrl) {
      URL.revokeObjectURL(activeBlobUrl);
      activeBlobUrl = null;
    }
  }

  function toBlobUrl(b64, mime) {
    revokeBlob();
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    activeBlobUrl = URL.createObjectURL(new Blob([bytes], { type: mime }));
    return activeBlobUrl;
  }

  const crumbs = h("div", { class: "files-crumbs" });
  const list = h("ul", { class: "app-list files-list" });
  const preview = h("div", { class: "files-preview" });
  const mainBox = h("div", { class: "files-main" }, list, preview);
  const search = h("input", { placeholder: "Search names", "aria-label": "Search files", style: { flex: "1 1 110px", minWidth: "90px", maxWidth: "180px" } });
  el.append(h("div", { class: "files" },
    h("div", { class: "app-toolbar" },
      h("button", { type: "button", class: "icon-btn", title: "Up one folder", onclick: () => up() }, "↑"),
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
    } catch (err) { ctx.toast(err.message); }
  });

  const sep = () => (folder.includes("\\") ? "\\" : "/");
  const join = (a, b) => (a.endsWith(sep()) ? a + b : a + sep() + b);

  function up() {
    const parts = folder.split(/[\\/]/);
    if (parts.length <= 2) return;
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
    } catch (e) { ctx.toast(e.message); }
  }

  async function createFolder() {
    if (!folder) return;
    const name = await ctx.uiPrompt({ title: "New folder", placeholder: "Folder name", confirmLabel: "Create" });
    if (!name || !name.trim()) return;
    try {
      await ctx.call("create_folder", { path: join(folder, name.trim()) });
      await load();
    } catch (e) { ctx.toast(e.message); }
  }

  function renderPreviewBody(r, name) {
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

  async function show(path) {
    selected = path;
    rawMd = false;
    mainBox.classList.add("has-detail");
    ctx.setParams({ folder, file: path });
    draw();
    preview.replaceChildren(h("div", { class: "meta", style: { padding: "12px" } }, "Loading…"));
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
      preview.replaceChildren(
        h("div", { class: "files-preview-head" },
          h("button", { type: "button", class: "pane-back-btn", onclick: closePreview }, "← Files"),
          h("strong", { style: { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } }, name),
          h("span", { class: "grow" }),
          rawBtn,
          h("button", { type: "button", title: "Reference this file in chat", onclick: () => ctx.reference?.() }, "Ask AI"),
          h("button", { type: "button", onclick: () => rename(path) }, "Rename"),
          h("button", { type: "button", class: "danger", onclick: () => remove(path) }, "Trash"),
          h("button", { type: "button", class: "icon-btn", title: "Close preview", onclick: closePreview }, icon("x", 14))),
        bodySlot);
    } catch (e) {
      preview.replaceChildren(h("div", { class: "app-pad" },
        h("button", { type: "button", class: "pane-back-btn", style: { marginBottom: "8px" }, onclick: closePreview }, "← Files"),
        h("div", { class: "app-empty" }, e.message)));
    }
  }

  async function rename(path) {
    const cur = path.split(/[\\/]/).pop();
    const name = await ctx.uiPrompt({ title: "Rename", value: cur, placeholder: "New name", confirmLabel: "Rename" });
    if (!name || !name.trim() || name.trim() === cur) return;
    try { await ctx.call("move_file", { path, to: join(folder, name.trim()) }); load(); } catch (e) { ctx.toast(e.message); }
  }

  async function remove(path) {
    const name = path.split(/[\\/]/).pop();
    if (!(await ctx.uiConfirm({ title: "Move to trash", message: `Move "${name}" to the trash?`, confirmLabel: "Move to trash", danger: true }))) return;
    try {
      await ctx.call("delete_file", { path });
      if (selected === path) closePreview();
      load();
    } catch (e) { ctx.toast(e.message); }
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
      items = r.items.map((i) => ({ name: i.name.replace(/\/$/, ""), path: join(r.folder, i.name.replace(/\/$/, "")), dir: i.name.endsWith("/"), size: i.size }));
    } catch (e) {
      items = [];
      ctx.toast(e.message);
    }
    draw();
    if (selected) show(selected);
  }

  ctx.expose({
    current: () => (selected ? `the file ${selected}` : folder ? `the folder ${folder}` : ""),
    context: () => (selected ? { label: selected.split(/[\\/]/).pop(), detail: `path=${selected}` } : folder ? { label: folder, detail: `folder=${folder}` } : null),
    navigate: (p) => { if (p.folder && p.folder !== folder) { folder = p.folder; load(); } if (p.file && p.file !== selected) show(p.file); },
  });
  ctx.on("server:terminal_run", () => load());
  ctx.onClose(revokeBlob);
  load();
}
