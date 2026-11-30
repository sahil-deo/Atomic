// Gmail panel: inbox, thread view and compose, for each signed-in Google account.

export function render(el, ctx) {
  const { h, icon, api } = ctx;
  let account = ctx.params.account || ctx.state.account || "";
  let query = ctx.params.query || "in:inbox";
  let open = ctx.params.thread || null;
  let messages = [];
  let page = null;
  let threadData = null;

  const acctSel = h("select", { "aria-label": "Account", onchange: () => { account = acctSel.value; ctx.state.account = account; save(); load(); } });
  const search = h("input", { value: query, "aria-label": "Search mail", style: { flex: "1" } });
  const list = h("ul", { class: "app-list mail-list" });
  const view = h("div", { class: "mail-view" });
  el.append(h("div", { class: "mail" },
    h("form", { class: "app-toolbar", onsubmit: (e) => { e.preventDefault(); query = search.value.trim() || "in:inbox"; save(); load(); } },
      acctSel, search, h("button", { type: "submit" }, "Search"), h("button", { type: "button", class: "primary", onclick: () => compose({}) }, "Compose")),
    h("div", { class: "mail-main" }, list, view)));

  function save() { ctx.setParams({ account, query, thread: open }); }

  async function accounts() {
    try {
      const a = await api.get("/api/accounts");
      const emails = (a.google?.accounts || []).map((x) => x.email);
      acctSel.replaceChildren(...emails.map((e) => h("option", { value: e, selected: e === account }, e)));
      if (!emails.length) {
        list.replaceChildren(h("li", { class: "app-empty" }, "No Google account is signed in. Add one in Settings, Accounts."));
        return false;
      }
      if (!emails.includes(account)) account = emails[0];
      return true;
    } catch (e) { ctx.toast(e.message); return false; }
  }

  async function load(more = false) {
    if (!more && !(await accounts())) return;
    if (!more) { list.replaceChildren(h("li", { class: "app-empty" }, "Loading…")); page = null; messages = []; }
    try {
      const r = await ctx.call("inbox", { query, account, page });
      messages = messages.concat(r.messages);
      page = r.next_page;
    } catch (e) { list.replaceChildren(h("li", { class: "app-empty" }, e.message)); return; }
    drawList();
    if (open && !threadData) show(open);
  }

  function drawList() {
    list.replaceChildren(...messages.map((m) => h("li", { class: `${m.thread_id === open ? "sel" : ""} ${m.unread ? "unread" : ""}`, onclick: () => show(m.thread_id, m) },
      h("div", { style: { flex: "1", minWidth: "0" } },
        h("div", { class: "mail-row" }, h("span", { class: "mail-from" }, m.from.replace(/ <.*>/, "")), h("span", { class: "meta" }, m.date.slice(5, 16))),
        h("div", { class: "mail-subj" }, m.subject), h("div", { class: "meta mail-snip" }, m.snippet)))));
    if (!messages.length) list.append(h("li", { class: "app-empty" }, "No mail here."));
    if (page) list.append(h("li", {}, h("button", { onclick: () => load(true) }, "More")));
  }

  async function show(threadId, msg) {
    open = threadId;
    save();
    drawList();
    view.replaceChildren(h("div", { class: "app-empty" }, "Loading…"));
    try {
      threadData = await ctx.call("thread", { id: threadId, account });
    } catch (e) { view.replaceChildren(h("div", { class: "app-empty" }, e.message)); return; }
    const last = threadData.messages[threadData.messages.length - 1];
    view.replaceChildren(
      h("div", { class: "app-toolbar" }, h("strong", { style: { flex: "1" } }, last?.subject || ""),
        h("button", { onclick: () => compose({ reply_to: last.id, to: last.from, subject: last.subject.startsWith("Re:") ? last.subject : `Re: ${last.subject}` }) }, "Reply"),
        h("button", { onclick: async () => { try { await ctx.call("archive_mail", { id: last.id, account }); ctx.toast("Archived."); open = null; view.replaceChildren(); load(); } catch (e) { ctx.toast(e.message); } } }, "Archive")),
      ...threadData.messages.map((m) => h("article", { class: "mail-msg" },
        h("div", { class: "mail-row" }, h("strong", {}, m.from), h("span", { class: "meta" }, m.date)),
        h("div", { class: "meta" }, `to ${m.to}`), h("pre", { class: "mail-body" }, m.body))));
    if (msg?.unread) ctx.call("mark_read", { id: msg.id, account }).then(() => { msg.unread = false; drawList(); }).catch(() => {});
  }

  function compose({ to = "", subject = "", reply_to = null }) {
    const toI = h("input", { value: to, placeholder: "To" });
    const subjI = h("input", { value: subject, placeholder: "Subject" });
    const body = h("textarea", { rows: 12, placeholder: "Message" });
    view.replaceChildren(h("form", { class: "mail-compose", onsubmit: async (e) => {
      e.preventDefault();
      try {
        await ctx.call("send_mail", { to: toI.value, subject: subjI.value, body: body.value, reply_to, account });
        ctx.toast("Sent.");
        view.replaceChildren();
      } catch (err) { ctx.toast(err.message); }
    } }, h("div", { class: "meta" }, `From ${account}`), toI, subjI, body,
      h("div", { class: "row" }, h("button", { class: "primary", type: "submit" }, "Send"), h("button", { type: "button", onclick: () => view.replaceChildren() }, "Discard"))));
    (to ? body : toI).focus();
  }

  ctx.expose({
    current: () => {
      const m = threadData?.messages?.[threadData.messages.length - 1];
      return m ? `the email "${m.subject}" from ${m.from} (message id ${m.id}${account ? `, account ${account}` : ""})` : "";
    },
    navigate: (p) => { if (p.thread && p.thread !== open) show(p.thread); },
  });
  ctx.on("server:accounts", () => load());
  load();
}
