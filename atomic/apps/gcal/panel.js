// Calendar panel: Day, Week, Month, and Agenda views with combined multi-account toggles and modal event CRUD.

const PALETTE = ["#3b6fd4", "#2a8f6c", "#c27c2c", "#b84a6a", "#6e5bc2", "#2b8296"];
const HOUR_PX = 48;

export function render(el, ctx) {
  const { h, api, icon } = ctx;
  let allAccounts = [];
  let selectedAccounts = Array.isArray(ctx.params.accounts) ? [...ctx.params.accounts]
    : Array.isArray(ctx.state.accounts) ? [...ctx.state.accounts]
      : (ctx.params.account ? [ctx.params.account] : ctx.state.account ? [ctx.state.account] : null);
  let mode = ["day", "week", "month", "agenda"].includes(ctx.params.mode || ctx.state.mode) ? (ctx.params.mode || ctx.state.mode) : "week";
  let anchor = ctx.params.day ? new Date(`${ctx.params.day.slice(0, 10)}T00:00:00`) : new Date();
  if (Number.isNaN(anchor.getTime())) anchor = new Date();
  let events = [];
  let selected = null;
  let detailMode = null;   // null | "view" | "create" | "edit"
  let formSeed = {};
  let savedGridScroll = null;

  const label = h("span", { class: "cal-title" });
  const modeBtns = {};
  const viewBox = h("div", { class: "cal-body" });
  const modalBox = h("div", { class: "cal-modal-wrap" });
  const acctBtn = h("button", { type: "button", class: "icon-btn cal-acct-btn", title: "Calendar account settings", "aria-label": "Calendar account settings", onclick: () => openAccountSettings() }, icon("gear", 14));
  const newBtn = h("button", { class: "primary cal-new-btn", onclick: () => openCreate(iso(anchor)) }, "+ New event");

  const seg = h("div", { class: "cal-seg" },
    ...[["day", "Day"], ["week", "Week"], ["month", "Month"], ["agenda", "Agenda"]].map(([m, text]) => {
      const b = h("button", { class: `mode${m === mode ? " active" : ""}`, "data-m": m, onclick: () => {
        mode = m;
        ctx.state.mode = m;
        savedGridScroll = null;
        syncModeButtons();
        load();
      } }, text);
      modeBtns[m] = b;
      return b;
    }));

  el.append(h("div", { class: "cal" },
    h("div", { class: "cal-bar" },
      h("div", { class: "cal-bar-group" },
        h("button", { class: "cal-nav-btn", onclick: () => step(-1), title: "Back" }, "‹"),
        h("button", { class: "cal-nav-btn", onclick: () => { anchor = new Date(); load(); } }, "Today"),
        h("button", { class: "cal-nav-btn", onclick: () => step(1), title: "Forward" }, "›"),
        label),
      h("div", { class: "cal-bar-group" }, seg, acctBtn, newBtn)),
    viewBox,
    modalBox));

  const colorOf = (email) => {
    const idx = allAccounts.indexOf(email);
    return PALETTE[(idx >= 0 ? idx : 0) % PALETTE.length];
  };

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
    acctBtn.title = `Calendar account settings (${selectedAccounts.length}/${allAccounts.length} active)`;
    return true;
  }

  let acctModalSync = null;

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
    acctBtn.title = `Calendar account settings (${selectedAccounts.length}/${allAccounts.length} active)`;
    acctModalSync?.();
    await api.put("/api/prefs", { app_accounts: { gcal: selectedAccounts } }).catch((e) => ctx.toast(e.message, true));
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
    acctModalSync = drawRows;
    drawRows();
    const close = () => { acctModalSync = null; overlay?.remove(); };
    const box = h("div", { class: "app-acct-modal" },
      h("div", { class: "app-acct-head" },
        h("strong", {}, "Calendar account settings"),
        h("button", { type: "button", class: "icon-btn", title: "Close", onclick: close }, icon("x", 14))),
      h("p", { class: "help" }, "Choose which signed-in Google accounts appear on your combined calendar."),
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

  const sameEv = (a, b) => !!a && !!b && a.id === b.id && (a.account || "") === (b.account || "");

  function syncModeButtons() {
    for (const [m, b] of Object.entries(modeBtns)) b.classList.toggle("active", m === mode);
  }

  const pad = (n) => String(n).padStart(2, "0");
  const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const isAllDay = (e) => !!(e.all_day || (e.start || "").length <= 10);
  const addDays = (dateStr, delta) => {
    const d = new Date(`${dateStr.slice(0, 10)}T00:00:00`);
    d.setDate(d.getDate() + delta);
    return iso(d);
  };
  const incEnd = (e) => {
    const s = (e.start || "").slice(0, 10);
    const en = (e.end || "").slice(0, 10);
    if (!en || en <= s) return s;
    const prev = addDays(en, -1);
    return prev < s ? s : prev;
  };
  const toLocalDT = (s) => {
    if (!s) return `${iso(anchor)}T09:00`;
    if (s.length === 10) return `${s}T09:00`;
    const d = new Date(s);
    if (Number.isNaN(d.getTime())) return s.slice(0, 16);
    return `${iso(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  };
  const fmtTime = (e) => {
    if (isAllDay(e)) return "All day";
    const s = new Date(e.start), en = new Date(e.end || e.start);
    const o = { hour: "2-digit", minute: "2-digit", hour12: false };
    return `${s.toLocaleTimeString(undefined, o)}–${en.toLocaleTimeString(undefined, o)}`;
  };
  const fmtDateTime = (e) => {
    if (isAllDay(e)) {
      const s = (e.start || "").slice(0, 10);
      const en = incEnd(e);
      return en > s ? `${s} to ${en} (all day)` : `${s} (all day)`;
    }
    const s = new Date(e.start);
    return `${s.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" })} · ${fmtTime(e)}`;
  };
  const fmtWhere = (w) => {
    if (!w) return "";
    if (/^https?:\/\//i.test(w)) {
      try {
        const u = new URL(w);
        if (u.hostname.includes("google.") && u.pathname.includes("maps")) return "Map link";
        return u.hostname.replace(/^www\./, "");
      } catch { return "Link"; }
    }
    return w;
  };
  const fmtHourLabel = (hr) => {
    if (hr === 0) return "";
    if (hr === 12) return "12 PM";
    return hr < 12 ? `${hr} AM` : `${hr - 12} PM`;
  };
  const evSortTime = (e) => {
    if (isAllDay(e)) return Date.parse(`${(e.start || "").slice(0, 10)}T00:00:00`) || 0;
    return Date.parse(e.start) || 0;
  };
  const sortEvents = (list) => list.slice().sort((a, b) => {
    const ta = evSortTime(a), tb = evSortTime(b);
    if (ta !== tb) return ta - tb;
    const ad = Number(isAllDay(b)) - Number(isAllDay(a));
    return ad || String(a.title || "").localeCompare(String(b.title || ""));
  });

  function viewRange() {
    const base = new Date(anchor);
    base.setHours(0, 0, 0, 0);
    if (mode === "day") {
      return { start: base, days: 1, title: base.toLocaleDateString(undefined, { weekday: "short", month: "long", day: "numeric", year: "numeric" }) };
    }
    if (mode === "week") {
      const s = new Date(base);
      s.setDate(s.getDate() - ((s.getDay() + 6) % 7));
      const end = new Date(s);
      end.setDate(s.getDate() + 6);
      const sameMonth = s.getMonth() === end.getMonth();
      const title = sameMonth
        ? `${s.toLocaleDateString(undefined, { month: "short", day: "numeric" })}–${end.getDate()}, ${end.getFullYear()}`
        : `${s.toLocaleDateString(undefined, { month: "short", day: "numeric" })} – ${end.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" })}`;
      return { start: s, days: 7, title };
    }
    if (mode === "month") {
      const first = new Date(base.getFullYear(), base.getMonth(), 1);
      const lead = (first.getDay() + 6) % 7;
      const start = new Date(first);
      start.setDate(1 - lead);
      const last = new Date(base.getFullYear(), base.getMonth() + 1, 0);
      const weeks = Math.ceil((lead + last.getDate()) / 7);
      return { start, days: weeks * 7, weeks, month: base.getMonth(), title: first.toLocaleDateString(undefined, { month: "long", year: "numeric" }) };
    }
    return { start: base, days: 30, title: `Next 30 days · ${base.toLocaleDateString(undefined, { month: "short", day: "numeric" })}` };
  }

  function step(n) {
    if (mode === "month") anchor.setMonth(anchor.getMonth() + n);
    else anchor.setDate(anchor.getDate() + n * (mode === "day" ? 1 : mode === "week" ? 7 : 30));
    load();
  }

  // Last local day (inclusive) a timed event touches; an end at exactly midnight belongs to the day before.
  function lastDay(e) {
    const st = new Date(e.start), en = new Date(e.end || e.start);
    if (Number.isNaN(en.getTime()) || en <= st) return iso(st);
    const last = new Date(en.getTime() - 1);
    return iso(last);
  }
  function dayMatches(e, key) {
    const s = (e.start || "").slice(0, 10);
    if (isAllDay(e)) {
      const en = (e.end || e.start || "").slice(0, 10);
      return en > s ? (key >= s && key < en) : key === s;
    }
    const first = iso(new Date(e.start));
    return key >= first && key <= lastDay(e);
  }

  // An event to open once its days are loaded.
  let wanted = ctx.params.event ? { id: ctx.params.event, account: ctx.params.account } : null;

  async function openWanted() {
    const w = wanted;
    wanted = null;
    let e = events.find((x) => x.id === w.id && (!w.account || !x.account || x.account === w.account));
    if (!e) {
      const account = w.account || selectedAccounts[0] || allAccounts[0] || "";
      try { e = { ...(await ctx.call("get_event", { id: w.id, account })), account }; }
      catch (err) { ctx.toast(err.message, true); return; }
    }
    openEvent(e);
  }

  async function load() {
    try {
      const [a, p] = await Promise.all([api.get("/api/accounts"), api.get("/api/prefs").catch(() => null)]);
      const emails = (a.google?.accounts || []).map((x) => x.email);
      if (!syncAccounts(emails, p?.app_accounts?.gcal)) {
        viewBox.replaceChildren(h("div", { class: "app-empty app-empty-action" },
          ctx.icon("calendar", 28),
          h("div", {}, "No Google account is signed in. Add one in Settings, Accounts."),
          h("button", { type: "button", class: "primary", onclick: () => ctx.command("settings.open") }, "Open Settings")));
        modalBox.replaceChildren();
        return;
      }
    } catch (e) { ctx.toast(e.message, true); return; }
    const rng = viewRange();
    ctx.setParams({ account: selectedAccounts[0] || "", accounts: selectedAccounts, mode, day: iso(anchor) });
    label.textContent = rng.title;
    try {
      const res = await ctx.call("week", { start: iso(rng.start), days: rng.days, accounts: selectedAccounts });
      events = sortEvents(res.events || []);
      if (res.errors?.length) ctx.toast(res.errors.map((e) => `${e.account}: ${e.error}`).join("; "));
    } catch (e) {
      viewBox.replaceChildren(h("div", { class: "app-empty" }, e.message));
      return;
    }
    if (selected) selected = events.find((x) => sameEv(x, selected)) || selected;
    drawView(rng);
    drawModal();
    if (wanted) openWanted();
  }

  function openEvent(e) {
    const sc = viewBox.querySelector(".cal-tg-scroll");
    if (sc) savedGridScroll = sc.scrollTop;
    selected = e;
    detailMode = "view";
    drawView(viewRange());
    drawModal();
  }

  const acctDot = (email) => (email && allAccounts.length > 1
    ? h("span", { class: "acct-dot", title: email, style: { "--acct-color": colorOf(email) } })
    : null);

  const acctBadge = (email, labelText = email?.split("@")[0]) => (email && allAccounts.length > 1
    ? h("span", { class: "acct-pill", title: email }, acctDot(email), labelText)
    : null);

  function monthPill(e) {
    const allday = isAllDay(e);
    const acc = e.account || selectedAccounts[0] || allAccounts[0] || "";
    return h("button", {
      type: "button",
      class: `cal-pill${allday ? " allday" : ""}${sameEv(e, selected) ? " sel" : ""}`,
      title: `${fmtTime(e)} ${e.title}${e.account ? ` (${e.account})` : ""}`,
      style: { "--acct-color": colorOf(acc) },
      onclick: (ev) => { ev.stopPropagation(); openEvent(e); },
    },
    allday ? null : acctDot(acc),
    allday ? null : h("span", { class: "cal-pill-time" }, fmtShort(e.start)),
    h("span", { class: "cal-pill-title" }, e.title),
    e.recurring ? h("span", { class: "cal-ev-rec" }, "↻") : null);
  }

  const fmtShort = (iso8) => new Date(iso8).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", hour12: true }).replace(":00", "").replace(" ", "").toLowerCase();
  const evFirst = (e) => (isAllDay(e) ? (e.start || "").slice(0, 10) : iso(new Date(e.start)));
  const evLast = (e) => { const f = evFirst(e); const l = isAllDay(e) ? incEnd(e) : lastDay(e); return l < f ? f : l; };
  const isSpan = (e) => evLast(e) > evFirst(e);
  const isHeaderBar = (e) => isAllDay(e) || ((new Date(e.end || e.start).getTime() - new Date(e.start).getTime()) >= 86400000);
  const dayDiff = (a, b) => Math.round((new Date(`${b}T00:00:00`) - new Date(`${a}T00:00:00`)) / 86400000);

  // Pack overlapping intervals on a single day into side-by-side columns.
  function layoutTimedDay(dayEvs, key) {
    const dayStartMs = new Date(`${key}T00:00:00`).getTime();
    const dayEndMs = dayStartMs + 86400000;
    const raw = dayEvs.map((e) => {
      const stMs = Math.max(dayStartMs, new Date(e.start).getTime());
      const parsedEnd = new Date(e.end || e.start).getTime();
      const enMs = Math.min(dayEndMs, Number.isNaN(parsedEnd) || parsedEnd <= stMs ? stMs + 1800000 : parsedEnd);
      const startMin = Math.max(0, Math.min(1410, (stMs - dayStartMs) / 60000));
      const endMin = Math.max(startMin + 30, Math.min(1440, (enMs - dayStartMs) / 60000));
      return { e, startMin, endMin, col: 0, cols: 1 };
    }).sort((a, b) => a.startMin - b.startMin || b.endMin - a.endMin);

    let cluster = [];
    let clusterEnd = -1;
    const flushCluster = () => {
      if (!cluster.length) return;
      const colEnds = [];
      for (const it of cluster) {
        let c = colEnds.findIndex((end) => end <= it.startMin);
        if (c < 0) c = colEnds.length;
        colEnds[c] = it.endMin;
        it.col = c;
      }
      const total = Math.max(1, colEnds.length);
      for (const it of cluster) it.cols = total;
      cluster = [];
    };

    for (const it of raw) {
      if (cluster.length && it.startMin >= clusterEnd) flushCluster();
      cluster.push(it);
      clusterEnd = Math.max(clusterEnd, it.endMin);
    }
    flushCluster();
    return raw;
  }

  // 24-hour scrollable time grid for Week (7 columns) and Day (1 column) views.
  function buildTimeGrid(daysCount, rng) {
    const todayIso = iso(new Date());
    const keys = Array.from({ length: daysCount }, (_, i) => {
      const d = new Date(rng.start);
      d.setDate(rng.start.getDate() + i);
      return iso(d);
    });
    const wk0 = keys[0], wkLast = keys[keys.length - 1];
    const gridCols = `52px repeat(${daysCount}, minmax(0, 1fr))`;

    // Sticky weekday + date header row
    const dayHeadCells = keys.map((key) => {
      const d = new Date(`${key}T00:00:00`);
      return h("div", { class: `cal-tg-dayhead${key === todayIso ? " today" : ""}` },
        h("span", { class: "cal-wd" }, d.toLocaleDateString(undefined, { weekday: "short" })),
        h("span", { class: "cal-num" }, String(d.getDate())),
        h("button", {
          type: "button",
          class: "icon-btn cal-day-add",
          title: `New event on ${key}`,
          onclick: (ev) => { ev.stopPropagation(); openCreate(key); },
        }, "+"));
    });
    const headDaysRow = h("div", { class: "cal-tg-days", style: { gridTemplateColumns: gridCols } },
      h("div", { class: "cal-tg-gutter" }),
      ...dayHeadCells);

    // Sticky all-day / multi-day spanning lane row
    const barSegs = events.filter((e) => isHeaderBar(e) && evFirst(e) <= wkLast && evLast(e) >= wk0).map((e) => {
      const f = evFirst(e), l = evLast(e);
      const a = f < wk0 ? wk0 : f, b = l > wkLast ? wkLast : l;
      return { e, col: dayDiff(wk0, a), n: dayDiff(a, b) + 1, cutL: f < wk0, cutR: l > wkLast };
    }).sort((x, y) => x.col - y.col || y.n - x.n);
    const laneEnds = [];
    for (const sg of barSegs) {
      let ln = laneEnds.findIndex((end) => end <= sg.col);
      if (ln < 0) ln = laneEnds.length;
      laneEnds[ln] = sg.col + sg.n;
      sg.lane = ln;
    }

    const allDayRow = barSegs.length ? h("div", { class: "cal-tg-allday", style: { gridTemplateColumns: "52px minmax(0, 1fr)" } },
      h("div", { class: "cal-tg-allday-lbl" }, "all-day"),
      h("div", { class: "cal-tg-allday-lanes", style: { gridTemplateColumns: `repeat(${daysCount}, minmax(0, 1fr))` } },
        ...barSegs.map((sg) => {
          const e = sg.e;
          const acc = e.account || selectedAccounts[0] || allAccounts[0] || "";
          return h("button", {
            type: "button",
            class: `cal-pill allday cal-tg-span${sg.cutL ? " cut-l" : ""}${sg.cutR ? " cut-r" : ""}${sameEv(e, selected) ? " sel" : ""}`,
            title: `${e.title}${e.account ? ` (${e.account})` : ""}`,
            style: { gridColumn: `${sg.col + 1} / span ${sg.n}`, gridRow: String(sg.lane + 1), "--acct-color": colorOf(acc) },
            onclick: (ev) => { ev.stopPropagation(); openEvent(e); },
          },
          acctDot(acc),
          h("span", { class: "cal-pill-title" }, e.title));
        }))) : null;

    const stickyHead = h("div", { class: "cal-tg-header" }, headDaysRow, allDayRow);

    // 24-hour left gutter
    const timesCol = h("div", { class: "cal-tg-times", style: { height: `${24 * HOUR_PX}px` } },
      ...Array.from({ length: 24 }, (_, hr) => (hr === 0 ? null : h("span", {
        class: "cal-tg-hr",
        style: { top: `${hr * HOUR_PX}px` },
      }, fmtHourLabel(hr)))));

    // Day columns with positioned event blocks
    let earliestMin = null;
    const now = new Date();
    const nowMin = now.getHours() * 60 + now.getMinutes();

    const dayCols = keys.map((key) => {
      const timed = events.filter((e) => !isHeaderBar(e) && dayMatches(e, key));
      const positioned = layoutTimedDay(timed, key);
      for (const it of positioned) {
        if (earliestMin === null || it.startMin < earliestMin) earliestMin = it.startMin;
      }
      const colItems = h("div", {
        class: "cal-day-items cal-tg-col",
        style: { height: `${24 * HOUR_PX}px` },
        onclick: (ev) => {
          if (ev.target !== colItems) return;
          const rect = colItems.getBoundingClientRect();
          const hr = Math.max(0, Math.min(23, Math.floor((ev.clientY - rect.top) / HOUR_PX)));
          openCreateAt(key, hr);
        },
      },
      key === todayIso ? h("div", { class: "cal-now-line", style: { top: `${(nowMin / 60) * HOUR_PX}px` } }) : null,
      ...positioned.map((it) => {
        const e = it.e;
        const durMin = it.endMin - it.startMin;
        const isTall = durMin >= 55;
        const loc = durMin >= 85 ? fmtWhere(e.where) : "";
        const acc = e.account || selectedAccounts[0] || allAccounts[0] || "";
        const topPx = Math.round((it.startMin / 60) * HOUR_PX) + 1;
        const heightPx = Math.max(20, Math.round((durMin / 60) * HOUR_PX) - 2);
        return h("button", {
          type: "button",
          class: `cal-pill cal-time-ev${isTall ? " is-tall" : ""}${sameEv(e, selected) ? " sel" : ""}`,
          title: `${fmtTime(e)} ${e.title}${e.account ? ` (${e.account})` : ""}`,
          style: {
            top: `${topPx}px`,
            height: `${heightPx}px`,
            left: `calc(${(it.col / it.cols) * 100}% + 2px)`,
            width: `calc(${(1 / it.cols) * 100}% - 4px)`,
            "--acct-color": colorOf(acc),
          },
          onclick: (ev) => { ev.stopPropagation(); openEvent(e); },
        },
        h("span", { class: "cal-time-ev-row" },
          acctDot(acc),
          h("span", { class: "cal-pill-time" }, fmtShort(e.start)),
          !isTall ? h("span", { class: "cal-pill-title" }, e.title) : null,
          e.recurring ? h("span", { class: "cal-ev-rec" }, "↻") : null),
        isTall ? h("span", { class: "cal-time-ev-title cal-pill-title" }, e.title) : null,
        loc ? h("span", { class: "cal-time-ev-loc" }, loc) : null);
      }));
      return h("div", { class: `cal-day cal-tg-day${key === todayIso ? " today" : ""}` }, colItems);
    });

    const bodyGrid = h("div", { class: "cal-tg-body", style: { gridTemplateColumns: gridCols } }, timesCol, ...dayCols);
    const scroller = h("div", {
      class: `cal-tg-scroll cal-cols-${daysCount}`,
      onscroll: () => { savedGridScroll = scroller.scrollTop; },
    }, stickyHead, bodyGrid);

    requestAnimationFrame(() => {
      if (!scroller.isConnected) return;
      if (savedGridScroll !== null) {
        scroller.scrollTop = savedGridScroll;
      } else {
        const startHr = earliestMin !== null ? Math.max(0, Math.min(16, Math.floor(earliestMin / 60) - 1)) : 8;
        scroller.scrollTop = startHr * HOUR_PX;
      }
    });

    return scroller;
  }

  // One week row in Month view: day cells plus bars that stretch across the days of multi-day events.
  function buildMonthWeek(startDate, rng) {
    const todayIso = iso(new Date());
    const keys = Array.from({ length: 7 }, (_, i) => { const d = new Date(startDate); d.setDate(startDate.getDate() + i); return iso(d); });
    const wk0 = keys[0], wk6 = keys[6];
    const segs = events.filter((e) => isSpan(e) && evFirst(e) <= wk6 && evLast(e) >= wk0).map((e) => {
      const f = evFirst(e), l = evLast(e);
      const a = f < wk0 ? wk0 : f, b = l > wk6 ? wk6 : l;
      return { e, col: dayDiff(wk0, a), n: dayDiff(a, b) + 1, cutL: f < wk0, cutR: l > wk6 };
    }).sort((x, y) => x.col - y.col || y.n - x.n);
    const laneEnd = [];
    for (const sg of segs) {
      let ln = laneEnd.findIndex((end) => end <= sg.col);
      if (ln < 0) ln = laneEnd.length;
      laneEnd[ln] = sg.col + sg.n;
      sg.lane = ln;
    }
    const lanes = laneEnd.length;
    const cells = keys.map((key) => {
      const d = new Date(`${key}T00:00:00`);
      const otherMonth = rng.month !== undefined && d.getMonth() !== rng.month;
      const dayEvents = events.filter((e) => !isSpan(e) && dayMatches(e, key));
      const more = h("button", { class: "cal-more", style: { display: "none" }, onclick: (ev) => {
        ev.stopPropagation();
        anchor = new Date(`${key}T00:00:00`);
        mode = "day";
        ctx.state.mode = "day";
        savedGridScroll = null;
        syncModeButtons();
        load();
      } });
      const items = [...dayEvents.map((e) => monthPill(e)), more];
      const head = h("div", { class: "cal-head" },
        h("span", { class: "cal-num" }, d.getDate() === 1 ? d.toLocaleDateString(undefined, { month: "short", day: "numeric" }) : String(d.getDate())),
        h("button", { class: "icon-btn cal-day-add", title: `New event on ${key}`, onclick: (ev) => { ev.stopPropagation(); openCreate(key); } }, "+"));
      return h("div", { class: `cal-day${key === todayIso ? " today" : ""}${otherMonth ? " other" : ""}` },
        head,
        h("div", { class: "cal-day-items" },
          lanes ? h("div", { class: "cal-span-gap", style: { height: `${lanes * 22 - 2}px` } }) : null,
          ...items));
    });
    const layer = lanes ? h("div", { class: "cal-span-layer" }, ...segs.map((sg) => {
      const e = sg.e;
      const acc = e.account || selectedAccounts[0] || allAccounts[0] || "";
      const t0 = !isAllDay(e) && !sg.cutL ? `${fmtShort(e.start)} ` : "";
      return h("button", {
        type: "button",
        class: `cal-span${sg.cutL ? " cut-l" : ""}${sg.cutR ? " cut-r" : ""}${sameEv(e, selected) ? " sel" : ""}`,
        title: `${e.title}${e.account ? ` (${e.account})` : ""}`,
        style: { gridColumn: `${sg.col + 1} / span ${sg.n}`, gridRow: String(sg.lane + 1), "--acct-color": colorOf(acc) },
        onclick: (ev) => { ev.stopPropagation(); openEvent(e); },
      }, h("span", { class: "cal-pill-title" }, t0 + e.title));
    })) : null;
    const week = h("div", { class: "cal-week", style: lanes ? { minHeight: `${104 + lanes * 22}px` } : {} }, ...cells, layer);
    if (layer) requestAnimationFrame(() => {
      const box = cells[0].querySelector(".cal-day-items");
      if (box && box.offsetHeight >= 0 && box.offsetTop) layer.style.top = `${box.offsetTop}px`;
    });
    return week;
  }

  // Agenda lists a multi-day event once, on its first day; the end date goes under the title.
  const agendaTime = (e) => (isSpan(e) && !isAllDay(e)
    ? new Date(e.start).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false })
    : fmtTime(e));
  const agendaUntil = (e) => (isSpan(e)
    ? `Until ${new Date(`${evLast(e)}T00:00:00`).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })}`
    : "");

  // Show as many events per day as the cell has room for; the rest collapse into "+N more".
  let fitObserver = null;
  function fitMonth(grid) {
    for (const box of grid.querySelectorAll(".cal-day-items")) {
      const pills = [...box.querySelectorAll(".cal-pill")];
      const more = box.querySelector(".cal-more");
      if (!more) continue;
      pills.forEach((p) => { p.style.display = ""; });
      more.style.display = "none";
      if (box.scrollHeight <= box.clientHeight + 1) continue;
      more.style.display = "";
      let hidden = 0;
      while (hidden < pills.length - 1 && box.scrollHeight > box.clientHeight + 1) {
        hidden += 1;
        pills[pills.length - hidden].style.display = "none";
        more.textContent = `+${hidden} more`;
      }
    }
  }

  function drawView(rng) {
    fitObserver?.disconnect();
    const todayIso = iso(new Date());
    if (mode === "agenda") {
      const days = new Map();
      const from = iso(rng.start);
      for (const e of events) {
        let key = evFirst(e);
        if (key < from) key = from;
        if (!days.has(key)) days.set(key, []);
        days.get(key).push(e);
      }
      if (!days.size) {
        viewBox.replaceChildren(h("div", { class: "app-empty" }, "No upcoming events in the next 30 days."));
        return;
      }
      const sections = [];
      for (const [key, list] of [...days.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
        const d = new Date(`${key}T00:00:00`);
        const isToday = key === todayIso;
        sections.push(h("section", { class: `cal-agenda-day${isToday ? " today" : ""}` },
          h("div", { class: "cal-agenda-head" },
            h("span", { class: "cal-agenda-date" },
              d.toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric", year: "numeric" }),
              isToday ? h("span", { class: "cal-today-tag" }, "Today") : null),
            h("button", { class: "ghost cal-add-inline", onclick: () => openCreate(key) }, "+ Add")),
          ...list.map((e) => {
            const loc = fmtWhere(e.where);
            const acc = e.account || selectedAccounts[0] || allAccounts[0] || "";
            return h("div", {
              class: `cal-agenda-row${isAllDay(e) ? " allday" : ""}${sameEv(e, selected) ? " sel" : ""}`,
              onclick: () => openEvent(e),
              title: acc,
              style: { "--acct-color": colorOf(acc) },
            },
            h("span", { class: "cal-agenda-time" }, agendaTime(e), e.recurring ? " ↻" : ""),
            h("div", { class: "cal-agenda-main" },
              h("div", { class: "cal-agenda-title" }, e.title),
              isSpan(e) ? h("div", { class: "cal-agenda-until" }, agendaUntil(e)) : null,
              loc ? h("div", { class: "cal-agenda-loc" }, loc) : null),
            h("div", { class: "cal-agenda-badges" },
              acctBadge(e.account || acc),
              e.guests?.length ? h("span", { class: "badge" }, `${e.guests.length} guest${e.guests.length > 1 ? "s" : ""}`) : null));
          })));
      }
      viewBox.replaceChildren(h("div", { class: "cal-agenda" }, ...sections));
      return;
    }

    if (mode === "month") {
      const weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
      const head = h("div", { class: "cal-month-hdr" }, ...weekdays.map((w) => h("div", { class: "cal-month-wd" }, w)));
      const grid = h("div", { class: "cal-grid cal-month" });
      const weeks = [];
      for (let w = 0; w < rng.weeks; w++) {
        const ws = new Date(rng.start);
        ws.setDate(rng.start.getDate() + w * 7);
        weeks.push(buildMonthWeek(ws, rng));
      }
      grid.replaceChildren(...weeks);
      viewBox.replaceChildren(h("div", { class: "cal-month-wrap" }, head, grid));
      fitMonth(grid);
      fitObserver = new ResizeObserver(() => fitMonth(grid));
      fitObserver.observe(grid);
      return;
    }

    viewBox.replaceChildren(buildTimeGrid(mode === "week" ? 7 : 1, rng));
  }

  function openCreateAt(dateIso, startHr = 9) {
    if (!allAccounts.length) return ctx.toast("No Google account is signed in.");
    const sc = viewBox.querySelector(".cal-tg-scroll");
    if (sc) savedGridScroll = sc.scrollTop;
    const endHr = Math.min(23, startHr + 1);
    const endMin = startHr >= 23 ? "59" : "00";
    selected = null;
    detailMode = "create";
    formSeed = {
      title: "",
      all_day: false,
      start: `${dateIso}T${pad(startHr)}:00`,
      end: `${dateIso}T${pad(endHr)}:${endMin}`,
      where: "",
      guests: "",
      meet: false,
      description: "",
      repeat: "",
      account: selectedAccounts[0] || allAccounts[0],
    };
    drawView(viewRange());
    drawModal();
  }

  function openCreate(dateIso) {
    openCreateAt(dateIso, 9);
  }

  async function openEdit(ev, wholeSeries = false) {
    const evAccount = ev.account || selectedAccounts[0] || allAccounts[0] || "";
    let target = ev;
    if (wholeSeries && ev.series_id) {
      try { target = await ctx.call("get_event", { id: ev.series_id, account: evAccount }); }
      catch (err) { ctx.toast(err.message, true); return; }
    }
    const allday = isAllDay(target);
    detailMode = "edit";
    formSeed = {
      id: target.id,
      title: target.title || "",
      all_day: allday,
      start: allday ? (target.start || "").slice(0, 10) : toLocalDT(target.start),
      end: allday ? incEnd(target) : toLocalDT(target.end || target.start),
      where: target.where || "",
      guests: (target.guests || []).join(", "),
      meet: !!target.meet_link,
      description: target.description || "",
      repeat: (target.recurrence && target.recurrence[0]) || "",
      is_series: !!wholeSeries,
      recurring: !!ev.recurring,
      series_id: ev.series_id || "",
      account: evAccount,
    };
    drawModal();
  }

  function closeDetail() {
    const sc = viewBox.querySelector(".cal-tg-scroll");
    if (sc) savedGridScroll = sc.scrollTop;
    detailMode = null;
    selected = null;
    drawView(viewRange());
    drawModal();
  }

  async function deleteEv(id, title, msg, evAccount) {
    try {
      await ctx.call("delete_panel_event", { id, title, account: evAccount });
      ctx.toast(msg || "Deleted event.");
      closeDetail();
      await load();
    } catch (err) { ctx.toast(err.message, true); }
  }

  function drawModal() {
    if (!detailMode) {
      modalBox.replaceChildren();
      return;
    }

    let content;
    if (detailMode === "view" && selected) {
      const e = selected;
      const evAccount = e.account || selectedAccounts[0] || allAccounts[0] || "";
      const fields = [h("dt", {}, "When"), h("dd", {}, fmtDateTime(e))];
      if (allAccounts.length > 1 && evAccount) {
        fields.push(h("dt", {}, "Calendar"), h("dd", {}, acctBadge(evAccount, evAccount)));
      }
      if (e.where) {
        fields.push(h("dt", {}, "Where"), h("dd", {}, /^https?:\/\//i.test(e.where)
          ? h("a", { href: e.where, target: "_blank", rel: "noopener" }, e.where) : e.where));
      }
      if (e.meet_link) {
        fields.push(h("dt", {}, "Video call"), h("dd", {}, h("a", { href: e.meet_link, target: "_blank", rel: "noopener" }, "Join with Google Meet")));
      }
      if (e.recurrence?.length) fields.push(h("dt", {}, "Repeats"), h("dd", {}, e.recurrence.join(", ").replace(/^RRULE:/, "")));
      else if (e.recurring) fields.push(h("dt", {}, "Repeats"), h("dd", {}, "Part of a repeating series"));
      if (e.organizer) fields.push(h("dt", {}, "Organizer"), h("dd", {}, e.organizer));
      if (e.attendees?.length) {
        fields.push(h("dt", {}, "Guests"), h("dd", {}, h("ul", { class: "cal-guests" },
          ...e.attendees.map((g) => h("li", {}, g.email, g.status ? h("span", { class: "badge" }, g.status) : null)))));
      }
      content = h("div", { class: "cal-detail" },
        h("div", { class: "cal-detail-head" },
          h("strong", { class: "cal-detail-title" }, e.title),
          e.recurring ? h("span", { class: "badge" }, "recurring") : null,
          h("button", { class: "icon-btn", title: "Close details", onclick: closeDetail }, "×")),
        h("dl", { class: "card-fields cal-fields" }, ...fields),
        e.description ? h("pre", { class: "cal-desc" }, e.description) : null,
        e.html_link ? h("p", { class: "cal-link-row" }, h("a", { href: e.html_link, target: "_blank", rel: "noopener" }, "Open in Google Calendar")) : null,
        h("div", { class: "cal-detail-actions" },
          h("button", { class: "primary", onclick: () => openEdit(e, false) }, e.recurring ? "Edit this" : "Edit"),
          e.recurring && e.series_id ? h("button", { onclick: () => openEdit(e, true) }, "Edit series") : null,
          h("span", { class: "grow" }),
          h("button", { class: "danger", onclick: () => deleteEv(e.id, e.title, "Deleted event.", evAccount) }, e.recurring ? "Delete this" : "Delete"),
          e.recurring && e.series_id ? h("button", { class: "danger", onclick: () => deleteEv(e.series_id, e.title, "Deleted series.", evAccount) }, "Delete series") : null));
    } else {
      const isEdit = detailMode === "edit";
      const targetList = selectedAccounts?.length ? selectedAccounts : allAccounts;
      let targetAccount = formSeed.account || targetList[0] || "";
      const acctFieldSel = !isEdit && allAccounts.length > 1
        ? ctx.uiSelect({
            ariaLabel: "Calendar account",
            options: targetList.map((em) => ({ value: em, label: em })),
            value: targetAccount,
            onchange: ({ value }) => { targetAccount = value; },
          })
        : null;
      const titleI = h("input", { value: formSeed.title || "", placeholder: "Event title", required: true });
      const allDayI = h("input", { type: "checkbox", checked: !!formSeed.all_day });
      const startI = h("input", { type: formSeed.all_day ? "date" : "datetime-local", value: formSeed.all_day ? (formSeed.start || iso(anchor)).slice(0, 10) : toLocalDT(formSeed.start) });
      const endI = h("input", { type: formSeed.all_day ? "date" : "datetime-local", value: formSeed.all_day ? (formSeed.end || formSeed.start || iso(anchor)).slice(0, 10) : toLocalDT(formSeed.end) });
      allDayI.onchange = () => {
        const ad = allDayI.checked;
        const sv = startI.value || iso(anchor);
        const ev = endI.value || sv;
        startI.type = ad ? "date" : "datetime-local";
        endI.type = ad ? "date" : "datetime-local";
        startI.value = ad ? sv.slice(0, 10) : `${sv.slice(0, 10)}T09:00`;
        endI.value = ad ? ev.slice(0, 10) : `${ev.slice(0, 10)}T10:00`;
      };
      const REPEAT_OPTS = [["", "Does not repeat"], ["daily", "Daily"], ["weekdays", "Weekdays (Mon–Fri)"], ["weekly", "Weekly"], ["monthly", "Monthly"], ["yearly", "Yearly"]];
      const knownRule = REPEAT_OPTS.some(([v]) => v === formSeed.repeat);
      const repeatItems = [
        ...REPEAT_OPTS.map(([v, t]) => ({ value: v, label: t })),
        ...(formSeed.repeat && !knownRule ? [{ value: formSeed.repeat, label: formSeed.repeat.replace(/^RRULE:/, "") }] : []),
      ];
      const repeatSel = ctx.uiSelect({ options: repeatItems, value: formSeed.repeat || "", ariaLabel: "Repeat" });
      const whereI = h("input", { value: formSeed.where || "", placeholder: "Location or video link" });
      const guestsI = h("input", { value: formSeed.guests || "", placeholder: "alice@example.com, bob@example.com" });
      const meetI = h("input", { type: "checkbox", checked: !!formSeed.meet });
      const descI = h("textarea", { rows: 3, placeholder: "Notes or agenda" }, formSeed.description || "");
      const field = (lbl, inp) => h("label", { class: "field" }, h("span", { class: "field-label" }, lbl), inp);

      content = h("div", { class: "cal-detail" },
        h("div", { class: "cal-detail-head" },
          h("strong", { class: "cal-detail-title" }, isEdit ? (formSeed.is_series ? "Edit series" : "Edit event") : "New event"),
          h("button", { class: "icon-btn", title: "Close", onclick: closeDetail }, "×")),
        h("form", { class: "cal-form", onsubmit: async (e) => {
          e.preventDefault();
          const guests = guestsI.value.split(",").map((s) => s.trim()).filter(Boolean);
          try {
            const endVal = allDayI.checked ? addDays(endI.value || startI.value, 1) : endI.value;
            if (isEdit) {
              const payload = {
                id: formSeed.id, title: titleI.value, start: startI.value, end: endVal, all_day: allDayI.checked,
                where: whereI.value, description: descI.value, guests, meet: meetI.checked, account: targetAccount,
              };
              if (!formSeed.recurring || formSeed.is_series) payload.repeat = repeatSel.value;
              selected = await ctx.call("update_event", payload);
              if (!selected.account) selected.account = targetAccount;
              detailMode = "view";
              ctx.toast("Saved event.");
            } else {
              selected = await ctx.call("save_event", {
                title: titleI.value, start: startI.value, end: endVal, all_day: allDayI.checked,
                where: whereI.value, description: descI.value, guests, repeat: repeatSel.value, meet: meetI.checked, account: targetAccount,
              });
              if (!selected.account) selected.account = targetAccount;
              detailMode = "view";
              ctx.toast("Created event.");
            }
            await load();
          } catch (err) { ctx.toast(err.message, true); }
        } },
        field("Title", titleI),
        acctFieldSel ? field("Calendar", acctFieldSel) : null,
        h("label", { class: "check" }, allDayI, "All day"),
        h("div", { class: "cal-form-dates" }, field("Starts", startI), field("Ends", endI)),
        (!isEdit || !formSeed.recurring || formSeed.is_series) ? field("Repeat", repeatSel) : null,
        field("Where", whereI),
        field("Guests", guestsI),
        h("label", { class: "check" }, meetI, "Add Google Meet video call"),
        field("Description", descI),
        h("div", { class: "cal-detail-actions" },
          h("button", { class: "primary", type: "submit" }, isEdit ? "Save changes" : "Create event"),
          h("button", { type: "button", onclick: () => { if (isEdit && selected) { detailMode = "view"; drawModal(); } else closeDetail(); } }, "Cancel"))));
      setTimeout(() => titleI.focus(), 10);
    }

    const backdrop = h("div", {
      class: "cal-backdrop",
      onpointerdown: (ev) => { if (ev.target === backdrop) closeDetail(); },
    }, content);
    modalBox.replaceChildren(backdrop);
  }

  ctx.expose({
    refresh: () => load(),
    current: () => (selected ? `the event "${selected.title}" (${selected.when})` : `the calendar ${mode} of ${iso(viewRange().start)}`),
    context: () => (selected
      ? { label: selected.title, detail: `event_id=${selected.id}, when=${selected.when}${selected.account ? `, account=${selected.account}` : ""}` }
      : { label: `${mode} · ${iso(viewRange().start)}`, detail: `mode=${mode}, start=${iso(viewRange().start)}` }),
    navigate: (p) => { if (p.event) wanted = { id: p.event, account: p.account }; if (p.day) anchor = new Date(`${p.day.slice(0, 10)}T00:00:00`); if (p.mode) { mode = p.mode; savedGridScroll = null; syncModeButtons(); } load(); },
  });
  const onKey = (ev) => {
    if (ev.key === "Escape" && detailMode && !document.querySelector(".bar-overlay")) {
      ev.preventDefault();
      ev.stopPropagation();
      closeDetail();
    }
  };
  document.addEventListener("keydown", onKey, true);
  ctx.onClose(() => { document.removeEventListener("keydown", onKey, true); fitObserver?.disconnect(); });
  function applyAppAccounts(prefList) {
    if (!Array.isArray(prefList) || !allAccounts.length) return;
    const prevKey = (selectedAccounts || []).join(",");
    syncAccounts(allAccounts, prefList);
    if ((selectedAccounts || []).join(",") !== prevKey) {
      acctModalSync?.();
      load();
    }
  }

  // When the date changes while the panel is open, follow it if the view was on the old "today".
  let lastToday = iso(new Date());
  function checkNewDay() {
    const now = iso(new Date());
    if (now === lastToday) return;
    if (iso(anchor) === lastToday) anchor = new Date();
    lastToday = now;
    load();
  }
  const dayTimer = setInterval(checkNewDay, 30000);
  document.addEventListener("visibilitychange", checkNewDay);
  ctx.onClose(() => { clearInterval(dayTimer); document.removeEventListener("visibilitychange", checkNewDay); });

  ctx.on("server:accounts", load);
  ctx.on("server:app_fresh", (m) => { if (m.app === ctx.app && m.tool === "week") load(); });
  ctx.on("server:prefs", (m) => applyAppAccounts(m?.prefs?.app_accounts?.gcal));
  ctx.on("prefs-changed", () => api.get("/api/prefs").then((p) => applyAppAccounts(p?.app_accounts?.gcal)).catch(() => {}));
  load();
}
