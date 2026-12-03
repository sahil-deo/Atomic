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
