// Notes panel: Google Keep-style cards. Pinned and other notes in a grid, checklists, colors, archive.

const COLORS = ["default", "red", "orange", "yellow", "green", "teal", "blue", "purple", "pink", "gray"];

export function render(el, ctx) {
  const { h, icon } = ctx;
  let notes = [];
  let loaded = false;
  let showArchive = false;
  let filter = "";
  let openId = ctx.params.note || ctx.state.note || null; // the note shown in the editor
  let draft = null; // working copy of that note
  let base = null; // the note as it was when the copy was made: what differs from it is the owner's own typing
  let saveTimer = null;
  let localSaves = 0;
  let missed = false; // something changed while a save was on its way
  const saved = () => {
    localSaves -= 1;
    if (!localSaves && missed) { missed = false; load(); }
  };

  const byId = (id) => notes.find((n) => n.id === id);
  const label = (n) => n.title || (n.checklist ? n.items[0]?.text : n.text.split("\n")[0]) || "Untitled";
  const matches = (n) =>
    !filter || `${n.title}\n${n.text}\n${n.items.map((i) => i.text).join("\n")}`.toLowerCase().includes(filter);

  async function save(note, fields) {
    localSaves += 1;
    try {
      const done = await ctx.call("save_note", { note_id: note.id, fields });
      const i = notes.findIndex((n) => n.id === done.id);
      if (i >= 0) notes[i] = done;
      return done;
    } catch (e) {
      ctx.toast(e.message, true);
    } finally {
      saved();
    }
  }

  async function remove(note) {
    localSaves += 1;
    try {
      await ctx.call("delete_note", { note: note.id });
      notes = notes.filter((n) => n.id !== note.id);
      if (openId === note.id) closeEditor(false);
      drawGrid();
    } catch (e) {
      ctx.toast(e.message, true);
    } finally {
      saved();
    }
  }

  async function patch(note, fields) {
    Object.assign(note, fields);
    drawGrid();
    await save(note, fields);
    drawGrid();
  }

  // ---- composer (the "Take a note…" bar) ----
  const composer = h("div", { class: "keep-composer" });
  let cmp = null;

  function newCmp() {
    return { title: "", text: "", checklist: false, items: [{ text: "", done: false }], color: "default" };
  }

  function drawComposer() {
    if (!cmp) {
      composer.className = "keep-composer";
      composer.replaceChildren(
        h(
          "button",
          { type: "button", class: "keep-compose-bar", onclick: () => { cmp = newCmp(); drawComposer(); } },
          "Take a note…",
        ),
        h("button", {
          type: "button",
          class: "icon-btn",
          title: "New checklist",
          "aria-label": "New checklist",
          onclick: () => { cmp = { ...newCmp(), checklist: true }; drawComposer(); },
        }, icon("check", 16)),
      );
      return;
    }
    composer.className = `keep-composer open keep-c-${cmp.color}`;
    const title = h("input", {
      class: "keep-title", placeholder: "Title", "aria-label": "Note title", value: cmp.title,
      oninput: (e) => { cmp.title = e.target.value; },
    });
    const body = cmp.checklist
      ? checklistEditor(cmp, () => {})
      : autoArea({ class: "keep-text", placeholder: "Take a note…", "aria-label": "Note text", value: cmp.text }, (v) => { cmp.text = v; });
    composer.replaceChildren(
      title,
      body,
      h(
        "div",
        { class: "keep-actions" },
        colorMenu(cmp.color, (c) => { cmp.color = c; drawComposer(); }),
        h("button", { type: "button", class: "keep-btn", onclick: () => { toggleChecklist(cmp); drawComposer(); } },
          cmp.checklist ? "Text" : "Checklist"),
        h("span", { class: "keep-spacer" }),
        h("button", { type: "button", class: "keep-btn", onclick: () => { cmp = null; drawComposer(); } }, "Cancel"),
        h("button", { type: "button", class: "primary", onclick: addFromComposer }, "Add"),
      ),
    );
    (cmp.checklist ? composer.querySelector(".keep-item-text") : body)?.focus();
  }

  async function addFromComposer() {
    const c = cmp;
    const items = c.checklist ? c.items.filter((i) => i.text.trim()) : [];
    if (!c.title.trim() && !c.text.trim() && !items.length) {
      cmp = null;
      drawComposer();
      return;
    }
    cmp = null;
    drawComposer();
    localSaves += 1;
    try {
      const made = await ctx.call("create_note", {
        title: c.title, text: c.checklist ? "" : c.text, items: c.checklist ? items.map((i) => i.text) : [], color: c.color,
      });
      if (c.checklist) made.checklist = true;
      notes.unshift(made);
      showArchive = false;
      syncTabs();
      drawGrid();
    } catch (e) {
      ctx.toast(e.message, true);
    } finally {
      saved();
    }
  }

  function toggleChecklist(n) {
    if (n.checklist) {
      n.text = n.items.map((i) => i.text).filter(Boolean).join("\n");
      n.checklist = false;
    } else {
      const lines = n.text.split("\n").map((s) => s.trim()).filter(Boolean);
      n.items = (lines.length ? lines : [""]).map((text) => ({ text, done: false }));
      n.text = "";
      n.checklist = true;
    }
  }

  // ---- small controls ----
  function autoSize(ta, tries = 8) {
    if (!ta.isConnected && tries) return requestAnimationFrame(() => autoSize(ta, tries - 1));
    ta.style.height = "auto";
    ta.style.height = `${Math.max(24, ta.scrollHeight)}px`;
  }

  function autoArea(attrs, onValue, singleLine = false) {
    const ta = h("textarea", {
      rows: 1,
      ...attrs,
      oninput: () => {
        if (singleLine && /[\r\n]/.test(ta.value)) ta.value = ta.value.replace(/[\r\n]+/g, " ");
        autoSize(ta);
        onValue(ta.value);
      },
    });
    requestAnimationFrame(() => autoSize(ta));
    return ta;
  }

  function colorMenu(current, onPick) {
    const wrap = h("span", { class: "keep-colors" });
    wrap.append(
      ...COLORS.map((c) =>
        h("button", {
          type: "button",
          class: `keep-swatch keep-sw-${c}${c === current ? " on" : ""}`,
          title: c === "default" ? "No color" : c,
          "aria-label": `Color ${c}`,
          onclick: (e) => { e.stopPropagation(); onPick(c); },
        }),
      ),
    );
    return wrap;
  }

  // Editable checklist: Enter adds an item, Backspace on an empty one removes it. `changed` runs after every edit.
  function checklistEditor(n, changed) {
    const wrap = h("div", { class: "keep-items" });
    const draw = (focus = null) => {
      if (!n.items.length) n.items = [{ text: "", done: false }];
      wrap.replaceChildren(
        ...n.items.map((it, idx) =>
          h(
            "div",
            { class: `keep-item${it.done ? " done" : ""}` },
            h("input", {
              type: "checkbox", class: "notes-check", checked: !!it.done, "aria-label": "Done",
              onchange: (e) => { it.done = e.target.checked; draw(); changed(); },
            }),
            autoArea(
              { class: "keep-item-text", placeholder: "List item", "aria-label": "List item", value: it.text,
                onkeydown: (e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    n.items.splice(idx + 1, 0, { text: "", done: false });
                    draw(idx + 1);
                    changed();
                  } else if (e.key === "Backspace" && !it.text && n.items.length > 1) {
                    e.preventDefault();
                    n.items.splice(idx, 1);
                    draw(Math.max(0, idx - 1));
                    changed();
                  }
                } },
              (v) => { it.text = v; changed(); },
              true,
            ),
            h("button", {
              type: "button", class: "icon-btn keep-item-x", title: "Remove item", "aria-label": "Remove item",
              onclick: () => { n.items.splice(idx, 1); draw(); changed(); },
            }, icon("x", 12)),
          ),
        ),
        h("button", {
          type: "button", class: "keep-btn keep-add-item",
          onclick: () => { n.items.push({ text: "", done: false }); draw(n.items.length - 1); changed(); },
        }, "+ Item"),
      );
      if (focus !== null) wrap.querySelectorAll(".keep-item-text")[focus]?.focus();
    };
    draw();
    return wrap;
  }

  // ---- grid ----
  const search = h("input", {
    class: "keep-search", placeholder: "Search notes…", "aria-label": "Search notes", type: "search",
    oninput: () => { filter = search.value.trim().toLowerCase(); drawGrid(); },
  });
  const tabNotes = h("button", { type: "button", class: "keep-tab", onclick: () => setArchive(false) }, "Notes");
  const tabArchive = h("button", { type: "button", class: "keep-tab", onclick: () => setArchive(true) }, "Archive");
  const grid = h("div", { class: "keep-body" });

  function syncTabs() {
    tabNotes.classList.toggle("on", !showArchive);
    tabArchive.classList.toggle("on", showArchive);
    composer.hidden = showArchive;
  }

  function setArchive(v) {
    showArchive = v;
    syncTabs();
    drawGrid();
  }

  function card(n) {
    const shown = n.checklist ? n.items : [];
    const open = shown.filter((i) => !i.done);
    const done = shown.filter((i) => i.done);
    const row = (i) =>
      h(
        "div",
        { class: `keep-item${i.done ? " done" : ""}`, onclick: (e) => e.stopPropagation() },
        h("input", {
          type: "checkbox", class: "notes-check", checked: !!i.done, "aria-label": "Done",
          onchange: (e) => { i.done = e.target.checked; patch(n, { items: n.items }); },
        }),
        h("span", { class: "keep-item-label" }, i.text),
      );
    const tools = h(
      "div",
      { class: "keep-card-tools", onclick: (e) => e.stopPropagation() },
      h("button", {
        type: "button", class: `icon-btn${n.pinned ? " on" : ""}`, title: n.pinned ? "Unpin" : "Pin", "aria-label": n.pinned ? "Unpin" : "Pin",
        onclick: () => patch(n, { pinned: !n.pinned }),
      }, icon("pin", 14)),
      h("button", {
        type: "button", class: "icon-btn", title: n.archived ? "Unarchive" : "Archive", "aria-label": n.archived ? "Unarchive" : "Archive",
        onclick: () => patch(n, { archived: !n.archived, pinned: false }),
      }, icon("box", 14)),
      h("button", {
        type: "button", class: "icon-btn", title: "Delete", "aria-label": "Delete note", onclick: () => remove(n),
      }, icon("trash", 14)),
    );
    return h(
      "article",
      {
        class: `keep-card keep-c-${n.color || "default"}${n.id === openId ? " sel" : ""}`,
        "data-id": n.id,
        onclick: () => { if (!justDragged) openEditor(n.id); },
        onpointerdown: (e) => startDrag(e, n),
      },
      n.title ? h("div", { class: "keep-card-title" }, n.title) : null,
      n.checklist
        ? h("div", { class: "keep-card-items" }, ...open.slice(0, 10).map(row),
            open.length > 10 ? h("div", { class: "meta" }, `+ ${open.length - 10} more`) : null,
            done.length ? h("div", { class: "meta" }, `${done.length} completed`) : null)
        : n.text.trim() ? h("div", { class: "keep-card-text" }, n.text) : null,
      !n.title && !n.text.trim() && !n.items.length ? h("div", { class: "meta" }, "Empty note") : null,
      tools,
    );
  }

  function drawGrid() {
    const mine = notes.filter((n) => n.archived === showArchive && matches(n));
    const pinned = showArchive ? [] : mine.filter((n) => n.pinned);
    const others = mine.filter((n) => !pinned.includes(n));
    const section = (title, list) =>
      list.length
        ? h("section", { class: "keep-section" }, title ? h("h3", { class: "keep-h" }, title) : null,
            h("div", { class: "keep-grid", "data-group": title || "all" }, ...list.map(card)))
        : null;
    if (!mine.length) {
      grid.replaceChildren(
        h("div", { class: "app-empty" },
          filter ? "No matching notes." : showArchive ? "Archived notes appear here." : "Notes you add appear here."),
      );
      return;
    }
    grid.replaceChildren(
      ...[section(pinned.length ? "Pinned" : "", pinned), section(pinned.length && others.length ? "Others" : "", others)].filter(Boolean),
    );
    resizer.disconnect();
    grid.querySelectorAll(".keep-grid").forEach((g) => { layout(g); resizer.observe(g); [...g.children].forEach((c) => resizer.observe(c)); });
  }

  // ---- masonry: every card is placed by script, so moving one is just changing its transform ----
  const GAP = 10, MIN_COL = 190;

  function layout(gridEl, skip = null) {
    const w = gridEl.clientWidth;
    const cards = [...gridEl.children];
    if (!w || !cards.length) return;
    const cols = Math.max(1, Math.floor((w + GAP) / (MIN_COL + GAP)));
    const cw = (w - GAP * (cols - 1)) / cols;
    for (const c of cards) c.style.width = `${cw}px`;
    const heights = cards.map((c) => c.offsetHeight);
    const tops = new Array(cols).fill(0);
    cards.forEach((c, i) => {
      const col = tops.indexOf(Math.min(...tops));
      c._slot = { x: col * (cw + GAP), y: tops[col], w: cw, h: heights[i] };
      tops[col] += heights[i] + GAP;
      if (c === skip) return;
      // A card seen for the first time is put in place at once; gliding there from the corner would look like an entrance.
      if (!c._placed) c.style.transition = "none";
      c.style.transform = `translate3d(${c._slot.x}px, ${c._slot.y}px, 0)`;
    });
    if (cards.some((c) => !c._placed)) {
      gridEl.getBoundingClientRect();
      for (const c of cards) if (!c._placed) { c._placed = true; c.style.transition = ""; }
    }
    gridEl.style.height = `${Math.max(...tops) - GAP}px`;
  }

  const layoutAll = () => grid.querySelectorAll(".keep-grid").forEach((g) => layout(g, g.querySelector(".dragging")));
  let layoutQueued = false;
  const resizer = new ResizeObserver(() => {
    if (layoutQueued) return;
    layoutQueued = true;
    requestAnimationFrame(() => { layoutQueued = false; layoutAll(); });
  });
  ctx.onClose(() => resizer.disconnect());
  document.fonts?.ready.then(layoutAll);

  // ---- drag to reorder: the card itself follows the pointer; the rest glide to their new places ----
  let justDragged = false;

  function startDrag(e, n) {
    if (e.button !== 0 || e.pointerType === "touch" || filter || showArchive) return;
    if (e.target.closest("button, input, textarea")) return;
    const cardEl = e.currentTarget;
    const gridEl = cardEl.parentElement;
    const scroller = grid;
    const sx = e.clientX, sy = e.clientY;
    let active = false, offX = 0, offY = 0, lx = sx, ly = sy, raf = 0, swapAt = null;

    const place = () => {
      const g = gridEl.getBoundingClientRect();
      const px = lx - g.left, py = ly - g.top;
      cardEl.style.transform = `translate3d(${px - offX}px, ${py - offY}px, 0) rotate(1deg) scale(1.02)`;
      // Only swap once the pointer is well inside another card, and not again until it has moved on.
      if (swapAt && Math.hypot(lx - swapAt.x, ly - swapAt.y) < 10) return;
      const cards = [...gridEl.children];
      const over = cards.find((c) => {
        const t = c._slot;
        return c !== cardEl && t && px > t.x + t.w * 0.15 && px < t.x + t.w * 0.85 && py > t.y + t.h * 0.15 && py < t.y + t.h * 0.85;
      });
      if (!over) return;
      gridEl.insertBefore(cardEl, cards.indexOf(cardEl) < cards.indexOf(over) ? over.nextSibling : over);
      swapAt = { x: lx, y: ly };
      layout(gridEl, cardEl);
    };

    const tick = () => {
      if (!active) return;
      const r = scroller.getBoundingClientRect();
      const edge = 48;
      const speed = ly < r.top + edge ? -(r.top + edge - ly) / 3 : ly > r.bottom - edge ? (ly - (r.bottom - edge)) / 3 : 0;
      if (speed) { scroller.scrollTop += speed; place(); }
      raf = requestAnimationFrame(tick);
    };

    const move = (ev) => {
      lx = ev.clientX;
      ly = ev.clientY;
      if (!active) {
        if (Math.hypot(lx - sx, ly - sy) < 6) return;
        active = true;
        const r = cardEl.getBoundingClientRect();
        offX = sx - r.left;
        offY = sy - r.top;
        cardEl.classList.add("dragging");
        scroller.classList.add("keep-dragging");
        document.body.classList.add("no-select");
        getSelection()?.removeAllRanges();
        raf = requestAnimationFrame(tick);
      }
      place();
    };

    const end = async () => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", end);
      document.removeEventListener("pointercancel", end);
      cancelAnimationFrame(raf);
      if (!active) return;
      active = false;
      justDragged = true;
      setTimeout(() => { justDragged = false; }, 0);
      cardEl.classList.remove("dragging");
      scroller.classList.remove("keep-dragging");
      document.body.classList.remove("no-select");
      cardEl.classList.add("landing");
      setTimeout(() => cardEl.classList.remove("landing"), 280);
      layout(gridEl); // the card eases from the pointer into its slot
      const order = [...grid.querySelectorAll(".keep-card")].map((c) => c.dataset.id);
      order.forEach((id, i) => { const x = byId(id); if (x) x.pos = i; });
      localSaves += 1;
      try {
        await ctx.call("reorder_notes", { ids: order });
      } catch (err) {
        ctx.toast(err.message, true);
      } finally {
        saved();
      }
    };

    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", end);
    document.addEventListener("pointercancel", end);
  }

  // ---- editor (a note opened over the grid) ----
  const overlay = h("div", { class: "keep-overlay", hidden: true, onclick: (e) => { if (e.target === overlay) closeEditor(); } });

  function markSelected() {
    grid.querySelectorAll(".keep-card").forEach((c) => c.classList.toggle("sel", c.dataset.id === openId));
  }

  const copy = (n) => JSON.parse(JSON.stringify(n));
  const FIELDS = ["title", "text", "checklist", "items", "color", "pinned", "archived"];
  function take(n) { draft = copy(n); base = copy(n); }

  // The open note changed elsewhere, such as by the assistant. Show it, keeping anything typed here and not saved yet.
  function merge(now) {
    const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    const news = FIELDS.filter((k) => !same(now[k], base[k]));
    const taken = news.filter((k) => same(draft[k], base[k]));
    base = copy(now);
    if (!taken.length) return;
    for (const k of taken) draft[k] = copy(now[k]);
    const at = overlay.contains(document.activeElement) ? document.activeElement : null;
    const where = at && { label: at.getAttribute("aria-label"), from: at.selectionStart, to: at.selectionEnd };
    drawEditor();
    const back = where?.label && overlay.querySelector(`textarea[aria-label="${CSS.escape(where.label)}"]`);
    if (back) { back.focus(); back.setSelectionRange(where.from, where.to); }
  }

  function openEditor(id) {
    const n = byId(id);
    if (!n) return;
    if (draft && draft.id !== id) flush();
    openId = id;
    ctx.state.note = id;
    ctx.setParams({ note: id });
    take(n);
    drawEditor();
    markSelected();
  }

  function schedule() {
    if (saveTimer) clearTimeout(saveTimer);
    saveTimer = setTimeout(flush, 400);
    const s = overlay.querySelector(".keep-status");
    if (s) s.textContent = "Editing…";
  }

  async function flush() {
    if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
    if (!draft) return;
    const d = draft;
    const s = overlay.querySelector(".keep-status");
    const fields = { title: d.title, text: d.text, checklist: d.checklist, items: d.items, color: d.color, pinned: d.pinned, archived: d.archived };
    const stored = byId(d.id);
    if (stored && JSON.stringify(fields) === JSON.stringify(Object.fromEntries(Object.keys(fields).map((k) => [k, stored[k]])))) return; // nothing changed: no save, no redraw
    if (s) s.textContent = "Saving…";
    const done = await save(d, fields);
    if (done && draft === d) base = copy(done);
    if (s) s.textContent = done ? "Saved" : "Save failed";
    drawGrid();
  }

  async function closeEditor(keep = true) {
    if (keep && draft) await flush();
    draft = null;
    openId = null;
    ctx.state.note = null;
    ctx.setParams({ note: null });
    overlay.hidden = true;
    overlay.replaceChildren();
    markSelected();
  }

  function drawEditor() {
    if (!draft) return;
    const d = draft;
    const body = d.checklist
      ? checklistEditor(d, schedule)
      : autoArea({ class: "keep-text", placeholder: "Note", "aria-label": "Note text", value: d.text }, (v) => { d.text = v; schedule(); });
    const modal = h(
      "div",
      { class: `keep-modal keep-c-${d.color}`, role: "dialog", "aria-label": "Edit note" },
      h(
        "div",
        { class: "keep-modal-head" },
        autoArea({ class: "keep-title", placeholder: "Title", "aria-label": "Note title", value: d.title }, (v) => { d.title = v; schedule(); }, true),
        h("button", {
          type: "button", class: `icon-btn${d.pinned ? " on" : ""}`, title: d.pinned ? "Unpin" : "Pin", "aria-label": d.pinned ? "Unpin" : "Pin",
          onclick: () => { d.pinned = !d.pinned; drawEditor(); schedule(); },
        }, icon("pin", 15)),
      ),
      body,
      h(
        "div",
        { class: "keep-actions" },
        colorMenu(d.color, (c) => { d.color = c; drawEditor(); schedule(); }),
        h("button", { type: "button", class: "keep-btn", onclick: () => { toggleChecklist(d); drawEditor(); schedule(); } },
          d.checklist ? "Show as text" : "Show as checklist"),
        h("button", { type: "button", class: "keep-btn", onclick: () => ctx.reference?.() }, "Ask AI"),
        h("button", {
          type: "button", class: "keep-btn", onclick: async () => { d.archived = !d.archived; await closeEditor(); },
        }, d.archived ? "Unarchive" : "Archive"),
        h("button", { type: "button", class: "keep-btn", onclick: () => remove(d) }, "Delete"),
        h("span", { class: "keep-spacer" }),
        h("span", { class: "keep-status" }, "Saved"),
        h("button", { type: "button", class: "primary", onclick: () => closeEditor() }, "Done"),
      ),
    );
    overlay.replaceChildren(modal);
    overlay.hidden = false;
  }

  el.append(
    h(
      "div",
      { class: "notes keep" },
      h("div", { class: "keep-top" }, h("div", { class: "keep-tabs" }, tabNotes, tabArchive), search),
      composer,
      grid,
      overlay,
    ),
  );
  overlay.addEventListener("keydown", (e) => { if (e.key === "Escape") closeEditor(); });
  composer.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && cmp) { cmp = null; drawComposer(); }
  });

  async function load() {
    try {
      const [live, archived] = await Promise.all([ctx.call("list_notes", {}), ctx.call("list_notes", { archived: true })]);
      const next = [...live, ...archived];
      // Our own save echoes back as a change event; if nothing differs, redrawing would only replay the card animations.
      const sig = (list) => JSON.stringify([...list].sort((a, b) => a.id.localeCompare(b.id)));
      if (loaded && sig(next) === sig(notes)) return;
      loaded = true;
      notes = next;
    } catch (e) {
      ctx.toast(e.message, true);
      notes = [];
    }
    if (openId && !draft) {
      if (byId(openId)) {
        take(byId(openId));
        drawEditor();
      } else openId = null;
    } else if (draft && byId(draft.id)) merge(byId(draft.id));
    else if (draft) {
      draft = null;
      openId = null;
      overlay.hidden = true;
    }
    syncTabs();
    drawGrid();
  }

  ctx.on("server:app_data", (m) => {
    if (m.app !== "notes") return;
    if (localSaves) missed = true;
    else load();
  });
  ctx.on("server:undone", () => load());
  ctx.onClose(() => { if (saveTimer) { clearTimeout(saveTimer); flush(); } });
  ctx.expose({
    refresh: () => load(),
    current: () => (draft ? `the note "${label(draft)}"` : ""),
    context: () => (draft ? { label: label(draft), detail: `note_id=${draft.id}` } : null),
    navigate: (params) => (params.note ? openEditor(params.note) : closeEditor()),
  });
  drawComposer();
  syncTabs();
  load();
}
