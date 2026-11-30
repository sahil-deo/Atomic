// Files panel: a folder browser with a preview pane. Shows the project's folders, or the shared ones.

export function render(el, ctx) {
  const { h, icon } = ctx;
  let folder = ctx.params.folder || "";
  let selected = ctx.params.file || null;
  let items = [];

  const crumbs = h("div", { class: "files-crumbs" });
  const list = h("ul", { class: "app-list files-list" });
  const preview = h("div", { class: "files-preview" });
  const search = h("input", { placeholder: "Search names", "aria-label": "Search files", style: { width: "180px" } });
  el.append(h("div", { class: "files" },
    h("div", { class: "app-toolbar" }, h("button", { class: "icon-btn", title: "Up one folder", onclick: () => up() }, "↑"), crumbs, h("span", { class: "grow" }), search),
    h("div", { class: "files-main" }, list, preview)));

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

  function open(path) {
    folder = path;
    selected = null;
    ctx.setParams({ folder });
    load();
  }

  async function show(path) {
    selected = path;
    ctx.setParams({ folder, file: path });
    draw();
    preview.replaceChildren(h("div", { class: "meta" }, "Loading…"));
    try {
      const r = await ctx.call("preview", { path });
      preview.replaceChildren(h("div", { class: "files-preview-head" }, h("strong", {}, path.split(/[\\/]/).pop()),
        h("span", { class: "grow" }),
        h("button", { onclick: () => rename(path) }, "Rename"),
        h("button", { class: "danger", onclick: () => remove(path) }, "Trash")),
        h("pre", { class: "files-text" }, r.text));
    } catch (e) {
      preview.replaceChildren(h("div", { class: "app-empty" }, e.message));
    }
  }

  async function rename(path) {
    const name = prompt("New name", path.split(/[\\/]/).pop());
    if (!name) return;
    try { await ctx.call("move_file", { path, to: join(folder, name) }); load(); } catch (e) { ctx.toast(e.message); }
  }

  async function remove(path) {
    if (!confirm(`Move ${path} to the trash?`)) return;
    try { await ctx.call("delete_file", { path }); selected = null; preview.replaceChildren(); load(); } catch (e) { ctx.toast(e.message); }
  }

  function draw() {
    crumbs.replaceChildren(h("span", { class: "meta" }, folder));
    list.replaceChildren(...items.map((i) => h("li", { class: i.path === selected ? "sel" : "", ondblclick: () => i.dir && open(i.path),
      onclick: () => (i.dir ? open(i.path) : show(i.path)) },
      icon(i.dir ? "folder" : "box", 14), h("span", { style: { flex: "1", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } }, i.name),
      h("span", { class: "meta" }, i.size || ""))));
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
    navigate: (p) => { if (p.folder && p.folder !== folder) { folder = p.folder; load(); } if (p.file && p.file !== selected) show(p.file); },
  });
  ctx.on("server:terminal_run", () => load());
  load();
}
