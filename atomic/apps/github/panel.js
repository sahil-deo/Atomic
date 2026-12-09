// GitHub panel: a list of every repository (saved, yours, starred); opening one shows its README, issues and pull requests.

export function render(el, ctx) {
  const { h, md } = ctx;
  let repo = ctx.params.repo !== undefined ? (ctx.params.repo || "") : (ctx.state.repo || "");
  let kind = ctx.params.kind || ctx.state.kind || "readme";
  let issueState = ctx.state.issueState || "open";
  let open = ctx.params.number || null;
  let item = null;
  let rawReadme = false;

  let savedList = [];
  let myList = [];
  let starredList = [];
  let authErr = "";

  const search = h("input", { class: "gh-repo-filter", placeholder: "Find a repository…", "aria-label": "Find a repository", oninput: () => drawList() });
  const addBtn = h("button", { type: "button", class: "gh-add-btn", title: "Save a repository by owner/name", onclick: () => addRepoPrompt() }, "+ Add");
  const list = h("ul", { class: "app-list gh-list" });
  const view = h("div", { class: "gh-view" });
  const modalBox = h("div", { class: "cal-modal-wrap" });
  const mainBox = h("div", { class: "mail-main" }, list, view);
  ctx.collapsible(mainBox, "repos");

  el.append(h("div", { class: "gh" }, mainBox, modalBox));

  const isSaved = (name) => !!name && savedList.some((r) => r.name.toLowerCase() === name.toLowerCase());

  const findRepoMeta = (name) => {
    const low = (name || "").toLowerCase();
    return [...savedList, ...myList, ...starredList].find((r) => r.name.toLowerCase() === low) || null;
  };

  function saveState() {
    ctx.state.repo = repo;
    ctx.state.kind = kind;
    ctx.state.issueState = issueState;
    ctx.setParams({ repo, kind, number: open });
  }

  // Every known repository once, under the first group that has it.
  function drawList() {
    const seen = new Set();
    const q = search.value.trim().toLowerCase();
    const rows = [h("li", { class: "gh-list-controls" }, search, addBtn)];
    const group = (label, repos) => {
      const fresh = repos.filter((r) => !seen.has(r.name.toLowerCase()));
      fresh.forEach((r) => seen.add(r.name.toLowerCase()));
      const shown = fresh.filter((r) => `${r.name} ${r.description || ""} ${r.language || ""}`.toLowerCase().includes(q));
      if (!shown.length) return;
      rows.push(h("li", { class: "list-head app-section" }, label), ...shown.map((r) => h("li", {
        class: `gh-repo-item${r.name.toLowerCase() === repo.toLowerCase() ? " sel" : ""}`,
        title: r.name,
        onclick: () => selectRepo(r.name),
      },
      h("div", { style: { flex: "1", minWidth: "0" } },
        h("div", { class: "gh-row-title" }, r.name),
        r.description ? h("div", { class: "meta gh-row-desc" }, r.description) : null,
        h("div", { class: "meta" }, [r.language, r.stars ? `★ ${r.stars}` : "", r.private ? "private" : ""].filter(Boolean).join(" · "))))));
    };
    if (repo && !findRepoMeta(repo)) group("Open", [{ name: repo }]);
    group("Saved", savedList);
    group("Mine", myList);
    group("Starred", starredList);
    if (rows.length === 1) rows.push(h("li", { class: "app-empty" }, q ? "No matches." : (authErr || "No repositories yet. Click + Add to save one.")));
    list.replaceChildren(...rows);
    if (document.activeElement !== search && q) search.focus();
  }

  function showList() {
    repo = "";
    open = null;
    item = null;
    mainBox.classList.remove("has-detail");
    drawList();
    saveState();
    view.replaceChildren(h("div", { class: "mail-empty-pane" },
      h("div", { class: "mail-empty-title" }, authErr ? "GitHub not connected" : "No repository selected"),
      h("div", {}, authErr || "Pick a repository to read its README, issues and pull requests.")));
  }

  async function selectRepo(name) {
    if (!name) return showList();
    repo = name;
    open = null;
    item = null;
    kind = "readme";
    await load();
  }

  async function saveRepoObj(r) {
    const meta = typeof r === "string" ? (findRepoMeta(r) || { name: r }) : r;
    const saved = await ctx.call("save_repo", {
      repo: meta.name,
      description: meta.description || "",
      stars: meta.stars || 0,
      language: meta.language || "",
    });
    savedList = await ctx.call("saved_repos").catch(() => savedList);
    drawList();
    if (repo) load({ save: false });
    ctx.toast(`Saved ${saved.name} for quick access.`);
    return saved;
  }

  async function unsave(name) {
    try {
      await ctx.call("unsave_repo", { repo: name });
      savedList = await ctx.call("saved_repos").catch(() => savedList.filter((x) => x.name !== name));
      drawList();
      if (repo) load({ save: false });
      ctx.toast(`Removed ${name} from saved.`);
    } catch (e) { ctx.toast(e.message, true); }
  }

  // Takes "owner/name", or a repo object from a list (its details are saved with it).
  async function toggleSave(r) {
    const name = typeof r === "string" ? r : r?.name;
    if (!name) return;
    try {
      if (isSaved(name)) await unsave(name);
      else await saveRepoObj(r);
    } catch (e) { ctx.toast(e.message, true); }
  }

  async function addRepoPrompt() {
    const val = await ctx.uiPrompt({
      title: "Save repository",
      message: "Enter owner/name or paste a GitHub repository URL.",
      placeholder: "owner/name",
      confirmLabel: "Save & Open",
    });
    if (!val || !val.trim()) return;
    try {
      const saved = await saveRepoObj(val.trim());
      await selectRepo(saved.name);
    } catch (e) { ctx.toast(e.message, true); }
  }

  async function loadSources() {
    authErr = "";
    const [savRes, myRes, starRes] = await Promise.allSettled([
      ctx.call("saved_repos"),
      ctx.call("my_repos"),
      ctx.call("starred_repos"),
    ]);
    savedList = savRes.status === "fulfilled" ? savRes.value : [];
    myList = myRes.status === "fulfilled" ? myRes.value : [];
    starredList = starRes.status === "fulfilled" ? starRes.value : [];
    if (myRes.status === "rejected" && starRes.status === "rejected") {
      authErr = myRes.reason?.message || starRes.reason?.message || "";
    }
    drawList();
  }

  async function refreshAll() {
    await loadSources();
    if (repo) await load({ save: false });
    else showList();
  }

  const TABS = [["readme", "README"], ["issues", "Issues"], ["prs", "PRs"]];

  // The open repository: back button, title and actions, then README, Issues or PRs below.
  function repoHeaderEl(meta) {
    const saved = isSaved(repo);
    const url = meta?.url || `https://github.com/${repo}`;
    const stats = [
      meta?.private ? "Private" : meta ? "Public" : "",
      meta?.language || "",
      meta?.stars != null && meta.stars > 0 ? `★ ${meta.stars}` : "",
      meta?.forks != null && meta.forks > 0 ? `Forks ${meta.forks}` : "",
      meta?.default_branch ? `Branch ${meta.default_branch}` : "",
    ].filter(Boolean);
    return h("div", { class: "gh-repo-card" },
      h("div", { class: "gh-repo-head" },
        h("button", { type: "button", class: "pane-back-btn", title: "Back", "aria-label": "Back", onclick: showList }, "←"),
        h("div", { class: "gh-repo-title-wrap" },
          h("h3", { class: "gh-repo-name" }, repo),
          stats.length ? h("div", { class: "gh-repo-stats" }, ...stats.map((x) => h("span", { class: "badge" }, x))) : null),
        h("div", { class: "gh-repo-actions" },
          h("button", { type: "button", class: saved ? "primary" : "", onclick: () => toggleSave(meta || repo) }, saved ? "★ Saved" : "☆ Save"),
          h("a", { class: "gh-ext-link", href: url, target: "_blank", rel: "noopener noreferrer" }, "GitHub ↗"))),
      meta?.description ? h("p", { class: "gh-repo-desc" }, meta.description) : null,
      h("div", { class: "cal-seg gh-tabs", role: "group", "aria-label": "Repository view" },
        ...TABS.map(([k, lbl]) => h("button", {
          type: "button",
          "data-kind": k,
          class: `cal-seg-btn${kind === k ? " active" : ""}`,
          onclick: () => { kind = k; open = null; item = null; load(); },
        }, lbl))));
  }

  async function renderReadme(content) {
    content.replaceChildren(ctx.skeleton("div", 4));
    let readme = null;
    let rmErr = "";
    try { readme = await ctx.call("read_readme", { repo }); } catch (e) { rmErr = e.message || ""; }
    const bodyNode = readme?.content
      ? (rawReadme
          ? h("pre", { class: "files-text gh-readme-raw" }, readme.content)
          : h("div", { class: "bubble md gh-readme", html: md(readme.content) }))
      : h("div", { class: "app-empty" }, rmErr && !rmErr.includes("404") ? rmErr : "No README found in this repository.");
    content.replaceChildren(
      h("div", { class: "gh-readme-bar" },
        h("span", { class: "meta" }, readme?.path || "README.md"),
        readme?.content ? h("button", {
          type: "button",
          class: "sched-mini-btn",
          onclick: () => { rawReadme = !rawReadme; renderReadme(content); },
        }, rawReadme ? "Preview" : "Raw") : null),
      bodyNode);
  }

  function openNewIssueModal() {
    if (!repo) return;
    const titleI = h("input", { placeholder: "Issue title", required: true });
    const bodyI = h("textarea", { rows: 5, placeholder: "Describe the issue…" });
    const close = () => modalBox.replaceChildren();
    const form = h("form", {
      class: "cal-form",
      onsubmit: async (e) => {
        e.preventDefault();
        if (!titleI.value.trim()) return ctx.toast("Enter an issue title.");
        try {
          const res = await ctx.call("create_issue", { repo, title: titleI.value.trim(), body: bodyI.value });
          ctx.toast(`Created issue #${res.created}.`);
          close();
          open = res.created;
          await load();
        } catch (err) { ctx.toast(err.message, true); }
      },
    },
    h("label", { class: "field" }, h("span", { class: "field-label" }, "Title"), titleI),
    h("label", { class: "field" }, h("span", { class: "field-label" }, "Description"), bodyI),
    h("div", { class: "cal-detail-actions" },
      h("button", { type: "submit", class: "primary" }, "Create issue"),
      h("button", { type: "button", onclick: close }, "Cancel")));

    modalBox.replaceChildren(h("div", {
      class: "cal-backdrop",
      onclick: (e) => { if (e.target === e.currentTarget) close(); },
    }, h("div", { class: "cal-detail", role: "dialog", "aria-modal": "true" },
      h("div", { class: "cal-detail-head" },
        h("strong", { class: "cal-detail-title" }, `New issue in ${repo}`),
        h("button", { type: "button", class: "icon-btn", onclick: close }, "×")),
      form)));
    titleI.focus();
  }

  async function renderIssuesOrPrs(content) {
    const label = kind === "issues" ? "Issues" : "PRs";
    const head = h("div", { class: "gh-list-controls" },
      h("div", { class: "cal-seg" },
        ...[["open", "Open"], ["closed", "Closed"], ["all", "All"]].map(([st, lbl]) =>
          h("button", {
            type: "button",
            class: issueState === st ? "active" : "",
            onclick: () => { issueState = st; open = null; load(); },
          }, lbl))),
      h("span", { class: "grow" }),
      kind === "issues" ? h("button", { type: "button", class: "primary sched-mini-btn", onclick: openNewIssueModal }, "+ New issue") : null);
    const rows = h("ul", { class: "app-list gh-rows" }, ctx.skeleton("li"));
    content.replaceChildren(head, rows);
    if (open) return showIssueOrPr(open, content, label);
    try {
      const r = kind === "issues"
        ? (await ctx.call("list_issues", { repo, state: issueState })).issues
        : (await ctx.call("list_prs", { repo, state: issueState })).pulls;
      rows.replaceChildren(...r.map((i) => h("li", {
        class: "gh-row",
        onclick: () => showIssueOrPr(i.number, content, label),
      },
      h("span", { class: "meta" }, `#${i.number}`),
      h("div", { style: { flex: "1", minWidth: "0" } },
        h("div", { class: "gh-row-title" }, i.title),
        h("div", { class: "meta" }, [i.author, i.branch, i.draft ? "draft" : ""].filter(Boolean).join(" · "))),
      ...(i.labels || []).slice(0, 2).map((lb) => h("span", { class: "badge" }, lb)))));
      if (!r.length) rows.append(h("li", { class: "app-empty" }, `No ${issueState} ${kind === "issues" ? "issues" : "pull requests"}.`));
    } catch (e) { rows.replaceChildren(h("li", { class: "app-empty" }, e.message)); }
  }

  async function showIssueOrPr(n, content, label) {
    open = n;
    saveState();
    content.replaceChildren(ctx.skeleton("div", 4));
    try {
      item = kind === "issues" ? await ctx.call("read_issue", { repo, number: n }) : await ctx.call("read_pr", { repo, number: n });
      const commentInp = h("textarea", { rows: 3, placeholder: "Write a comment…" });
      const meta = [item.state, item.author, item.additions != null ? `+${item.additions} -${item.deletions}` : ""].filter(Boolean).join(" · ");
      content.replaceChildren(h("div", { class: "app-pad" },
        h("div", { class: "row", style: { marginTop: 0 } },
          h("button", { type: "button", class: "pane-back-btn show", title: "Back", "aria-label": "Back", onclick: () => { open = null; item = null; load(); } }, "←"),
          h("h3", { style: { margin: 0, flex: "1", minWidth: 0 } }, `#${item.number} ${item.title}`)),
        h("div", { class: "meta", style: { marginBottom: "10px" } }, meta),
        h("div", { class: "bubble md", html: md(item.body || "") }),
        item.files?.length ? h("div", { style: { marginTop: "12px" } },
          h("h4", {}, `Changed files (${item.files.length})`),
          h("ul", { class: "app-list" }, ...item.files.map((f) => h("li", {}, h("code", {}, f.file), h("span", { class: "grow" }), h("span", { class: "meta" }, f.changes))))) : null,
        ...(item.thread || []).map((c) => h("div", { class: "gh-comment" }, h("strong", {}, c.author), h("div", { class: "bubble md", html: md(c.body) }))),
        h("form", {
          class: "gh-comment-form",
          onsubmit: async (e) => {
            e.preventDefault();
            if (!commentInp.value.trim()) return;
            try {
              await ctx.call("add_comment", { repo, number: item.number, body: commentInp.value.trim() });
              ctx.toast("Comment posted.");
              showIssueOrPr(item.number, content, label);
            } catch (err) { ctx.toast(err.message, true); }
          },
        },
        commentInp,
        h("div", { class: "row" }, h("button", { type: "submit", class: "primary" }, "Comment")))));
    } catch (e) { content.replaceChildren(h("div", { class: "app-empty" }, e.message)); }
  }

  async function load({ save = true } = {}) {
    if (!repo) return showList();
    if (kind !== "issues" && kind !== "prs") kind = "readme";
    if (save) saveState();
    mainBox.classList.add("has-detail");
    drawList();
    const content = h("div", { class: "gh-content" });
    const meta = findRepoMeta(repo);
    view.replaceChildren(h("div", { class: "gh-detail" }, repoHeaderEl(meta), content));
    // Details such as stars and branch arrive after the page itself.
    if (!meta?.default_branch) {
      ctx.call("read_repo", { repo }).then((full) => {
        if (full && repo.toLowerCase() === full.name.toLowerCase()) view.firstChild?.firstChild?.replaceWith(repoHeaderEl(full));
      }).catch(() => {});
    }
    if (kind === "readme") await renderReadme(content);
    else await renderIssuesOrPrs(content);
  }

  ctx.on("server:app_fresh", (m) => { if (m.app === ctx.app && (m.tool === "my_repos" || m.tool === "starred_repos")) loadSources(); });

  ctx.expose({
    refresh: () => refreshAll(),
    current: () => {
      if (item) return `${kind === "issues" ? "issue" : "pull request"} #${item.number} "${item.title}" in ${repo}`;
      if (kind === "readme" && repo) return `README of ${repo}`;
      return repo ? `the repository ${repo}` : "";
    },
    context: () => {
      if (item) return { label: `${repo} #${item.number}`, detail: `repo=${repo}, kind=${kind}, number=${item.number}, title=${item.title}` };
      if (repo) return { label: repo, detail: `repo=${repo}, tab=${kind}` };
      return null;
    },
    navigate: (p) => {
      const nextRepo = p.repo !== undefined ? (p.repo || "") : repo;
      const nextKind = p.kind || kind;
      const nextOpen = p.number !== undefined ? (p.number || null) : open;
      if (nextRepo === repo && nextKind === kind && nextOpen === open) return;
      repo = nextRepo;
      kind = nextKind;
      open = nextOpen;
      item = null;
      load({ save: false });
    },
  });

  loadSources().then(() => (repo ? load({ save: false }) : showList()));
}
