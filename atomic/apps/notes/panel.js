// Notes panel: Google Keep-style cards. Pinned and other notes in a grid, checklists, colors, archive.

const COLORS = ["default", "red", "orange", "yellow", "green", "teal", "blue", "purple", "pink", "gray"];

export function render(el, ctx) {
  const { h, icon } = ctx;
  let notes = [];
  let showArchive = false;
  let filter = "";
  let openId = ctx.params.note || ctx.state.note || null; // the note shown in the editor
  let draft = null; // working copy of that note
  let saveTimer = null;
  let localSaves = 0;

  const byId = (id) => notes.find((n) => n.id === id);
  const label = (n) => n.title || (n.checklist ? n.items[0]?.text : n.text.split("\n")[0]) || "Untitled";
  const matches = (n) =>
    !filter || `${n.title}\n${n.text}\n${n.items.map((i) => i.text).join("\n")}`.toLowerCase().includes(filter);

  async function save(note, fields) {
    localSaves += 1;
    try {
      const saved = await ctx.call("save_note", { note_id: note.id, fields });
      const i = notes.findIndex((n) => n.id === saved.id);
      if (i >= 0) notes[i] = saved;
      return saved;
    } catch (e) {
      ctx.toast(e.message, true);
    } finally {
      localSaves -= 1;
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
      localSaves -= 1;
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
      localSaves -= 1;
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
  }

  // ---- drag to reorder: a floating copy follows the pointer, the others glide into place ----
  let justDragged = false;

  function startDrag(e, n) {
    if (e.button !== 0 || e.pointerType === "touch" || filter || showArchive) return;
    if (e.target.closest("button, input, textarea")) return;
    const cardEl = e.currentTarget;
    const gridEl = cardEl.parentElement;
    const startX = e.clientX, startY = e.clientY;
    let ghost = null, offX = 0, offY = 0;

    const slide = (mutate) => {
      const others = [...gridEl.children].filter((c) => c !== cardEl);
      // Where each card is drawn now, even halfway through an earlier glide.
      const before = new Map(others.map((c) => [c, c.getBoundingClientRect()]));
      mutate();
      for (const c of others) { c.style.transition = "none"; c.style.transform = ""; }
      const after = new Map(others.map((c) => [c, c.getBoundingClientRect()]));
      for (const c of others) {
        const a = before.get(c), b = after.get(c);
        const dx = a.left - b.left, dy = a.top - b.top;
        if (!dx && !dy) continue;
        c.style.transform = `translate3d(${dx}px, ${dy}px, 0)`;
      }
      gridEl.getBoundingClientRect();
      for (const c of others) {
        if (!c.style.transform) continue;
        c.style.transition = "transform .2s var(--ease-smooth)";
        c.style.transform = "";
      }
    };

    const move = (ev) => {
      if (!ghost) {
        if (Math.hypot(ev.clientX - startX, ev.clientY - startY) < 6) return;
        const r = cardEl.getBoundingClientRect();
        offX = startX - r.left;
        offY = startY - r.top;
        ghost = cardEl.cloneNode(true);
        ghost.classList.add("keep-ghost");
        ghost.style.width = `${r.width}px`;
        ghost.querySelector(".keep-card-tools")?.remove();
        document.body.append(ghost);
        cardEl.classList.add("keep-placeholder");
        grid.classList.add("keep-dragging");
        document.body.style.userSelect = "none";
        getSelection()?.removeAllRanges();
      }
      ghost.style.transform = `translate3d(${ev.clientX - offX}px, ${ev.clientY - offY}px, 0) rotate(1.5deg)`;
      const over = [...gridEl.children].find((c) => {
        if (c === cardEl) return false;
        const r = c.getBoundingClientRect();
        return ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top && ev.clientY <= r.bottom;
      });
      if (!over) return;
      const kids = [...gridEl.children];
      const down = kids.indexOf(cardEl) < kids.indexOf(over);
      slide(() => (down ? over.after(cardEl) : over.before(cardEl)));
    };

    const end = async () => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", end);
      document.removeEventListener("pointercancel", end);
      if (!ghost) return;
      justDragged = true;
      setTimeout(() => { justDragged = false; }, 0);
      const r = cardEl.getBoundingClientRect();
      ghost.style.transition = "transform .2s var(--ease-smooth)";
      ghost.style.transform = `translate3d(${r.left}px, ${r.top}px, 0)`;
      await new Promise((res) => setTimeout(res, 210));
      ghost.remove();
      cardEl.classList.remove("keep-placeholder");
      grid.classList.remove("keep-dragging");
      document.body.style.userSelect = "";
      for (const c of gridEl.children) { c.style.transition = ""; c.style.transform = ""; }
      const order = [...grid.querySelectorAll(".keep-card")].map((c) => c.dataset.id);
      order.forEach((id, i) => { const x = byId(id); if (x) x.pos = i; });
      localSaves += 1;
      try {
        await ctx.call("reorder_notes", { ids: order });
      } catch (err) {
        ctx.toast(err.message, true);
      } finally {
        localSaves -= 1;
      }
    };

    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", end);
    document.addEventListener("pointercancel", end);
  }

  // ---- editor (a note opened over the grid) ----
  const overlay = h("div", { class: "keep-overlay", hidden: true, onclick: (e) => { if (e.target === overlay) closeEditor(); } });

  function openEditor(id) {
    const n = byId(id);
    if (!n) return;
    if (draft && draft.id !== id) flush();
    openId = id;
    ctx.state.note = id;
    ctx.setParams({ note: id });
    draft = JSON.parse(JSON.stringify(n));
    drawEditor();
    drawGrid();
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
    if (s) s.textContent = "Saving…";
    const saved = await save(d, { title: d.title, text: d.text, checklist: d.checklist, items: d.items, color: d.color, pinned: d.pinned, archived: d.archived });
    if (s) s.textContent = saved ? "Saved" : "Save failed";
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
    drawGrid();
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
      notes = [...live, ...archived];
    } catch (e) {
      ctx.toast(e.message, true);
      notes = [];
    }
    if (openId && !draft) {
      if (byId(openId)) {
        draft = JSON.parse(JSON.stringify(byId(openId)));
        drawEditor();
      } else openId = null;
    } else if (draft && !byId(draft.id)) {
      draft = null;
      openId = null;
      overlay.hidden = true;
    }
    syncTabs();
    drawGrid();
  }

  ctx.on("server:app_data", (m) => {
    if (m.app === "notes" && !localSaves && !saveTimer) load();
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
