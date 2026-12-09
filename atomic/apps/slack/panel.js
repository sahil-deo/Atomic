// Slack panel: channels and direct messages, message feed, threads, search, and a composer with @mentions.

export function render(el, ctx) {
  const { h, icon } = ctx;
  let channels = [];
  let people = [];
  let peopleError = "";   // why @ has nobody to suggest
  let channel = ctx.params.channel || ctx.state.channel || "";
  let thread = ctx.params.ts || "";
  let query = "";
  let filter = "";
  let seq = 0;   // drops answers that arrive after the view moved on
  const closed = new Set(ctx.state.closed || []);
  const drafts = new Map();   // unsent text per conversation or thread

  const search = h("input", { class: "slk-search", type: "search", placeholder: "Search all messages", "aria-label": "Search Slack messages" });
  const filterBox = h("input", { placeholder: "Jump to…", "aria-label": "Filter conversations", oninput: () => { filter = filterBox.value.trim().toLowerCase(); drawList(); } });
  const list = h("ul", { class: "app-list slk-side" });
  const view = h("div", { class: "slk-view" });
  const main = h("div", { class: "mail-main" }, list, view);
  ctx.collapsible(main);
  el.append(h("div", { class: "slk" },
    h("form", { class: "app-toolbar", onsubmit: (e) => { e.preventDefault(); query = search.value.trim(); thread = ""; load(); } },
      search, h("button", { type: "button", class: "icon-btn", title: "Refresh", "aria-label": "Refresh", onclick: () => refresh() }, icon("refresh", 15))),
    h("div", { class: "slk-body" }, main)));

  const current = () => channels.find((c) => c.id === channel || c.name === channel);
  const label = (c) => (c.kind === "channel" ? `#${c.name}` : c.name);
  const empty = (text) => h("div", { class: "app-empty" }, text);

  function avatar(name) {
    const hue = [...name].reduce((n, ch) => (n * 31 + ch.codePointAt(0)) % 360, 7);
    const initials = name.split(/[\s._-]+/).filter(Boolean).slice(0, 2).map((w) => [...w][0].toUpperCase()).join("") || "?";
    return h("span", { class: "slk-avatar", style: `--hue: ${hue}`, "aria-hidden": "true" }, initials);
  }

  function select(id, ts = "") {
    channel = id;
    thread = ts;
    query = "";
    search.value = "";
    ctx.state.channel = id;
    ctx.setParams({ channel: id, ts });
    drawList();
    load();
  }

  function drawList() {
    const cur = current();
    const row = (c) => h("li", {}, h("button", {
      type: "button",
      class: `slk-conv${cur && c.id === cur.id ? " sel" : ""}`,
      "data-id": c.id,
      onclick: () => select(c.id),
    }, c.kind === "channel" ? h("span", { class: "slk-hash" }, c.private ? icon("lock", 13) : "#") : avatar(c.name), h("span", {}, c.name)));
    const section = (key, title, items) => {
      const shown = items.filter((c) => c.name.toLowerCase().includes(filter));
      const open = filter || !closed.has(key);
      return [h("li", {}, h("button", {
        type: "button", class: "slk-section", "data-section": key, "aria-expanded": String(!!open),
        onclick: () => { closed.has(key) ? closed.delete(key) : closed.add(key); ctx.state.closed = [...closed]; drawList(); },
      }, icon(open ? "chevron_down" : "plus", 12), `${title} (${shown.length})`)), ...(open ? shown.map(row) : [])];
    };
    const focused = document.activeElement === filterBox;
    list.replaceChildren(h("li", { class: "slk-filter" }, filterBox),
      ...section("channels", "Channels", channels.filter((c) => c.kind === "channel")),
      ...section("dms", "Direct messages", channels.filter((c) => c.kind !== "channel")));
    if (focused) filterBox.focus();
  }

  // Message text with @mentions and links picked out; everything stays a text node.
  function rich(m) {
    const names = [...(m.mentions || []), "channel", "here", "everyone"]
      .sort((a, b) => b.length - a.length).map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    const parts = m.text.split(new RegExp(`(@(?:${names.join("|")})|https?://[^\\s)]+)`, "g"));
    return h("div", { class: "slk-text" }, ...parts.map((p, i) => {
      if (i % 2 === 0) return p;
      return p.startsWith("@") ? h("span", { class: "slk-mention" }, p) : h("a", { href: p, target: "_blank", rel: "noopener noreferrer" }, p);
    }));
  }

  function feed(messages, actions) {
    const nodes = [];
    let last = null;
    for (const m of messages) {
      if (m.day !== last?.day) nodes.push(h("div", { class: "slk-day" }, m.day));
      const cont = !actions.search && last && last.day === m.day && last.from === m.from && Number(m.ts) - Number(last.ts) < 300;
      nodes.push(h("div", { class: `slk-msg${cont ? " cont" : ""}` },
        cont ? h("span", {}) : avatar(m.from),
        h("div", {},
          cont ? null : h("div", { class: "slk-who" }, h("strong", {}, m.from), h("span", { class: "slk-time", title: m.when }, m.time), actions.search ? h("span", { class: "badge" }, m.channel) : null),
          rich(m),
          actions.open && m.replies ? h("button", { type: "button", class: "slk-replies", onclick: () => actions.open(m) }, `${m.replies} ${m.replies === 1 ? "reply" : "replies"} →`) : null,
          actions.search ? h("button", { type: "button", class: "slk-replies", onclick: () => select(m.channel_id) }, `Go to ${m.channel} →`) : null),
        actions.open && !m.replies ? h("button", { type: "button", class: "slk-reply", title: "Reply in thread", onclick: () => actions.open(m) }, icon("chat", 12), "Reply") : null));
      last = m;
    }
    return h("div", { class: "slk-feed" }, ...nodes);
  }

  function composer(placeholder, tool, args) {
    const key = `${args.channel}:${args.ts || ""}`;
    const input = h("textarea", { rows: 1, placeholder, "aria-label": placeholder });
    const suggest = h("div", { class: "slk-suggest", role: "listbox" });
    const send = h("button", { class: "primary", title: "Send", "aria-label": "Send" }, icon("send", 15));
    let matches = [];
    let pick = 0;
    let start = -1;   // where the "@" being completed is

    const grow = () => { input.style.height = "auto"; input.style.height = `${Math.min(input.scrollHeight + 2, 140)}px`; };
    const hide = () => { matches = []; suggest.replaceChildren(); };

    function choose(p) {
      const caret = input.selectionStart;
      input.value = `${input.value.slice(0, start)}@${p.name} ${input.value.slice(caret)}`;
      const at = start + p.name.length + 2;
      input.setSelectionRange(at, at);
      drafts.set(key, input.value);
      hide();
      input.focus();
    }

    function drawSuggest() {
      suggest.replaceChildren(...matches.map((p, i) => h("button", {
        type: "button", role: "option", class: `slk-option${i === pick ? " sel" : ""}`, "aria-selected": String(i === pick),
        onmousedown: (e) => { e.preventDefault(); choose(p); },
      }, h("strong", {}, p.name), h("span", {}, p.real_name === p.name ? `@${p.handle}` : p.real_name))));
      suggest.querySelector(".sel")?.scrollIntoView({ block: "nearest" });
    }

    function complete() {
      const found = /(^|\s)@([^\s@]*(?: [^\s@]*)?)$/.exec(input.value.slice(0, input.selectionStart));
      if (!found) return hide();
      if (!people.length) {
        matches = [];
        suggest.replaceChildren(empty(peopleError || "Loading people…"));
        return;
      }
      const want = found[2].toLowerCase();
      start = found.index + found[1].length;
      matches = people.filter((p) => [p.name, p.real_name, p.handle].some((n) => n.toLowerCase().startsWith(want))).slice(0, 8);
      pick = 0;
      drawSuggest();
    }

    const form = h("form", {
      class: "slk-composer",
      onsubmit: async (e) => {
        e.preventDefault();
        const text = input.value.trim();
        if (!text || send.disabled) return;
        send.disabled = true;
        try {
          await ctx.call(tool, { ...args, text });
          drafts.delete(key);
          await load();
        } catch (err) { ctx.toast(err.message, true); send.disabled = false; }
      },
    }, suggest, input, send);

    input.value = drafts.get(key) || "";
    input.addEventListener("input", () => { drafts.set(key, input.value); grow(); complete(); });
    input.addEventListener("blur", hide);
    input.addEventListener("keydown", (e) => {
      if (e.isComposing) return;
      if (matches.length) {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          pick = (pick + (e.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length;
          return drawSuggest();
        }
        if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); return choose(matches[pick]); }
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); return hide(); }
      }
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); }
    });
    return form;
  }

  async function load() {
    const mine = ++seq;
    main.classList.toggle("has-detail", !!(channel || query));
    if (!channel && !query) { view.replaceChildren(empty("Pick a channel or a person, or search.")); return; }
    view.replaceChildren(ctx.skeleton("div", 5));
    const back = (show) => h("button", {
      type: "button", class: show ? "ghost" : "ghost pane-back-btn",
      onclick: () => (query ? select(channel) : thread ? select(channel) : select("")),
      title: "Back", "aria-label": "Back",
    }, "←");
    try {
      if (query) {
        const found = await ctx.call("search_messages", { query });
        if (mine !== seq) return;
        view.replaceChildren(h("div", { class: "slk-head" }, back(true), h("h3", {}, `Results for “${query}”`)),
          found.length ? feed(found, { search: true }) : empty("No matches."));
        return;
      }
      const r = thread ? await ctx.call("read_thread", { channel, ts: thread }) : await ctx.call("read_channel", { channel });
      if (mine !== seq) return;
      const messages = feed(r.messages, thread ? {} : { open: (m) => select(channel, m.ts) });
      view.replaceChildren(
        h("div", { class: "slk-head" }, back(!!thread), h("h3", {}, thread ? `Thread in ${r.channel}` : r.channel)),
        r.messages.length ? messages : h("div", { class: "slk-feed" }, empty("No messages yet.")),
        thread ? composer("Reply… use @ to mention", "reply_thread", { channel, ts: thread })
          : composer(`Message ${r.channel} — use @ to mention`, "send_message", { channel }));
      const box = view.querySelector(".slk-feed");
      box.scrollTop = box.scrollHeight;
    } catch (e) {
      if (mine === seq) view.replaceChildren(empty(e.message));
    }
  }

  async function refresh() {
    try {
      channels = await ctx.call("list_channels");
    } catch (e) {
      list.replaceChildren(h("li", { class: "app-empty" }, e.message));
      view.replaceChildren(empty(e.message));
      return;
    }
    drawList();
    load();
    // Without the people list the panel still works; the @ popup says why it is empty.
    try {
      people = await ctx.call("list_people");
      peopleError = people.length ? "" : "No people found in this workspace.";
    } catch (e) { peopleError = `Can't suggest people: ${e.message}`; }
  }

  ctx.on("server:accounts", refresh);
  ctx.on("server:app_data", (m) => { if (m.app === ctx.app) refresh(); });
  ctx.on("server:app_fresh", (m) => { if (m.app === ctx.app) refresh(); });
  ctx.on("server:undone", load);
  ctx.expose({
    refresh,
    current: () => {
      const c = current();
      if (!c) return "";
      return thread ? `the thread ${thread} in the Slack conversation ${label(c)}` : `the Slack conversation ${label(c)}`;
    },
    context: () => {
      const c = current();
      return c ? { label: thread ? `Thread in ${label(c)}` : label(c), detail: `channel=${c.name}${thread ? `, ts=${thread}` : ""}` } : null;
    },
    navigate: (p) => select(p.channel || "", p.ts || ""),
  });
  refresh();
}
