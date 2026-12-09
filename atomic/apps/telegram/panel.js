// Telegram panel: chat list with unread counts, message bubbles, search across chats, replies and a composer.

const FILTERS = [["all", "All"], ["unread", "Unread"], ["private", "People"], ["group", "Groups"], ["channel", "Channels"]];
const POLL_MS = 30000;

export function render(el, ctx) {
  const { h, icon } = ctx;
  let chats = null;
  let chat = ctx.params.chat || ctx.state.chat || "";
  let filter = ctx.state.filter || "all";
  let typed = "";          // what is in the search box: narrows the chat list as you type
  let query = "";          // a submitted message search
  let messages = [];
  let canOlder = false;
  let replyTo = null;
  let seq = 0;             // drops answers that arrive after the view moved on
  let polling = false;
  const drafts = new Map();

  const search = h("input", {
    class: "tg-search", type: "search", placeholder: "Search chats, Enter for messages", "aria-label": "Search Telegram",
    oninput: () => { typed = search.value.trim().toLowerCase(); drawList(); if (!typed && query) { query = ""; load(); } },
  });
  const pills = h("div", { class: "tg-filters", role: "group", "aria-label": "Show chats" });
  const list = h("ul", { class: "tg-list" });
  const side = h("div", { class: "tg-side" },
    h("form", { class: "tg-searchbar", onsubmit: (e) => { e.preventDefault(); query = search.value.trim(); load(); } }, icon("search", 14), search),
    pills, list);
  const view = h("div", { class: "tg-view" });
  const main = h("div", { class: "mail-main" }, side, view);
  ctx.collapsible(main);
  const root = h("div", { class: "tg" }, main);
  el.append(root);

  const current = () => (chats || []).find((c) => c.id === chat || c.name === chat);
  const blank = (title, text, action) => h("div", { class: "tg-blank" }, h("div", { class: "tg-blank-icon" }, icon("telegram", 28)),
    h("strong", {}, title), text ? h("p", {}, text) : null, action || null);
  const clock = (ts) => new Date(ts * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  const dayOf = (ts) => new Date(ts * 1000).toDateString();
  const dayLabel = (ts) => {
    const d = new Date(ts * 1000);
    const days = Math.round((new Date(new Date().toDateString()) - new Date(d.toDateString())) / 86400000);
    if (days === 0) return "Today";
    if (days === 1) return "Yesterday";
    return d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long", ...(d.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }) });
  };
  const stamp = (ts) => {
    if (dayOf(ts) === new Date().toDateString()) return clock(ts);
    const d = new Date(ts * 1000);
    return d.toLocaleDateString(undefined, Date.now() - d < 6 * 86400000 ? { weekday: "short" } : { day: "numeric", month: "short" });
  };
  const hueOf = (name) => [...name].reduce((n, ch) => (n * 31 + ch.codePointAt(0)) % 360, 7);

  function avatar(c) {
    const initials = c.name.split(/[\s._-]+/).filter(Boolean).slice(0, 2).map((w) => [...w][0].toUpperCase()).join("") || "?";
    return h("span", { class: `tg-avatar${c.kind === "saved" ? " saved" : ""}`, style: `--hue: ${hueOf(c.name)}`, "aria-hidden": "true" },
      c.kind === "saved" ? icon("save", 17) : initials);
  }

  function select(id) {
    if (id !== chat) replyTo = null;
    chat = id;
    query = "";
    typed = "";
    search.value = "";
    ctx.state.chat = id;
    ctx.setParams({ chat: id });
    drawList();
    load();
  }

  function drawList() {
    if (!chats) return;
    const cur = current();
    const fits = (c) => (filter === "all" || (filter === "unread" ? c.unread > 0 : filter === "private" ? ["private", "bot", "saved"].includes(c.kind) : c.kind === filter))
      && (!typed || c.name.toLowerCase().includes(typed) || c.username.toLowerCase().includes(typed));
    const unread = chats.filter((c) => c.unread && !c.muted).length;
    pills.replaceChildren(...FILTERS.map(([id, label]) => h("button", {
      type: "button", class: `tg-pill${filter === id ? " on" : ""}`, "data-filter": id, "aria-pressed": String(filter === id),
      onclick: () => { filter = id; ctx.state.filter = id; drawList(); },
    }, label, id === "unread" && unread ? h("span", { class: "tg-pill-count" }, unread) : null)));
    const shown = chats.filter(fits).sort((a, b) => (b.pinned - a.pinned) || ((b.last?.ts || 0) - (a.last?.ts || 0)));
    const scroll = list.scrollTop;
    list.replaceChildren(...shown.map((c) => h("li", {}, h("button", {
      type: "button", class: `tg-chat${cur && c.id === cur.id ? " sel" : ""}`, "data-id": c.id, onclick: () => select(c.id),
    }, avatar(c),
      h("span", { class: "tg-chat-text" },
        h("span", { class: "tg-chat-top" }, h("strong", {}, c.name), c.last ? h("time", {}, stamp(c.last.ts)) : null),
        h("span", { class: "tg-chat-bottom" },
          h("span", { class: "tg-preview" }, c.last?.out ? h("span", { class: "tg-you" }, "You: ") : null, (c.last?.text || "").replace(/\s+/g, " ")),
          c.mentions ? h("span", { class: "tg-count", title: "You were mentioned" }, "@") : null,
          c.unread ? h("span", { class: `tg-count${c.muted ? " muted" : ""}`, title: `${c.unread} unread` }, c.unread > 999 ? "999+" : c.unread)
            : c.pinned ? h("span", { class: "tg-pinned" }, "Pinned") : null))))));
    if (!shown.length) list.append(h("li", { class: "tg-none" }, typed ? "No chat by that name. Press Enter to search messages." : "Nothing here."));
    list.scrollTop = scroll;
  }

  // Message text with links picked out; everything stays a text node.
  function rich(text) {
    return h("span", { class: "tg-text" }, ...text.split(/(https?:\/\/[^\s<>"]+[^\s<>".,;:!?)\]])/g).map((p, i) =>
      (i % 2 ? h("a", { href: p, target: "_blank", rel: "noopener noreferrer" }, p) : p)));
  }

  function jumpTo(id) {
    const target = view.querySelector(`[data-msg="${id}"]`);
    if (!target) return ctx.toast("That message is further back. Load earlier messages first.");
    target.scrollIntoView({ block: "center", behavior: "smooth" });
    target.classList.add("flash");
    setTimeout(() => target.classList.remove("flash"), 1200);
  }

  function bubbles(c) {
    const byId = new Map(messages.map((m) => [m.id, m]));
    const named = c.kind === "group";
    const nodes = [];
    let last = null;
    for (const m of messages) {
      const newDay = !last || dayOf(m.ts) !== dayOf(last.ts);
      if (newDay) nodes.push(h("div", { class: "tg-day" }, h("span", {}, dayLabel(m.ts))));
      if (!m.text && !m.media) continue;
      const cont = !newDay && last.out === m.out && last.from === m.from && m.ts - last.ts < 300;
      const quoted = m.reply_to ? byId.get(m.reply_to) : null;
      nodes.push(h("div", { class: `tg-row${m.out ? " out" : ""}${cont ? " cont" : ""}`, "data-msg": m.id },
        h("div", { class: `tg-bubble${m.mentioned && !m.out ? " mentioned" : ""}` },
          named && !m.out && !cont ? h("div", { class: "tg-from", style: `--hue: ${hueOf(m.from)}` }, m.from) : null,
          m.reply_to ? h("button", { type: "button", class: "tg-quote", onclick: () => jumpTo(m.reply_to) },
            h("strong", {}, quoted?.from || "Earlier message"), quoted ? h("span", {}, quoted.text || quoted.media) : null) : null,
          m.media ? h("div", { class: "tg-media" }, icon("box", 13), m.media) : null,
          m.text ? rich(m.text) : null,
          h("time", { class: "tg-time", title: new Date(m.ts * 1000).toLocaleString() }, clock(m.ts))),
        c.can_send ? h("button", { type: "button", class: "tg-reply", title: "Reply", "aria-label": `Reply to ${m.from}`, onclick: () => { replyTo = m; drawReply(); view.querySelector(".tg-composer textarea")?.focus(); } }, icon("undo", 14)) : null));
      last = m;
    }
    return nodes;
  }

  function drawFeed(c, stick) {
    const feed = view.querySelector(".tg-feed");
    if (!feed) return;
    const bottom = stick || feed.scrollHeight - feed.scrollTop - feed.clientHeight < 60;
    const top = feed.scrollTop;
    const older = canOlder ? h("button", { type: "button", class: "tg-older", onclick: () => loadOlder(c) }, "Load earlier messages") : null;
    feed.replaceChildren(...[older, ...bubbles(c)].filter(Boolean));
    if (!messages.length) feed.replaceChildren(blank("No messages yet", c.can_send ? "Say hello." : ""));
    feed.scrollTop = bottom ? feed.scrollHeight : top;
  }

  async function loadOlder(c) {
    const mine = seq;
    const button = view.querySelector(".tg-older");
    button.disabled = true;
    try {
      const r = await ctx.call("load_older", { chat: c.id, before: messages[0].id });
      if (mine !== seq) return;
      const feed = view.querySelector(".tg-feed");
      const fromBottom = feed.scrollHeight - feed.scrollTop;
      canOlder = r.messages.length > 0;
      messages = [...r.messages, ...messages];
      drawFeed(c);
      feed.scrollTop = feed.scrollHeight - fromBottom;
    } catch (e) { ctx.toast(e.message, true); button.disabled = false; }
  }

  function drawReply() {
    const bar = view.querySelector(".tg-replying");
    if (!bar) return;
    bar.replaceChildren(...(replyTo ? [
      h("span", { class: "tg-replying-text" }, h("strong", {}, `Replying to ${replyTo.from}`), h("span", {}, replyTo.text || replyTo.media)),
      h("button", { type: "button", class: "icon-btn", title: "Cancel reply", "aria-label": "Cancel reply", onclick: () => { replyTo = null; drawReply(); } }, icon("x", 14)),
    ] : []));
  }

  function composer(c) {
    if (!c.can_send) return h("div", { class: "tg-readonly" }, icon("lock", 13), c.kind === "channel" ? "Only admins post in this channel." : "You cannot write in this chat.");
    const input = h("textarea", { rows: 1, placeholder: "Message", "aria-label": `Message ${c.name}` });
    const send = h("button", { class: "tg-send", title: "Send", "aria-label": "Send" }, icon("send", 16));
    const grow = () => { input.style.height = "auto"; input.style.height = `${Math.min(input.scrollHeight, 140)}px`; };
    const form = h("form", {
      class: "tg-composer",
      onsubmit: async (e) => {
        e.preventDefault();
        const text = input.value.trim();
        if (!text || send.disabled) return;
        send.disabled = true;
        try {
          await ctx.call(replyTo ? "reply_message" : "send_message", { chat: c.id, text, ...(replyTo ? { message_id: replyTo.id } : {}) });
          drafts.delete(c.id);
          replyTo = null;
          await load();
          refresh();
        } catch (err) { ctx.toast(err.message, true); send.disabled = false; }
      },
    }, h("div", { class: "tg-replying" }), h("div", { class: "tg-compose-row" }, input, send));
    input.value = drafts.get(c.id) || "";
    input.addEventListener("input", () => { drafts.set(c.id, input.value); grow(); });
    input.addEventListener("keydown", (e) => {
      if (e.isComposing) return;
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); }
      if (e.key === "Escape" && replyTo) { e.preventDefault(); e.stopPropagation(); replyTo = null; drawReply(); }
    });
    if (input.value) requestAnimationFrame(grow);
    return form;
  }

  const back = (show, action) => h("button", { type: "button", class: `icon-btn tg-back${show ? " show" : ""}`, title: "Back", "aria-label": "Back", onclick: action }, "←");

  async function load() {
    const mine = ++seq;
    main.classList.toggle("has-detail", !!(chat || query));
    if (query) return showSearch(mine);
    if (!chat) { view.replaceChildren(blank("Your Telegram", "Pick a chat on the left, or search your messages.")); return; }
    view.replaceChildren(ctx.skeleton("div", 6));
    try {
      const r = await ctx.call("read_chat", { chat });
      if (mine !== seq) return;
      const c = current() || { id: r.id, name: r.chat, kind: r.kind, can_send: r.can_send, username: "" };
      messages = r.messages;
      canOlder = messages.length >= 20;
      const about = { private: "Private chat", group: "Group", channel: "Channel", bot: "Bot", saved: "Your notes to yourself" }[c.kind];
      view.replaceChildren(
        h("div", { class: "tg-head" }, back(false, () => select("")), avatar(c),
          h("div", { class: "tg-title" }, h("h3", {}, c.name), h("span", {}, c.username ? `${about} · @${c.username}` : about))),
        h("div", { class: "tg-feed" }),
        composer(c));
      drawReply();
      drawFeed(c, true);
    } catch (e) {
      if (mine === seq) view.replaceChildren(blank("Could not open this chat", e.message, h("button", { type: "button", onclick: () => select("") }, "Back to chats")));
    }
  }

  async function showSearch(mine) {
    const head = h("div", { class: "tg-head" }, back(true, () => { query = ""; typed = ""; search.value = ""; drawList(); load(); }),
      h("div", { class: "tg-title" }, h("h3", {}, `Messages matching “${query}”`)));
    view.replaceChildren(head, ctx.skeleton("div", 4));
    try {
      const found = await ctx.call("search_messages", { query });
      if (mine !== seq) return;
      view.replaceChildren(head, found.length ? h("div", { class: "tg-results" }, ...found.map((m) => h("button", {
        type: "button", class: "tg-result", onclick: () => select(m.chat_id),
      }, h("span", { class: "tg-chat-top" }, h("strong", {}, m.chat), h("time", {}, stamp(m.ts))),
        h("span", { class: "tg-result-text" }, h("span", { class: "tg-you" }, `${m.from}: `), m.text || m.media)))) : blank("No matches", "Try other words."));
    } catch (e) {
      if (mine === seq) view.replaceChildren(head, blank("Search did not work", e.message));
    }
  }

  async function refresh() {
    try {
      chats = await ctx.call("list_chats");
    } catch (e) {
      chats = null;
      seq++;
      root.classList.add("off");
      main.classList.remove("has-detail");
      const missing = /not connected|signed this session out/i.test(e.message);
      view.replaceChildren(blank(missing ? "Connect your Telegram" : "Telegram is not available",
        missing ? "Sign in under Settings → Accounts → Telegram to read and send messages from here." : e.message,
        missing ? h("button", { type: "button", class: "primary", onclick: () => ctx.command("settings.open") }, "Open Settings")
          : h("button", { type: "button", onclick: () => reload() }, "Try again")));
      return false;
    }
    root.classList.remove("off");
    drawList();
    return true;
  }

  async function reload() {
    if (!chats) view.replaceChildren(ctx.skeleton("div", 6));
    if (await refresh()) load();
  }

  // New messages: look again while the panel is on screen, leaving the composer and the scroll position alone.
  async function poll() {
    if (polling || !chats || document.visibilityState !== "visible" || !root.offsetParent) return;
    polling = true;
    try {
      const mine = seq;
      const fresh = await ctx.call("list_chats");
      if (mine !== seq) return;
      chats = fresh;
      drawList();
      const c = current();
      if (!c || query) return;
      const r = await ctx.call("read_chat", { chat: c.id });
      if (mine !== seq) return;
      const first = r.messages[0]?.id ?? Infinity;
      const next = [...messages.filter((m) => m.id < first), ...r.messages];
      if (JSON.stringify(next) !== JSON.stringify(messages)) { messages = next; drawFeed(c); }
    } catch { /* the next look may work; Refresh shows the reason */ } finally { polling = false; }
  }

  const timer = setInterval(poll, POLL_MS);
  ctx.onClose(() => clearInterval(timer));
  ctx.on("server:accounts", reload);
  ctx.on("server:app_data", (m) => { if (m.app === ctx.app) reload(); });
  ctx.on("server:app_fresh", (m) => { if (m.app === ctx.app) reload(); });
  ctx.on("server:undone", load);
  ctx.expose({
    refresh: reload,
    current: () => { const c = current(); return c ? `the Telegram chat ${c.name}` : ""; },
    context: () => { const c = current(); return c ? { label: c.name, detail: `chat=${c.id}` } : null; },
    navigate: (p) => select(p.chat || ""),
  });
  reload();
}
