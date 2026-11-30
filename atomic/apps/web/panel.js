// Web panel: a reader that shows a page's main text, without its scripts, menus or ads.

export function render(el, ctx) {
  const { h } = ctx;
  let url = ctx.params.url || "";
  let page = null;
  const input = h("input", { value: url, placeholder: "Web address", "aria-label": "Web address", style: { flex: "1" } });
  const body = h("div", { class: "reader" });
  el.append(h("form", { class: "app-toolbar", onsubmit: (e) => { e.preventDefault(); open(input.value.trim()); } }, input, h("button", { type: "submit" }, "Read")), body);

  async function open(u) {
    if (!u) return;
    url = u;
    input.value = u;
    ctx.setParams({ url });
    body.replaceChildren(h("div", { class: "app-empty" }, "Loading…"));
    try {
      page = await ctx.call("reader", { url });
      body.replaceChildren(h("h2", {}, page.title), h("div", { class: "meta" }, h("a", { href: page.url, target: "_blank", rel: "noopener noreferrer" }, page.url), ` · fetched ${page.fetched}`),
        ...page.text.split("\n").map((p) => h("p", {}, p)));
    } catch (e) {
      page = null;
      body.replaceChildren(h("div", { class: "app-empty" }, e.message));
    }
  }

  // Open the sources of a research result when the owner clicks one in the chat.
  ctx.expose({ current: () => (page ? `the web page "${page.title}" (${page.url})` : ""), navigate: (p) => p.url && p.url !== url && open(p.url) });
  if (url) open(url);
  else body.replaceChildren(h("div", { class: "app-empty" }, "Type an address, or ask Atomic to research something."));
}
