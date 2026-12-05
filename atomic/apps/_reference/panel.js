// __NAME__ panel. The reference panel that scripts/new_app.py copies.
//
// Rules: no module-level state (state lives in this closure or ctx.state); listeners go through ctx.on (removed
// automatically) and anything else is cleaned up with ctx.onClose. Build DOM with ctx.h; never put untrusted text
// into html:. Call the app's own tools with ctx.call(tool, args): the owner is acting, so no approval card.

export function render(el, ctx) {
  const { h, icon } = ctx;
  let items = [];
  let selected = ctx.params.item || null;   // what the panel shows; saved layouts restore it

  const input = h("input", { placeholder: "Add an item", "aria-label": "New item", style: { flex: "1" } });
  const list = h("ul", { class: "app-list" });
  el.append(h("form", { class: "app-toolbar", onsubmit: (e) => { e.preventDefault(); add(); } }, input, h("button", { class: "primary" }, "Add")), list);

  async function add() {
    if (!input.value.trim()) return;
    try { await ctx.call("add_item", { text: input.value }); input.value = ""; } catch (e) { ctx.toast(e.message, true); }
  }

  function select(id) {
    selected = id;
    ctx.setParams({ item: id });
    draw();
  }

  function draw() {
    list.replaceChildren(...items.map((i) => h("li", { class: i.id === selected ? "sel" : "", onclick: () => select(i.id) },
      h("span", { style: { flex: "1" } }, i.text),
      h("button", { class: "icon-btn", title: "Delete", onclick: (e) => { e.stopPropagation(); ctx.call("delete_item", { item: i.id }).catch((err) => ctx.toast(err.message, true)); } }, icon("x", 14)))));
    if (!items.length) list.append(h("li", { class: "app-empty" }, "Nothing yet."));
  }

  async function load() {
    try { items = await ctx.call("list_items"); } catch (e) { ctx.toast(e.message, true); }
    draw();
  }

  ctx.on("server:app_data", (m) => { if (m.app === ctx.app) load(); });   // any change, by the agent or by Undo
  ctx.on("server:undone", load);
  ctx.expose({
    refresh: () => load(),
    current: () => { const i = items.find((x) => x.id === selected); return i ? `the item "${i.text}"` : ""; },   // what "this" means
    navigate: (params) => select(params.item || null),                                                            // open an item
  });
  load();
}
