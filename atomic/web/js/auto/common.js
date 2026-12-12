// What the three kinds of automation share. Each view is made with (ctx, host), where ctx.call reaches its own app and
// host is { view: element to draw the open item into, changed: redraw the list }. A view offers:
//   load(), rows(), select(id), create(), selected(), editing(), name(), history()

export const scoped = (ctx, app) => Object.assign(Object.create(ctx), { call: (tool, args) => ctx.callApp(app, tool, args) });

/** The one set of controls every kind has: on or off, Run now, then its own extras, Edit and Delete. */
export function controls(ctx, { on, toggle, run, edit, remove, name, extra = [] }) {
  const button = (label, onclick, cls = "") => ctx.h("button", { type: "button", class: cls, onclick }, label);
  return ctx.h("div", { class: "row auto-controls", style: { flexWrap: "wrap" } },
    button(on ? "Turn off" : "Turn on", toggle, on ? "" : "primary"),
    on ? button("Run now", run) : null,
    ...extra,
    button("Edit", edit),
    button("Delete", async () => { if (await ctx.uiConfirm({ title: `Delete ${name}?`, confirmLabel: "Delete", danger: true })) remove(); }, "danger"));
}

/**
 * The fields of an editing form. `pick` offers repositories, Slack channels, Telegram chats and notes when those apps are
 * connected, and is a typed field when they are not. redraw() is called when the names have arrived.
 */
export function pickers(base, redraw) {
  const { h, uiSelect } = base;
  const choices = {};

  async function loadChoices(kind) {
    choices[kind] = [];
    const get = (app, tool) => base.callApp(app, tool, {}).catch(() => []);
    let names;
    if (kind === "account") names = ((await base.api.get("/api/accounts").catch(() => ({}))).google?.accounts || []).map((x) => x.email);
    else if (kind === "repo") names = (await Promise.all([get("github", "saved_repos"), get("github", "my_repos")])).flat().map((r) => r.name);
    else if (kind === "tgchat" || kind === "tgsend") {
      // The name, unless two chats share it: then the @username or id, which the Telegram app also understands.
      const chats = await get("telegram", "list_chats");
      const shared = (c) => chats.filter((x) => x.name.toLowerCase() === c.name.toLowerCase()).length > 1;
      names = chats.filter((c) => kind === "tgchat" || c.can_send).map((c) => (!shared(c) ? c.name : c.username ? `@${c.username}` : c.id));
    }
    else if (kind === "channel") names = (await get("slack", "list_channels")).map((c) => c.name);
    else names = (await get("notes", "list_notes")).filter((n) => n.title).map((n) => n.title);
    choices[kind] = [...new Set(names)];
    if (choices[kind].length) redraw();
  }

  const input = (obj, key, attrs = {}) => h("input", { ...attrs, value: obj[key] ?? "", oninput: (e) => { obj[key] = e.target.value; } });
  const row = (label, control) => h("div", { class: "field" }, h("span", { class: "field-label" }, label), control);
  const dropdown = (label, options, value, onchange) => uiSelect({
    ariaLabel: label, value, options: options.map(([v, l]) => ({ value: v, label: l })), onchange: ({ value: v }) => onchange(v),
  });

  function pick(label, kind, obj, key, empty) {
    if (!choices[kind]) loadChoices(kind);
    const names = choices[kind];
    if (!names?.length) return row(label, input(obj, key, { placeholder: empty }));
    const all = obj[key] && !names.includes(obj[key]) ? [obj[key], ...names] : names;
    return row(label, dropdown(label, [["", empty], ...all.map((n) => [n, n])], obj[key] || "", (v) => { obj[key] = v; }));
  }

  function accountRow(when) {
    if (!choices.account) loadChoices("account");
    const emails = choices.account || [];
    const all = when.account && when.account !== "*" && !emails.includes(when.account) ? [when.account, ...emails] : emails;
    return row("Account", dropdown("Account", [["", emails[0] ? `Main (${emails[0]})` : "Main account"], ["*", "All accounts"], ...all.map((e) => [e, e])],
      when.account || "", (v) => { when.account = v; }));
  }

  return { input, row, dropdown, pick, accountRow };
}
