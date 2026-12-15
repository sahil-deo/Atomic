// Contacts panel: a searchable list; a contact opens into a form to change or delete it. Contacts saved by the
// agent from mail or invites are marked "added from mail" until the owner edits them.

export function render(el, ctx) {
  const { h, icon, uiConfirm } = ctx;
  let items = [];
  let open = ctx.params.contact || null;   // id, or "new" for the add form
  let filter = "";

  const search = h("input", { type: "search", placeholder: "Search contacts", "aria-label": "Search contacts", style: { flex: "1" },
    oninput: () => { filter = search.value.trim().toLowerCase(); draw(); } });
  const list = h("ul", { class: "app-list contacts-list" });
  el.append(
    h("div", { class: "app-toolbar" }, search, h("button", { type: "button", class: "primary", onclick: () => select("new") }, icon("plus", 14), "New")),
    list);

  function select(id) {
    open = open === id ? null : id;
    ctx.setParams({ contact: open });
    draw();
    el.querySelector(".contact-form input")?.focus();
  }

  function field(label, name, value, type = "text") {
    return h("label", { class: "form-field" }, label, h("input", { name, type, value: value || "", autocomplete: "off" }));
  }

  function formEl(c) {
    const form = h("form", { class: "contact-form", onsubmit: async (e) => {
      e.preventDefault();
      const fd = new FormData(form);
      const fields = Object.fromEntries(["name", "email", "phone", "note"].map((k) => [k, String(fd.get(k) || "").trim()]));
      try {
        const saved = await ctx.call("save_contact", { fields, id: c?.id || "" });
        open = saved.id;
        ctx.setParams({ contact: open });
        await load();
      } catch (err) { ctx.toast(err.message, true); }
    } },
    field("Name", "name", c?.name), field("Email", "email", c?.email, "email"), field("Phone", "phone", c?.phone, "tel"),
    field("Note", "note", c?.note),
    h("div", { class: "form-actions" },
      h("button", { type: "submit", class: "primary" }, c ? "Save" : "Add"),
      h("button", { type: "button", onclick: () => select(c ? c.id : "new") }, "Cancel"),
      c ? h("button", { type: "button", class: "ghost danger", onclick: () => remove(c) }, icon("trash", 13), "Delete") : null));
    return form;
  }

  async function remove(c) {
    if (!await uiConfirm({ title: "Delete contact", message: `Delete ${c.name}?`, confirmLabel: "Delete", danger: true })) return;
    try { await ctx.call("delete_contact", { contact: c.id }); open = null; ctx.setParams({ contact: null }); } catch (e) { ctx.toast(e.message, true); }
    load();
  }

  function draw() {
    const shown = items.filter((c) => !filter || `${c.name} ${c.email} ${c.phone}`.toLowerCase().includes(filter));
    const rows = shown.map((c) => {
      const li = h("li", { class: `contact-row${c.id === open ? " sel" : ""}`, onclick: (e) => { if (!e.target.closest("form")) select(c.id); } },
        h("div", { class: "contact-main" },
          h("span", { class: "contact-name" }, c.name),
          c.email ? h("span", { class: "meta" }, c.email) : null,
          c.phone ? h("span", { class: "meta" }, c.phone) : null,
          c.source === "auto" ? h("span", { class: "contact-auto", title: "Saved when you wrote to or invited this address" }, "added from mail") : null));
      if (c.id === open) li.append(formEl(c));
      return li;
    });
    list.replaceChildren(...(open === "new" ? [h("li", { class: "contact-row sel" }, formEl(null))] : []), ...rows);
    if (!shown.length && open !== "new") list.append(h("li", { class: "app-empty" }, items.length ? "No contact matches." : "No contacts yet."));
  }

  async function load() {
    try { items = await ctx.call("details"); } catch (e) { ctx.toast(e.message, true); }
    if (open && open !== "new" && !items.some((c) => c.id === open)) open = null;
    draw();
  }

  ctx.on("server:app_data", (m) => { if (m.app === ctx.app) load(); });
  ctx.on("server:undone", load);
  ctx.expose({
    refresh: () => load(),
    current: () => { const c = items.find((x) => x.id === open); return c ? `the contact ${c.name}${c.email ? ` <${c.email}>` : ""}` : ""; },
    navigate: (params) => { open = params.contact || null; draw(); },
  });
  load();
}
