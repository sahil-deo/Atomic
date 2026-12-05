// GitHub panel: saved repos quick access, starred repos, repository READMEs, issues, and pull requests.

export function render(el, ctx) {
  const { h, md, icon } = ctx;
  let repo = ctx.params.repo !== undefined ? (ctx.params.repo || "") : (ctx.state.repo || "");
  let kind = ctx.params.kind || ctx.state.kind || "readme";
  let issueState = ctx.state.issueState || "open";
  let open = ctx.params.number || null;
  let item = null;
  let previewRepo = null;
  let rawReadme = false;
  let repoFilter = "";

  let savedList = [];
  let myList = [];
  let starredList = [];
  let authErr = "";

  const repoSearch = h("input", { class: "gh-repo-filter", placeholder: "Find a repository…", "aria-label": "Find a repository", oninput: () => drawRepoSide() });
  const repoList = h("ul", { class: "app-list gh-side-list" });
  const repoSide = h("div", { class: "gh-side" }, h("div", { class: "gh-side-head" }, repoSearch), repoList);
  const saveBtn = h("button", { type: "button", class: "gh-save-btn", title: "Save repo to Saved tab", onclick: () => toggleSave(repo) });
  const addBtn = h("button", { type: "button", class: "gh-add-btn", title: "Save a repository by owner/name", onclick: () => addRepoPrompt() }, "+ Add");
  const tabs = h("div", { class: "cal-seg gh-tabs", role: "group", "aria-label": "GitHub view" });
  const bodyBox = h("div", { class: "gh-body" });
  const modalBox = h("div", { class: "cal-modal-wrap" });

  const main = h("div", { class: "gh-main" }, repoSide, bodyBox);
  ctx.collapsible(main, "repos");

  el.append(h("div", { class: "gh" },
    h("div", { class: "app-toolbar gh-toolbar" },
      saveBtn,
      addBtn,
      h("span", { class: "grow" }),
      tabs),
    main,
    modalBox));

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
  function drawRepoSide() {
    const seen = new Set();
    const q = repoSearch.value.trim().toLowerCase();
    const rows = [];
    const group = (label, repos) => {
      const fresh = repos.filter((r) => !seen.has(r.name.toLowerCase()));
      fresh.forEach((r) => seen.add(r.name.toLowerCase()));
      const shown = fresh.filter((r) => r.name.toLowerCase().includes(q));
      if (!shown.length) return;
      rows.push(h("li", { class: "list-head app-section" }, label), ...shown.map((r) => h("li", {},
        h("button", {
          type: "button",
          class: `gh-side-item${r.name.toLowerCase() === repo.toLowerCase() ? " sel" : ""}`,
          title: r.name,
          onclick: () => selectRepo(r.name),
        }, r.name))));
    };
    const known = repo && findRepoMeta(repo);
    if (repo && !known) group("Open", [{ name: repo }]);
    group("Saved", savedList);
    group("Mine", myList);
    group("Starred", starredList);
    if (!rows.length) rows.push(h("li", { class: "app-empty" }, q ? "No matches." : "No repositories yet."));
    repoList.replaceChildren(...rows);
  }

  function syncRepoControls() {
    drawRepoSide();
    const saved = isSaved(repo);
    saveBtn.textContent = saved ? "★ Saved" : "☆ Save";
    saveBtn.classList.toggle("primary", saved);
    saveBtn.disabled = !repo;
  }

  function drawTabs() {
    const defs = [
      ["readme", "README"],
      ["issues", "Issues"],
      ["prs", "PRs"],
      ["starred", `Starred${starredList.length ? ` (${starredList.length})` : ""}`],
      ["saved", `Saved${savedList.length ? ` (${savedList.length})` : ""}`],
    ];
    tabs.replaceChildren(...defs.map(([k, lbl]) =>
      h("button", {
        type: "button",
        "data-kind": k,
        class: `cal-seg-btn${kind === k ? " active" : ""}`,
        onclick: () => {
          kind = k;
          open = null;
          item = null;
          load();
        },
      }, lbl)));
  }

  async function selectRepo(name, { resetKind = false } = {}) {
    repo = name || "";
    open = null;
    item = null;
    if (!repo) {
      syncRepoControls();
      await load();
      return;
    }
    if (resetKind || kind === "starred" || kind === "saved") kind = "readme";
    syncRepoControls();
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
    syncRepoControls();
    drawTabs();
    ctx.toast(`Saved ${saved.name} for quick access.`);
    return saved;
  }

  async function unsave(name) {
    try {
      await ctx.call("unsave_repo", { repo: name });
      savedList = await ctx.call("saved_repos").catch(() => savedList.filter((x) => x.name !== name));
      syncRepoControls();
      drawTabs();
      if (kind === "saved") load();
      ctx.toast(`Removed ${name} from saved.`);
    } catch (e) { ctx.toast(e.message, true); }
  }

  // Takes "owner/name", or a repo object from a list (its details are saved with it).
  async function toggleSave(r) {
    const name = typeof r === "string" ? r : r?.name;
    if (!name) return;
    try {
      if (isSaved(name)) await unsave(name);
      else {
        await saveRepoObj(r);
        if (kind === "saved" || kind === "starred") load();
      }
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
    syncRepoControls();
    drawTabs();
  }

  async function refreshAll() {
    await loadSources();
    await load();
  }

  function repoCardEl(meta, targetRepo, { showOpenBtns = false, onBack = null } = {}) {
    const saved = isSaved(targetRepo);
    const url = meta?.url || `https://github.com/${targetRepo}`;
    const stats = [
      meta?.private ? "Private" : meta ? "Public" : "",
      meta?.language || "",
      meta?.stars != null && meta.stars > 0 ? `★ ${meta.stars}` : "",
      meta?.forks != null && meta.forks > 0 ? `Forks ${meta.forks}` : "",
      meta?.default_branch ? `Branch ${meta.default_branch}` : "",
    ].filter(Boolean);

    return h("div", { class: "gh-repo-card" },
      h("div", { class: "gh-repo-head" },
        onBack ? h("button", { type: "button", class: "pane-back-btn", onclick: onBack }, "← Repos") : null,
        h("div", { class: "gh-repo-title-wrap" },
          h("h3", { class: "gh-repo-name" }, targetRepo),
          stats.length ? h("div", { class: "gh-repo-stats" }, ...stats.map((s) => h("span", { class: "badge" }, s))) : null),
        h("div", { class: "gh-repo-actions" },
          showOpenBtns ? h("button", { type: "button", class: "primary", onclick: () => selectRepo(targetRepo) }, "Open") : null,
          h("button", { type: "button", class: saved ? "primary" : "", onclick: () => toggleSave(meta || targetRepo) }, saved ? "★ Saved" : "☆ Save"),
          h("a", { class: "gh-ext-link", href: url, target: "_blank", rel: "noopener noreferrer" }, "GitHub ↗"))),
      meta?.description ? h("p", { class: "gh-repo-desc" }, meta.description) : null);
  }

  async function renderReadmeInto(container, targetRepo, { showOpenBtns = false, onBack = null } = {}) {
    container.replaceChildren(ctx.skeleton("div", 4));
    if (!targetRepo) {
      container.replaceChildren(h("div", { class: "mail-empty-pane" },
        h("div", { class: "mail-empty-title" }, authErr ? "GitHub not connected" : "No repository selected"),
        h("div", {}, authErr || "Pick a repository, view your Starred repos, or click + Add to save any owner/name."),
        h("div", { class: "row", style: { justifyContent: "center", marginTop: "8px" } },
          h("button", { type: "button", class: "primary", onclick: () => addRepoPrompt() }, "+ Add repo"))));
      return;
    }

    const [metaRes, rmRes] = await Promise.allSettled([
      ctx.call("read_repo", { repo: targetRepo }),
      ctx.call("read_readme", { repo: targetRepo }),
    ]);
    const meta = metaRes.status === "fulfilled" ? metaRes.value : findRepoMeta(targetRepo);
    const readme = rmRes.status === "fulfilled" ? rmRes.value : null;
    const rmErr = rmRes.status === "rejected" ? (rmRes.reason?.message || "") : "";

    const bodyNode = readme?.content
      ? (rawReadme
          ? h("pre", { class: "files-text gh-readme-raw" }, readme.content)
          : h("div", { class: "bubble md gh-readme", html: md(readme.content) }))
      : h("div", { class: "app-empty" }, rmErr && !rmErr.includes("404") ? rmErr : "No README found in this repository.");

    container.replaceChildren(h("div", { class: "gh-readme-wrap" },
      repoCardEl(meta, targetRepo, { showOpenBtns, onBack }),
      h("div", { class: "gh-readme-bar" },
        h("span", { class: "meta" }, readme?.path || "README.md"),
        readme?.content ? h("button", {
          type: "button",
          class: "sched-mini-btn",
          onclick: () => { rawReadme = !rawReadme; renderReadmeInto(container, targetRepo, { showOpenBtns, onBack }); },
        }, rawReadme ? "Preview" : "Raw") : null),
      bodyNode));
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

  async function renderIssuesOrPrs() {
    const list = h("ul", { class: "app-list gh-list" });
    const view = h("div", { class: "gh-view" });
    const mainBox = h("div", { class: "mail-main" }, list, view);
    ctx.collapsible(mainBox);
    bodyBox.replaceChildren(mainBox);

    if (!repo) {
      list.replaceChildren(h("li", { class: "app-empty" }, authErr || "Select or save a repository first."));
      return;
    }

    const headItem = h("li", { class: "gh-list-controls" },
      h("div", { class: "cal-seg" },
        ...[["open", "Open"], ["closed", "Closed"], ["all", "All"]].map(([st, lbl]) =>
          h("button", {
            type: "button",
            class: issueState === st ? "active" : "",
            onclick: () => { issueState = st; open = null; mainBox.classList.remove("has-detail"); load(); },
          }, lbl))),
      h("span", { class: "grow" }),
      kind === "issues" ? h("button", { type: "button", class: "primary sched-mini-btn", onclick: openNewIssueModal }, "+ New issue") : null);

    list.replaceChildren(headItem, ctx.skeleton("li"));
    try {
      const r = kind === "issues"
        ? (await ctx.call("list_issues", { repo, state: issueState })).issues
        : (await ctx.call("list_prs", { repo, state: issueState })).pulls;
      list.replaceChildren(headItem, ...r.map((i) => h("li", {
        class: `gh-row${i.number === open ? " sel" : ""}`,
        onclick: () => showIssueOrPr(i.number, list, view, mainBox),
      },
      h("span", { class: "meta" }, `#${i.number}`),
      h("div", { style: { flex: "1", minWidth: "0" } },
        h("div", { class: "gh-row-title" }, i.title),
        h("div", { class: "meta" }, [i.author, i.branch, i.draft ? "draft" : ""].filter(Boolean).join(" · "))),
      ...(i.labels || []).slice(0, 2).map((lb) => h("span", { class: "badge" }, lb)))));
      if (!r.length) list.append(h("li", { class: "app-empty" }, `No ${issueState} ${kind === "issues" ? "issues" : "pull requests"}.`));
    } catch (e) { list.replaceChildren(headItem, h("li", { class: "app-empty" }, e.message)); }

    if (open) showIssueOrPr(open, list, view, mainBox);
    else {
      mainBox.classList.remove("has-detail");
      view.replaceChildren(h("div", { class: "mail-empty-pane" },
        h("div", { class: "mail-empty-title" }, kind === "issues" ? "Issues" : "Pull requests"),
        h("div", {}, `Select an item from ${repo} to read details and comments.`)));
    }
  }

  async function showIssueOrPr(n, list, view, mainBox) {
    open = n;
    mainBox?.classList.add("has-detail");
    saveState();
    list.querySelectorAll("li.gh-row").forEach((li) => {
      li.classList.toggle("sel", li.firstChild?.textContent === `#${n}`);
    });
    view.replaceChildren(ctx.skeleton("div", 4));
    try {
      item = kind === "issues" ? await ctx.call("read_issue", { repo, number: n }) : await ctx.call("read_pr", { repo, number: n });
      const commentInp = h("textarea", { rows: 3, placeholder: "Write a comment…" });
      const meta = [item.state, item.author, item.additions != null ? `+${item.additions} -${item.deletions}` : ""].filter(Boolean).join(" · ");
      view.replaceChildren(h("div", { class: "app-pad" },
        h("div", { class: "row", style: { marginTop: 0 } },
          h("button", { type: "button", class: "pane-back-btn", onclick: () => { open = null; item = null; mainBox?.classList.remove("has-detail"); load(); } }, kind === "issues" ? "← Issues" : "← PRs"),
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
              showIssueOrPr(item.number, list, view, mainBox);
            } catch (err) { ctx.toast(err.message, true); }
          },
        },
        commentInp,
        h("div", { class: "row" }, h("button", { type: "submit", class: "primary" }, "Comment")))));
    } catch (e) { view.replaceChildren(h("div", { class: "app-empty" }, e.message)); }
  }

  function renderRepoBrowser(mode) {
    const items = mode === "starred" ? starredList : savedList;
    const list = h("ul", { class: "app-list gh-list" });
    const view = h("div", { class: "gh-view" });
    const mainBox = h("div", { class: "mail-main" }, list, view);
    ctx.collapsible(mainBox);
    bodyBox.replaceChildren(mainBox);

    const searchInp = h("input", {
      class: "gh-repo-filter",
      value: repoFilter,
      placeholder: mode === "starred" ? "Filter starred repositories…" : "Filter saved repositories…",
      oninput: () => { repoFilter = searchInp.value; drawRepoRows(); },
    });

    const headCtrl = h("li", { class: "gh-list-controls" },
      searchInp,
      mode === "saved" ? h("button", { type: "button", class: "primary sched-mini-btn", onclick: () => addRepoPrompt() }, "+ Save repo") : null);

    if (!previewRepo || !items.some((r) => r.name === previewRepo)) {
      previewRepo = items[0]?.name || null;
    }

    const closeRepoPreview = () => { mainBox.classList.remove("has-detail"); };

    function drawRepoRows() {
      const q = repoFilter.trim().toLowerCase();
      const filtered = q ? items.filter((r) => r.name.toLowerCase().includes(q) || (r.description || "").toLowerCase().includes(q) || (r.language || "").toLowerCase().includes(q)) : items;
      list.replaceChildren(headCtrl, ...filtered.map((r) => {
        const saved = isSaved(r.name);
        return h("li", {
          class: `gh-repo-item${r.name === previewRepo ? " sel" : ""}`,
          onclick: () => {
            previewRepo = r.name;
            mainBox.classList.add("has-detail");
            drawRepoRows();
            renderReadmeInto(view, r.name, { showOpenBtns: true, onBack: closeRepoPreview });
          },
        },
        h("div", { style: { flex: "1", minWidth: "0" } },
          h("div", { class: "gh-row-title" }, r.name),
          r.description ? h("div", { class: "meta gh-row-desc" }, r.description) : null,
          h("div", { class: "meta" }, [r.language, r.stars ? `★ ${r.stars}` : "", r.private ? "private" : ""].filter(Boolean).join(" · "))),
        h("div", { class: "sched-row-actions" },
          h("button", {
            type: "button",
            class: `sched-mini-btn${saved ? " primary" : ""}`,
            title: saved ? "Remove from saved" : "Save for quick access",
            onclick: (e) => { e.stopPropagation(); toggleSave(r); },
          }, saved ? "Saved" : "Save")));
      }));
      if (!filtered.length) {
        list.append(h("li", { class: "app-empty" },
          mode === "starred"
            ? (authErr || (items.length ? "No matching starred repositories." : "No starred repositories found."))
            : (items.length ? "No matching saved repositories." : "No saved repositories yet. Click + Save repo or star/save any repository.")));
      }
    }

    drawRepoRows();
    if (previewRepo) renderReadmeInto(view, previewRepo, { showOpenBtns: true, onBack: closeRepoPreview });
    else {
      view.replaceChildren(h("div", { class: "mail-empty-pane" },
        h("div", { class: "mail-empty-title" }, mode === "starred" ? "Starred repositories" : "Saved repositories"),
        h("div", {}, mode === "starred"
          ? "Browse repositories you starred on GitHub and preview their README."
          : "Save any GitHub repository (owner/name) for instant access to its README, issues, and PRs."),
        mode === "saved" ? h("div", { class: "row", style: { justifyContent: "center", marginTop: "8px" } },
          h("button", { type: "button", class: "primary", onclick: () => addRepoPrompt() }, "+ Save repo")) : null));
    }
  }

  async function load({ save = true } = {}) {
    drawTabs();
    syncRepoControls();
    // The Starred and Saved tabs are repository lists themselves.
    main.classList.toggle("no-side", kind === "starred" || kind === "saved");
    if (save) saveState();
    if (kind === "readme") {
      await renderReadmeInto(bodyBox, repo);
    } else if (kind === "starred" || kind === "saved") {
      renderRepoBrowser(kind);
    } else {
      await renderIssuesOrPrs();
    }
  }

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

  refreshAll();
}
