// GitHub panel: pick a repository, browse its issues and pull requests, read one.

export function render(el, ctx) {
  const { h, md } = ctx;
  let repo = ctx.params.repo || ctx.state.repo || "";
  let kind = ctx.params.kind || "issues";
  let open = ctx.params.number || null;
  let item = null;

  const repoSel = h("select", { "aria-label": "Repository", onchange: () => { repo = repoSel.value; ctx.state.repo = repo; open = null; load(); } });
  const tabs = h("span", { class: "row", style: { margin: 0 } });
  const list = h("ul", { class: "app-list gh-list" });
  const view = h("div", { class: "gh-view" });
  el.append(h("div", { class: "gh" }, h("div", { class: "app-toolbar" }, repoSel, tabs), h("div", { class: "mail-main" }, list, view)));

  function save() { ctx.setParams({ repo, kind, number: open }); }

  async function repos() {
    try {
      const rs = await ctx.call("my_repos");
      repoSel.replaceChildren(...rs.map((r) => h("option", { value: r.name, selected: r.name === repo }, r.name)));
      if (!repo && rs.length) repo = rs[0].name;
      return true;
    } catch (e) {
      list.replaceChildren(h("li", { class: "app-empty" }, e.message));
      return false;
    }
  }

  async function load() {
    tabs.replaceChildren(...[["issues", "Issues"], ["prs", "Pull requests"]].map(([k, n]) =>
      h("button", { class: k === kind ? "primary" : "", onclick: () => { kind = k; open = null; load(); } }, n)));
    save();
    if (!repo) return;
    list.replaceChildren(h("li", { class: "app-empty" }, "Loading…"));
    try {
      const r = kind === "issues" ? (await ctx.call("list_issues", { repo })).issues : (await ctx.call("list_prs", { repo })).pulls;
      list.replaceChildren(...r.map((i) => h("li", { class: i.number === open ? "sel" : "", onclick: () => show(i.number) },
        h("span", { class: "meta" }, `#${i.number}`), h("span", { style: { flex: "1" } }, i.title), h("span", { class: "meta" }, i.author || ""))));
      if (!r.length) list.append(h("li", { class: "app-empty" }, "Nothing open."));
    } catch (e) { list.replaceChildren(h("li", { class: "app-empty" }, e.message)); }
    if (open) show(open);
  }

  async function show(n) {
    open = n;
    save();
    view.replaceChildren(h("div", { class: "app-empty" }, "Loading…"));
    try {
      item = kind === "issues" ? await ctx.call("read_issue", { repo, number: n }) : await ctx.call("read_pr", { repo, number: n });
      view.replaceChildren(h("div", { class: "app-pad" },
        h("h3", {}, `#${item.number} ${item.title}`), h("div", { class: "meta" }, `${item.state} · ${item.author}`),
        h("div", { class: "md", html: md(item.body || "") }),
        ...(item.thread || []).map((c) => h("div", { class: "gh-comment" }, h("strong", {}, c.author), h("div", { class: "md", html: md(c.body) }))),
        item.files ? h("ul", {}, ...item.files.map((f) => h("li", {}, h("code", {}, f.file), ` ${f.changes}`))) : null));
    } catch (e) { view.replaceChildren(h("div", { class: "app-empty" }, e.message)); }
  }

  ctx.expose({
    current: () => (item ? `${kind === "issues" ? "issue" : "pull request"} #${item.number} "${item.title}" in ${repo}` : repo ? `the repository ${repo}` : ""),
    navigate: (p) => { if (p.repo) repo = p.repo; if (p.kind) kind = p.kind; open = p.number || null; load(); },
  });
  repos().then((ok) => ok && load());
}
