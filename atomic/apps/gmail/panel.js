// Gmail panel: combined inbox across toggled Google accounts, polished thread reading pane and compose.

const PALETTE = ["#4f83f1", "#10b981", "#f59e0b", "#ec4899", "#8b5cf6", "#06b6d4"];
const HTML_BASE = "<style>html,body{margin:0;padding:14px 18px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;font-size:14px;line-height:1.55;color:#1f2328;word-wrap:break-word;overflow-x:auto}img,table{max-width:100%;height:auto}pre{white-space:pre-wrap;font-family:inherit}a{color:#2563eb}</style><base target=\"_blank\">";

// Every link opens in a new tab: one left to load inside the message frame shows nothing.
function openLinksOutside(html) {
  const doc = new DOMParser().parseFromString(html, "text/html");   // parsing runs no scripts
  for (const a of doc.querySelectorAll("a[href], area[href]")) {
    if (a.getAttribute("href").startsWith("#")) continue;
    a.setAttribute("target", "_blank");
    a.setAttribute("rel", "noopener noreferrer");
  }
  return doc.documentElement.outerHTML;
}

function decodeEntities(s) {
  return String(s || "")
    .replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(Number(n)))
    .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&(quot|apos|amp|lt|gt|nbsp);/g, (_, k) => ({ quot: "\"", apos: "'", amp: "&", lt: "<", gt: ">", nbsp: " " })[k]);
}

export function render(el, ctx) {
  const { h, api, icon } = ctx;
  let allAccounts = [];
  let selectedAccounts = Array.isArray(ctx.params.accounts) ? [...ctx.params.accounts]
    : Array.isArray(ctx.state.accounts) ? [...ctx.state.accounts]
      : (ctx.params.account ? [ctx.params.account] : ctx.state.account ? [ctx.state.account] : null);
  let query = ctx.params.query || "in:inbox";
  let open = ctx.params.thread || null;
  let openAccount = ctx.params.account || "";
  let messages = [];
  let page = null;
  let threadData = null;

  const MAILBOXES = [
    ["in:inbox", "Inbox"],
    ["in:sent", "Sent"],
    ["in:drafts", "Drafts"],
    ["is:starred", "Starred"],
    ["in:spam", "Spam"],
  ];

  // The inbox is the default, so the box stays empty for it.
  function shownQuery(q) { return q === "in:inbox" ? "" : q; }

  const search = h("input", { class: "mail-search", value: shownQuery(query), placeholder: "Search mail", title: "Gmail search, e.g. from:sam is:unread", "aria-label": "Search mail" });
  const mailboxBtns = MAILBOXES.map(([q, label]) =>
    h("button", {
      type: "button",
      class: "mail-filter-btn",
      title: `Show ${label}`,
      onclick: () => {
        const unread = /\bis:unread\b/i.test(query);
        query = unread && !["in:sent", "in:drafts"].includes(q) ? `${q} is:unread` : q;
        search.value = shownQuery(query);
        syncFilters();
        save();
        load();
      },
    }, label),
  );
  const unreadBtn = h("button", {
    type: "button",
    class: "mail-filter-btn",
    title: "Toggle unread filter",
    onclick: () => {
      if (/\bis:unread\b/i.test(query)) {
        query = query.replace(/\s*\bis:unread\b/gi, "").trim() || "in:inbox";
      } else {
        query = `${query.trim() || "in:inbox"} is:unread`;
      }
      search.value = shownQuery(query);
      syncFilters();
      save();
      load();
    },
  }, "Unread");
  const acctBtn = h("button", { type: "button", class: "icon-btn mail-acct-btn", title: "Gmail account settings", "aria-label": "Gmail account settings", onclick: () => openAccountSettings() }, icon("gear", 14));
  const list = h("ul", { class: "app-list mail-list" });
  const view = h("div", { class: "mail-view" });
  const mainBox = h("div", { class: "mail-main" }, list, view);
  ctx.collapsible(mainBox);
  const resumeBtn = h("button", { type: "button", class: "ghost mail-resume", hidden: true, onclick: () => showDraft() }, "Resume draft");
  el.append(h("div", { class: "mail" },
    h("form", { class: "app-toolbar mail-toolbar", onsubmit: (e) => { e.preventDefault(); query = search.value.trim() || "in:inbox"; syncFilters(); save(); load(); } },
      search,
      h("button", { type: "submit" }, "Search"),
      ...mailboxBtns,
      unreadBtn,
      acctBtn,
      h("button", { type: "button", class: "primary", onclick: () => compose({}) }, "+ Compose"), resumeBtn),
    mainBox));

  function syncFilters() {
    const base = query.replace(/\s*\bis:unread\b/gi, "").trim().toLowerCase();
    MAILBOXES.forEach(([q], idx) => mailboxBtns[idx].classList.toggle("active", base === q));
    unreadBtn.classList.toggle("active", /\bis:unread\b/i.test(query));
  }
  syncFilters();

  const colorOf = (email) => {
    const idx = allAccounts.indexOf(email);
    return PALETTE[(idx >= 0 ? idx : 0) % PALETTE.length];
  };

  function parseSender(raw) {
    const s = String(raw || "").trim();
    const m = s.match(/^"?([^"<]+?)"?\s*<([^>]+)>$/);
    if (m) return { name: m[1].trim(), email: m[2].trim() };
    return { name: s.replace(/^<|>$/g, ""), email: "" };
  }

  const isDraft = (m) => !!m?.labels?.includes("DRAFT");

  function avatarColor(seed) {
    let hsh = 0;
    for (let i = 0; i < seed.length; i++) hsh = (hsh * 31 + seed.charCodeAt(i)) >>> 0;
    return PALETTE[hsh % PALETTE.length];
  }

  function fmtDate(raw, ts, { short = false } = {}) {
    const d = ts ? new Date(ts) : new Date(raw || "");
    if (Number.isNaN(d.getTime())) return String(raw || "").slice(5, 16);
    const now = new Date();
    const sameDay = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
    if (short) {
      if (sameDay) return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });
      const opts = d.getFullYear() === now.getFullYear() ? { month: "short", day: "numeric" } : { month: "short", day: "numeric", year: "2-digit" };
      return d.toLocaleDateString(undefined, opts);
    }
    return d.toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
  }

  // Swap the reading pane's content. A formatted draft is edited in a frame, which loses its text when removed.
  function setView(...nodes) {
    if (draft?.form.isConnected) {
      draft.keep();
      resumeBtn.hidden = !draft.dirty();
    }
    view.replaceChildren(...nodes.filter(Boolean));
  }

  function backToList() {
    open = null;
    threadData = null;
    save();
    drawList();
    drawViewEmpty();
  }

  function drawViewEmpty() {
    mainBox.classList.remove("has-detail");
    const count = (selectedAccounts || []).length;
    setView(h("div", { class: "mail-empty-pane" },
      h("div", { class: "mail-empty-title" }, "Select an email to read"),
      count ? h("div", { class: "meta" }, `Showing ${count === 1 ? selectedAccounts[0] : `${count} combined accounts`}`) : null));
  }

  function save() {
    ctx.setParams({ account: openAccount || selectedAccounts?.[0] || "", accounts: selectedAccounts || [], query, thread: open });
  }

  function syncAccounts(emails, prefAccounts = null) {
    allAccounts = emails;
    if (!emails.length) {
      selectedAccounts = [];
      acctBtn.hidden = true;
      return false;
    }
    acctBtn.hidden = false;
    const saved = Array.isArray(prefAccounts) ? prefAccounts : null;
    const known = Array.isArray(ctx.state.knownAccounts) ? ctx.state.knownAccounts : null;
    if (saved) {
      const keep = new Set(saved.filter((e) => emails.includes(e)));
      selectedAccounts = emails.filter((e) => keep.has(e));
      if (!selectedAccounts.length) selectedAccounts = [emails[0]];
    } else if (!Array.isArray(selectedAccounts)) {
      selectedAccounts = [...emails];
    } else {
      const keep = new Set(selectedAccounts.filter((e) => emails.includes(e)));
      if (known) for (const e of emails) if (!known.includes(e)) keep.add(e);
      selectedAccounts = emails.filter((e) => keep.has(e));
      if (!selectedAccounts.length) selectedAccounts = [emails[0]];
    }
    ctx.state.accounts = [...selectedAccounts];
    ctx.state.knownAccounts = [...emails];
    acctBtn.title = `Gmail account settings (${selectedAccounts.length}/${allAccounts.length} active)`;
    return true;
  }

  let modalSync = null;

  async function toggleAccount(email) {
    const cur = new Set(selectedAccounts || []);
    if (cur.has(email)) {
      if (cur.size <= 1) { ctx.toast("Keep at least one account active."); return; }
      cur.delete(email);
    } else {
      cur.add(email);
    }
    selectedAccounts = allAccounts.filter((e) => cur.has(e));
    ctx.state.accounts = [...selectedAccounts];
    acctBtn.title = `Gmail account settings (${selectedAccounts.length}/${allAccounts.length} active)`;
    modalSync?.();
    save();
    await api.put("/api/prefs", { app_accounts: { gmail: selectedAccounts } }).catch((e) => ctx.toast(e.message, true));
    load();
  }

  function openAccountSettings() {
    if (!allAccounts.length) return ctx.toast("No Google account is signed in. Add one in Settings, Accounts.");
    let overlay = null;
    const rowsBox = h("div", { class: "acct-settings-list" });
    const drawRows = () => {
      rowsBox.replaceChildren(...allAccounts.map((email) => {
        const on = (selectedAccounts || []).includes(email);
        return h("div", { class: "acct-setting-row" },
          h("span", { class: "acct-dot", style: { "--acct-color": colorOf(email) } }),
          h("span", { class: "acct-setting-email" }, email),
          h("button", {
            type: "button",
            role: "switch",
            class: `acct-switch${on ? " active" : ""}`,
            "aria-checked": on ? "true" : "false",
            "data-account": email,
            onclick: () => toggleAccount(email),
          }, h("span", { class: "acct-switch-knob" })));
      }));
    };
    modalSync = drawRows;
    drawRows();
    const close = () => { modalSync = null; overlay?.remove(); };
    const box = h("div", { class: "app-acct-modal" },
      h("div", { class: "app-acct-head" },
        h("strong", {}, "Gmail account settings"),
        h("button", { type: "button", class: "icon-btn", title: "Close", onclick: close }, icon("x", 14))),
      h("p", { class: "help" }, "Choose which signed-in Google accounts are included in your combined inbox."),
      rowsBox,
      h("div", { class: "app-acct-foot" },
        h("button", { type: "button", class: "ghost", onclick: () => { close(); ctx.command("settings.open"); } }, "Google accounts…"),
        h("span", { class: "grow" }),
        h("button", { type: "button", class: "primary", onclick: close }, "Done")));
    box.tabIndex = -1;
    box.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); } });
    overlay = h("div", { class: "bar-overlay", onpointerdown: (e) => { if (e.target === overlay) close(); } }, box);
    document.body.append(overlay);
    box.focus();
  }

  function fmtSize(n) {
    if (!n) return "";
    if (n < 1024) return `${n} B`;
    if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / 1048576).toFixed(1)} MB`;
  }

  async function downloadAtt(messageId, att, msgAccount) {
    try {
      const r = await ctx.call("get_attachment", { message_id: messageId, attachment_id: att.id, account: msgAccount });
      const bin = atob(r.base64);
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const url = URL.createObjectURL(new Blob([bytes], { type: r.mime_type || "application/octet-stream" }));
      const a = h("a", { href: url, download: r.filename });
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { ctx.toast(e.message, true); }
  }

  async function accounts() {
    try {
      const [a, p] = await Promise.all([api.get("/api/accounts"), api.get("/api/prefs").catch(() => null)]);
      const emails = (a.google?.accounts || []).map((x) => x.email);
      if (!syncAccounts(emails, p?.app_accounts?.gmail)) {
        list.replaceChildren(h("li", { class: "app-empty app-empty-action" },
          ctx.icon("mail", 28),
          h("div", {}, "No Google account is signed in. Add one in Settings, Accounts."),
          h("button", { type: "button", class: "primary", onclick: () => ctx.command("settings.open") }, "Open Settings")));
        setView();
        return false;
      }
      return true;
    } catch (e) { ctx.toast(e.message, true); return false; }
  }

  async function load(more = false) {
    if (!more && !(await accounts())) return;
    if (!more) {
      list.replaceChildren(ctx.skeleton("li", 7));
      page = null;
      messages = [];
      if (open && !threadData) show(open, null, { redraw: false });
      else if (!open) drawViewEmpty();
    }
    try {
      const args = { query, accounts: selectedAccounts };
      if (page) args.page = page;
      const r = await ctx.call("inbox", args);
      const seen = new Set(messages.map((m) => `${m.account || ""}:${m.id}`));
      for (const m of r.messages || []) {
        const k = `${m.account || ""}:${m.id}`;
        if (!seen.has(k)) { seen.add(k); messages.push(m); }
      }
      messages.sort((a, b) => (b.ts || 0) - (a.ts || 0));
      page = r.next_page || null;
      if (r.errors?.length) ctx.toast(r.errors.map((e) => `${e.account}: ${e.error}`).join("; "));
    } catch (e) { list.replaceChildren(h("li", { class: "app-empty" }, e.message)); return; }
    drawList();
  }

  function acctPill(email, label = email?.split("@")[0]) {
    if (!email || allAccounts.length <= 1) return null;
    return h("span", { class: "acct-pill", title: email },
      h("span", { class: "acct-dot", style: { "--acct-color": colorOf(email) } }), h("span", { class: "acct-label" }, label));
  }

  function drawList() {
    const multi = allAccounts.length > 1;
    list.replaceChildren(...messages.map((m) => {
      const who = parseSender(isDraft(m) ? m.to : m.from);
      const name = isDraft(m) ? (m.to ? `To: ${who.name || m.to}` : "No recipient") : who.name || m.from;
      return h("li", {
        class: `mail-item${m.thread_id === open && (!multi || !openAccount || m.account === openAccount) ? " sel" : ""}${m.unread ? " unread" : ""}`,
        onclick: () => show(m.thread_id, m),
      },
      h("span", { class: `mail-unread-dot${m.unread ? " on" : ""}`, "aria-hidden": "true" }),
      h("div", { class: "mail-item-body" },
        h("div", { class: "mail-row" },
          h("span", { class: "mail-from" }, name),
          h("span", { class: "mail-row-end" }, acctPill(m.account), h("span", { class: "meta mail-date" }, fmtDate(m.date, m.ts, { short: true })),
            m.unread ? h("button", {
              type: "button", class: "ghost mail-markread", title: "Mark as read", "aria-label": "Mark as read",
              onclick: async (e) => {
                e.stopPropagation();
                try { await ctx.call("mark_read", { id: m.id, account: m.account }); m.unread = false; drawList(); }
                catch (err) { ctx.toast(err.message, true); }
              },
            }, ctx.icon("check", 14)) : null)),
        h("div", { class: "mail-subj" }, decodeEntities(m.subject)),
        h("div", { class: "meta mail-snip" }, decodeEntities(m.snippet))));
    }));
    if (!messages.length) list.append(h("li", { class: "app-empty" }, /\bin:drafts?\b/i.test(query) ? "No drafts." : "No mail here."));
    if (page) list.append(h("li", { class: "mail-more-row" }, h("button", { class: "ghost mail-more-btn", onclick: () => load(true) }, "Load more")));
  }

  // Plain text with its web addresses as links.
  const linkify = (text) => String(text || "").split(/(https?:\/\/[^\s<>"]*[^\s<>".,;:!?)\]'])/).map((part, i) =>
    (i % 2 ? h("a", { href: part, target: "_blank", rel: "noopener noreferrer" }, part) : part));

  function estimateHtmlHeight(m) {
    const wrapped = (m.body || "").split("\n").reduce((n, l) => n + Math.max(1, Math.ceil(l.length / 72)), 0);
    const hasMedia = /<(img|table)\b/i.test(m.body_html || "") ? 140 : 0;
    return Math.min(540, Math.max(180, wrapped * 22 + 72 + hasMedia));
  }

  function messageEl(m, msgAccount, { single = false, multiThread = false } = {}) {
    let showHtml = !!m.body_html;
    let collapsed = false;
    const who = parseSender(m.from);
    const initial = (who.name || who.email || "?").charAt(0).toUpperCase();
    const bodyBox = h("div", { class: "mail-msg-body" });
    const renderBody = () => {
      if (showHtml && m.body_html) {
        const style = single ? undefined : { minHeight: `${estimateHtmlHeight(m)}px` };
        bodyBox.replaceChildren(h("iframe", { class: "mail-html", // Links may open a tab; scripts and access to this page stay blocked.
          sandbox: "allow-popups allow-popups-to-escape-sandbox", srcdoc: openLinksOutside(`${HTML_BASE}${m.body_html}`), style }));
      } else {
        bodyBox.replaceChildren(h("pre", { class: "mail-body" }, ...linkify(m.body)));
      }
    };
    renderBody();
    const toggleBtn = m.body_html ? h("button", {
      type: "button",
      class: "ghost mail-mode-btn",
      onclick: (e) => {
        e.stopPropagation();
        showHtml = !showHtml;
        toggleBtn.textContent = showHtml ? "Plain text" : "HTML";
        renderBody();
      },
    }, "Plain text") : null;
    const sendBtn = isDraft(m) ? h("button", {
      type: "button",
      class: "primary mail-send-draft",
      onclick: (e) => { e.stopPropagation(); sendSaved(m, msgAccount, sendBtn); },
    }, "Send") : null;
    const editBtn = isDraft(m) ? h("button", {
      type: "button",
      class: "mail-edit-draft",
      onclick: (e) => { e.stopPropagation(); compose({ saved: m, account: msgAccount }); },
    }, "Edit") : null;
    const deleteBtn = isDraft(m) ? h("button", {
      type: "button",
      class: "mail-delete-draft",
      onclick: (e) => { e.stopPropagation(); deleteSaved(m, msgAccount, deleteBtn); },
    }, "Delete") : null;
    const atts = m.attachments?.length
      ? h("div", { class: "mail-atts" }, ...m.attachments.map((att) =>
          h("button", { type: "button", class: "mail-att", onclick: () => downloadAtt(m.id, att, msgAccount) },
            `${att.filename}${att.size ? ` (${fmtSize(att.size)})` : ""}`)))
      : null;

    const card = h("article", { class: `mail-msg${single ? " single" : ""}` },
      h("header", {
        class: `mail-msg-head${multiThread ? " collapsible" : ""}`,
        onclick: multiThread ? () => {
          collapsed = !collapsed;
          card.classList.toggle("collapsed", collapsed);
        } : null,
      },
      h("span", { class: "mail-avatar", style: { background: avatarColor(who.email || who.name) } }, initial),
      h("div", { class: "mail-msg-meta" },
        h("div", { class: "mail-msg-top" },
          h("span", { class: "mail-msg-sender" }, h("strong", {}, who.name), who.email ? h("span", { class: "meta mail-addr" }, ` <${who.email}>`) : null,
            isDraft(m) ? h("span", { class: "badge wait" }, "Draft") : null),
          h("span", { class: "mail-msg-right" },
            h("span", { class: "meta mail-date" }, fmtDate(m.date, m.ts)),
            toggleBtn, deleteBtn, editBtn, sendBtn)),
        h("div", { class: "meta mail-rcpt" }, `To: ${m.to || "no recipient"}${m.cc ? ` · Cc: ${m.cc}` : ""}`))),
      bodyBox,
      atts);
    return card;
  }

  // Send a draft saved in Gmail, as it is.
  async function sendSaved(m, account, btn) {
    if (!m.to) return ctx.toast("This draft has no recipient yet. Edit it to add one.", true);
    if (!await ctx.uiConfirm({ title: "Send this draft?", message: `“${m.subject}” goes to ${m.to}${m.cc ? `, ${m.cc}` : ""}.`, confirmLabel: "Send" })) return;
    btn.disabled = true;
    try {
      await ctx.call("send_draft", { draft: m.id, account });
      ctx.toast("Sent.");
      backToList();
      load();
    } catch (e) { btn.disabled = false; ctx.toast(e.message, true); }
  }

  async function deleteSaved(m, account, btn) {
    if (!await ctx.uiConfirm({ title: "Delete this draft?", message: `“${m.subject}” is deleted from Gmail.`, confirmLabel: "Delete", danger: true })) return;
    btn.disabled = true;
    try {
      await ctx.call("delete_draft", { id: m.id, subject: m.subject, account });
      if (draft?.key === m.id) dropDraft();
      ctx.toast("Draft deleted.");
      if (threadData?.messages?.some((x) => !isDraft(x))) show(open, { account });   // the conversation it was a reply in
      else backToList();
      load();
    } catch (e) { btn.disabled = false; ctx.toast(e.message, true); }
  }

  async function show(threadId, msg, { redraw = true } = {}) {
    open = threadId;
    openAccount = msg?.account || openAccount || selectedAccounts?.[0] || allAccounts[0] || "";
    mainBox.classList.add("has-detail");
    save();
    if (redraw) drawList();
    setView(ctx.skeleton("div", 4));
    try {
      threadData = await ctx.call("thread", { id: threadId, account: openAccount });
    } catch (e) { setView(h("div", { class: "app-empty" }, e.message)); return; }
    const msgs = threadData.messages || [];
    const last = msgs.filter((m) => !isDraft(m)).pop();   // what Reply and Archive act on: never an unsent draft
    const single = msgs.length === 1;
    const replyArgs = last ? { reply_to: last.id, to: last.from, subject: last.subject.startsWith("Re:") ? last.subject : `Re: ${last.subject}`, account: openAccount } : {};
    const head = h("div", { class: "app-toolbar mail-view-head" },
      h("button", { type: "button", class: "pane-back-btn", title: "Back", "aria-label": "Back", onclick: backToList }, "←"),
      h("strong", { class: "mail-view-subject" }, (last || msgs[0])?.subject || "(no subject)"),
      msgs.length > 1 ? h("span", { class: "badge" }, `${msgs.length} messages`) : null,
      acctPill(openAccount, openAccount),
      last ? h("button", { type: "button", class: "primary", onclick: () => compose(replyArgs) }, "Reply") : null,
      h("button", { type: "button", title: "Reference this email in chat", onclick: () => ctx.reference?.() }, "Ask AI"),
      last && h("button", { type: "button", onclick: async () => { try { await ctx.call("archive_mail", { id: last.id, account: openAccount }); ctx.toast("Archived."); open = null; threadData = null; setView(); load(); } catch (e) { ctx.toast(e.message, true); } } }, "Archive"),
      h("button", { type: "button", class: "icon-btn", title: "Close email", "aria-label": "Close email", onclick: backToList }, icon("x", 14)));
    const bodyWrap = h("div", { class: `mail-thread${single ? " single" : ""}` },
      ...msgs.map((m) => messageEl(m, openAccount, { single, multiThread: msgs.length > 1 })),
      !single && last ? h("div", { class: "mail-thread-foot" },
        h("button", { type: "button", class: "primary", onclick: () => compose(replyArgs) }, "Reply to thread")) : null);
    setView(head, bodyWrap);
    view.scrollTop = 0;
    if (msg?.unread) ctx.call("mark_read", { id: msg.id, account: openAccount }).then(() => { msg.unread = false; drawList(); }).catch(() => {});
  }

  // The unsent message: kept while other mail is read, until it is sent or discarded.
  let draft = null;     // {form, key, keep(), dirty(), focus()}; key is the message it replies to or the saved draft it edits

  function showDraft() {
    mainBox.classList.add("has-detail");
    if (!draft.form.isConnected) setView(draft.form);
    resumeBtn.hidden = true;   // it is for coming back
    draft.focus();
  }

  function dropDraft() {
    draft = null;
    resumeBtn.hidden = true;
  }

  // A formatted message as an editable page. The frame runs no scripts; same-origin only lets this panel read the text back.
  function richEditor(source) {
    const doc = new DOMParser().parseFromString(source, "text/html");
    const styles = doc.head.innerHTML;
    let html = doc.body.innerHTML;
    let base = html;   // the text as last saved
    const frame = h("iframe", { class: "mail-html mail-compose-html", title: "Message", sandbox: "allow-same-origin" });
    const read = () => { const b = frame.contentDocument?.body; if (b?.isContentEditable) html = b.innerHTML; };
    frame.addEventListener("load", () => {   // also after the frame was moved, which reloads it
      const d = frame.contentDocument;
      const same = html === base;
      d.body.innerHTML = html;
      html = d.body.innerHTML;
      if (same) base = html;
      d.body.contentEditable = "true";
      d.addEventListener("input", read);
    });
    frame.srcdoc = `${HTML_BASE}${styles}<body></body>`;
    return { el: frame, read, get value() { return styles + html; }, changed: () => html !== base, saved: () => { base = html; }, focus: () => frame.contentDocument?.body?.focus() };
  }

  // A new message, a reply, or (with `saved`) a draft from Gmail being edited.
  async function compose({ to = "", subject = "", reply_to = null, saved = null, account: initialAccount = "" }) {
    if (saved) { to = saved.to; subject = saved.subject === "(no subject)" ? "" : saved.subject; }
    const key = saved?.id || reply_to;
    draft?.keep();
    if (draft?.dirty()) {
      if ((!to && !key) || key === draft.key) return showDraft();
      const ok = await ctx.uiConfirm({ title: "Discard the unsent draft?", message: "Starting this message throws away the one you have not sent.", confirmLabel: "Discard", danger: true });
      if (!ok) return showDraft();
    }
    mainBox.classList.add("has-detail");
    let fromAccount = initialAccount || selectedAccounts?.[0] || allAccounts[0] || "";
    const toI = h("input", { value: to, placeholder: "To" });
    const ccI = h("input", { value: saved?.cc || "", placeholder: "Cc (optional)" });
    const subjI = h("input", { value: subject, placeholder: "Subject" });
    let isHtml = false;
    const body = h("textarea", { class: "mail-compose-body", rows: 12, placeholder: "Write your message…" });
    const rich = saved?.body_html ? richEditor(saved.body_html) : null;
    if (saved && !rich) body.value = saved.body;
    const htmlBtn = h("button", { type: "button", class: "ghost", onclick: () => {
      isHtml = !isHtml;
      htmlBtn.classList.toggle("primary", isHtml);
      htmlBtn.textContent = isHtml ? "HTML mode" : "Plain text";
      body.placeholder = isHtml ? "<p>HTML message…</p>" : "Write your message…";
    } }, "Plain text");
    const attached = [];
    let kept = [...(saved?.attachments || [])];   // already in the saved draft
    let removed = [];
    const attChips = h("div", { class: "mail-atts" });
    const drawAtts = () => {
      const chip = (a, remove) => h("span", { class: "badge" }, `${a.filename} `,
        h("button", { type: "button", class: "icon-btn", title: `Remove ${a.filename}`, "aria-label": `Remove ${a.filename}`, onclick: () => { remove(); drawAtts(); } }, "×"));
      attChips.replaceChildren(
        ...kept.map((a) => chip(a, () => { kept = kept.filter((x) => x !== a); removed.push({ filename: a.filename, size: a.size }); })),
        ...attached.map((a, idx) => chip(a, () => attached.splice(idx, 1))));
    };
    drawAtts();
    const fileInput = h("input", { type: "file", multiple: true, onchange: async () => {
      for (const f of fileInput.files) {
        const buf = await f.arrayBuffer();
        const bytes = new Uint8Array(buf);
        let bin = "";
        for (let i = 0; i < bytes.length; i += 8192) bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
        attached.push({ filename: f.name, mime_type: f.type || "application/octet-stream", data_b64: btoa(bin) });
      }
      fileInput.value = "";
      drawAtts();
    } });
    const fromOpts = selectedAccounts?.length ? selectedAccounts : allAccounts;
    const fromCtrl = !reply_to && !saved && allAccounts.length > 1
      ? ctx.uiSelect({
          ariaLabel: "From account",
          options: fromOpts.map((em) => ({ value: em, label: em })),
          value: fromAccount,
          onchange: ({ value }) => { fromAccount = value; },
        })
      : (acctPill(fromAccount, fromAccount) || h("span", { class: "meta" }, fromAccount));
    let savedId = saved?.id;   // changes with every save
    let busy = false;
    async function saveChanges() {
      if (!me.dirty()) return;
      const text = rich ? rich.value : body.value;
      const same = rich ? !rich.changed() : body.value === savedText && !isHtml;
      const r = await ctx.call("save_draft", { id: savedId, to: toI.value, cc: ccI.value, subject: subjI.value, account: fromAccount,
        body: same || rich || isHtml ? null : text, html: same || !(rich || isHtml) ? null : text, remove: removed, attachments: attached });
      savedId = me.key = r.id;
      toI.value = r.to;
      ccI.value = r.cc;
      savedText = body.value;
      rich?.saved();
      kept.push(...attached.splice(0).map((a) => ({ filename: a.filename, size: atob(a.data_b64).length })));
      removed = [];
      drawAtts();
      initial = snapshot();
    }
    // A message or reply that is not in Gmail yet, finished or not.
    async function saveNew() {
      if (busy) return;
      if (!me.dirty()) return ctx.toast("There is nothing to save yet.");
      busy = true;
      try {
        const r = await ctx.call("save_draft", { reply_to, to: toI.value, cc: ccI.value, subject: subjI.value, account: fromAccount,
          body: isHtml ? null : body.value, html: isHtml ? body.value : null, attachments: attached });
        ctx.toast("Saved to Drafts.");
        const shown = form.isConnected;
        if (draft?.form === form) dropDraft();
        if (shown && reply_to) show(r.thread_id, { account: fromAccount });
        else if (shown) backToList();
        load();
      } catch (err) { ctx.toast(err.message, true); } finally { busy = false; }
    }
    async function finishSaved(send) {
      if (busy) return;
      if (send && !toI.value.trim()) return ctx.toast("Say who to send it to.", true);
      busy = true;
      rich?.read();
      try {
        await saveChanges();
        if (send) await ctx.call("send_draft", { draft: savedId, account: fromAccount });
        ctx.toast(send ? "Sent." : "Draft saved.");
        const shown = form.isConnected;
        if (draft?.form === form) dropDraft();
        if (shown && send) backToList();
        else if (shown) show(saved.thread_id, { account: fromAccount });
        load();
      } catch (err) { ctx.toast(err.message, true); } finally { busy = false; }
    }
    const form = h("form", { class: "mail-compose", onsubmit: async (e) => {
      e.preventDefault();
      if (saved) return finishSaved(true);
      if (busy) return;
      busy = true;
      try {
        const payload = { to: toI.value, cc: ccI.value, subject: subjI.value, reply_to, account: fromAccount,
          body: isHtml ? "" : body.value, html: isHtml ? body.value : "" };
        if (attached.length) await ctx.call("send_panel_mail", { ...payload, attachments: attached });
        else await ctx.call("send_mail", payload);
        ctx.toast("Sent.");
        if (draft?.form === form) dropDraft();
        if (form.isConnected) drawViewEmpty();
      } catch (err) { ctx.toast(err.message, true); } finally { busy = false; }
    } },
    h("div", { class: "mail-compose-head" },
      h("button", { type: "button", class: "pane-back-btn", onclick: () => { if (open && threadData) show(open, { account: openAccount }); else backToList(); } }, "←"),
      h("strong", {}, saved ? "Edit draft" : reply_to ? "Reply" : "New message"),
      h("span", { class: "meta" }, "From "), fromCtrl,
      h("span", { class: "grow" }),
      rich ? null : htmlBtn),
    toI, ccI, subjI, rich ? rich.el : body,
    h("div", { class: "row" }, h("label", { class: "meta" }, "Attach ", fileInput)),
    attChips,
    h("div", { class: "row" }, h("button", { class: "primary", type: "submit" }, "Send"),
      h("button", { type: "button", class: "mail-save-draft", onclick: () => (saved ? finishSaved(false) : saveNew()) }, saved ? "Save" : "Save draft"),
      h("button", { type: "button", onclick: async () => {
      draft.keep();
      if (draft.dirty() && !await ctx.uiConfirm({ title: saved ? "Discard your changes?" : "Discard this message?", confirmLabel: "Discard", danger: true })) return;
      dropDraft();
      if (open && threadData) show(open, { account: openAccount }); else drawViewEmpty();
    } }, saved ? "Cancel" : "Discard")));
    let savedText = body.value;
    const snapshot = () => JSON.stringify([toI.value, ccI.value, subjI.value, rich ? rich.changed() : body.value, isHtml && !!saved, attached.length, removed.length]);
    let initial = snapshot();
    const me = draft = { form, key, keep: () => rich?.read(), dirty: () => snapshot() !== initial, focus: () => (toI.value ? rich || body : toI).focus() };
    showDraft();
  }

  ctx.expose({
    refresh: () => load(),
    current: () => {
      const m = threadData?.messages?.[threadData.messages.length - 1];
      return m ? `the ${isDraft(m) ? `email draft "${m.subject}" to ${m.to || "nobody yet"}` : `email "${m.subject}" from ${m.from}`} (message id ${m.id}${openAccount ? `, account ${openAccount}` : ""})` : "";
    },
    context: () => {
      const m = threadData?.messages?.[threadData.messages.length - 1];
      if (!m) return { label: query || "Inbox", detail: `query=${query}` };
      return { label: m.subject || "(no subject)", detail: `thread_id=${open || ""}, message_id=${m.id}, from=${m.from}${openAccount ? `, account=${openAccount}` : ""}` };
    },
    navigate: (p) => {
      if (p.thread && (p.thread !== open || !view.querySelector(".mail-thread"))) show(p.thread, { account: p.account || openAccount });
    },
  });
  function applyAppAccounts(prefList) {
    if (!Array.isArray(prefList) || !allAccounts.length) return;
    const prevKey = (selectedAccounts || []).join(",");
    syncAccounts(allAccounts, prefList);
    if ((selectedAccounts || []).join(",") !== prevKey) {
      modalSync?.();
      save();
      load();
    }
  }

  ctx.on("server:accounts", () => load());
  ctx.on("server:undone", () => {
    if (open && !draft?.form.isConnected) show(open, { account: openAccount }, { redraw: false });
    load();
  });
  ctx.on("server:app_fresh", (m) => { if (m.app === ctx.app && m.tool === "inbox") load(); });   // a newer answer than the one shown
  ctx.on("server:prefs", (m) => applyAppAccounts(m?.prefs?.app_accounts?.gmail));
  ctx.on("prefs-changed", () => api.get("/api/prefs").then((p) => applyAppAccounts(p?.app_accounts?.gmail)).catch(() => {}));
  load();
}
