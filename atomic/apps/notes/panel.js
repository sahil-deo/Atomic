// Notes panel: simple Notion-like pages with text, lists, toggles, and tables.

export function render(el, ctx) {
  const { h, icon } = ctx;
  let pages = [];
  let selectedId = ctx.params.page || ctx.state.page || null;
  let activePage = null;
  let filter = "";
  let saveTimer = null;
  let pendingLocalSaves = 0;
  let dragIdx = null;

  const newTitle = h("input", {
    placeholder: "New page title…",
    "aria-label": "New page title",
    style: { flex: "1 1 130px", minWidth: "100px" },
  });
  const searchInput = h("input", {
    placeholder: "Search pages…",
    "aria-label": "Search pages",
    style: { flex: "1 1 110px", minWidth: "90px", maxWidth: "190px" },
    oninput: () => {
      filter = searchInput.value.trim().toLowerCase();
      drawList();
    },
  });

  const list = h("ul", { class: "app-list notes-list" });
  const editor = h("div", { class: "notes-editor" });
  const mainBox = h("div", { class: "notes-main" }, list, editor);
  ctx.collapsible(mainBox);

  el.append(
    h(
      "div",
      { class: "notes" },
      h(
        "form",
        {
          class: "app-toolbar",
          onsubmit: (e) => {
            e.preventDefault();
            createPage();
          },
        },
        newTitle,
        h("button", { class: "primary", type: "submit" }, "+ New page"),
        searchInput,
      ),
      mainBox,
    ),
  );

  // Text widths change once the web font has loaded.
  document.fonts?.ready.then(() => editor.querySelectorAll("textarea").forEach((t) => autoSize(t)));

  let editorWidth = 0;
  const resizer = new ResizeObserver(() => {
    if (editor.clientWidth === editorWidth) return;
    editorWidth = editor.clientWidth;
    editor.querySelectorAll("textarea").forEach(autoSize);
  });
  resizer.observe(editor);
  ctx.onClose(() => resizer.disconnect());

  function newBlockId() {
    return "b" + Math.random().toString(36).slice(2, 10);
  }

  function makeBlock(kind, style = "") {
    const id = newBlockId();
    if (kind === "text") return { id, type: "text", style: style || "text", text: "" };
    if (kind === "list") return { id, type: "list", style: style || "bullet", items: [{ text: "", done: false }] };
    return { id, type: "table", rows: [["Column 1", "Column 2"], ["", ""]] };
  }

  function setStatus(text) {
    const elStatus = editor.querySelector(".notes-status");
    if (elStatus) elStatus.textContent = text;
  }

  async function flushSave() {
    if (saveTimer) {
      clearTimeout(saveTimer);
      saveTimer = null;
    }
    if (!activePage) return;
    setStatus("Saving…");
    pendingLocalSaves += 1;
    try {
      const saved = await ctx.call("save_page", {
        page_id: activePage.id,
        title: activePage.title,
        blocks: activePage.blocks,
      });
      if (activePage && activePage.id === saved.id) {
        activePage.title = saved.title;
        activePage.updated = saved.updated;
      }
      const idx = pages.findIndex((p) => p.id === saved.id);
      if (idx >= 0) {
        pages[idx] = {
          ...pages[idx],
          title: saved.title,
          updated: saved.updated,
          block_count: saved.blocks.length,
        };
        drawList();
      }
      setStatus("Saved");
    } catch (e) {
      setStatus("Save failed");
      ctx.toast(e.message, true);
    } finally {
      pendingLocalSaves = Math.max(0, pendingLocalSaves - 1);
    }
  }

  function scheduleSave() {
    setStatus("Editing…");
    if (saveTimer) clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      saveTimer = null;
      flushSave();
    }, 400);
  }

  async function createPage() {
    const title = newTitle.value.trim() || "Untitled";
    try {
      pendingLocalSaves += 1;
      const created = await ctx.call("create_page", { title });
      newTitle.value = "";
      activePage = created;
      selectedId = created.id;
      ctx.state.page = selectedId;
      ctx.setParams({ page: selectedId });
      await loadPages(false);
      drawEditor(true);
    } catch (e) {
      ctx.toast(e.message, true);
    } finally {
      pendingLocalSaves = Math.max(0, pendingLocalSaves - 1);
    }
  }

  async function deletePage(id) {
    try {
      await ctx.call("delete_page", { page: id });
      if (selectedId === id) {
        selectedId = null;
        activePage = null;
        ctx.state.page = null;
        ctx.setParams({ page: null });
        mainBox.classList.remove("has-detail");
      }
      await loadPages();
    } catch (e) {
      ctx.toast(e.message, true);
    }
  }

  async function selectPage(id) {
    if (saveTimer) await flushSave();
    selectedId = id;
    ctx.state.page = id;
    ctx.setParams({ page: id });
    if (!id) {
      activePage = null;
      mainBox.classList.remove("has-detail");
      drawList();
      drawEditor();
      return;
    }
    try {
      activePage = await ctx.call("read_page", { page: id });
      mainBox.classList.add("has-detail");
      drawList();
      drawEditor();
    } catch (e) {
      ctx.toast(e.message, true);
    }
  }

  function drawList() {
    searchInput.hidden = !pages.length;
    const visible = filter
      ? pages.filter((p) => p.title.toLowerCase().includes(filter))
      : pages;
    list.replaceChildren(
      ...visible.map((p) =>
        h(
          "li",
          {
            class: p.id === selectedId ? "sel" : "",
            onclick: () => selectPage(p.id),
          },
          icon("edit", 14),
          h(
            "div",
            { style: { flex: "1", minWidth: "0" } },
            h(
              "div",
              { style: { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } },
              p.title,
            ),
            h("div", { class: "meta" }, `${p.block_count} ${p.block_count === 1 ? "block" : "blocks"}`),
          ),
          h(
            "button",
            {
              class: "icon-btn",
              type: "button",
              title: "Delete page",
              onclick: (e) => {
                e.stopPropagation();
                deletePage(p.id);
              },
            },
            icon("x", 14),
          ),
        ),
      ),
    );
    if (!visible.length) {
      list.append(
        h(
          "li",
          { class: "app-empty" },
          pages.length ? "No matching pages." : "No pages yet.",
          pages.length ? null : h("div", { class: "empty-actions" }, h("button", { type: "button", onclick: () => newTitle.focus() }, "Write your first page")),
        ),
      );
    }
  }

  function clearDropMarks() {
    editor.querySelectorAll(".notes-block.drop-before, .notes-block.drop-after").forEach((el) => {
      el.classList.remove("drop-before", "drop-after");
    });
  }

  function reorderBlock(fromIdx, toIdx) {
    if (!activePage || fromIdx === null || fromIdx === toIdx) return;
    const arr = activePage.blocks;
    if (fromIdx < 0 || fromIdx >= arr.length) return;
    const [moved] = arr.splice(fromIdx, 1);
    const insertAt = Math.max(0, Math.min(arr.length, toIdx));
    arr.splice(insertAt, 0, moved);
    drawEditor();
    scheduleSave();
  }

  function moveBlock(idx, delta) {
    const target = idx + delta;
    if (!activePage || target < 0 || target >= activePage.blocks.length) return;
    const arr = activePage.blocks;
    [arr[idx], arr[target]] = [arr[target], arr[idx]];
    drawEditor();
    scheduleSave();
  }

  function removeBlock(idx) {
    if (!activePage) return;
    activePage.blocks.splice(idx, 1);
    drawEditor();
    scheduleSave();
  }

  function insertBlock(kind, style = "bullet") {
    if (!activePage) return;
    const block = makeBlock(kind, style);
    activePage.blocks.push(block);
    drawEditor();
    scheduleSave();
    const last = editor.querySelector(`.notes-block[data-id="${block.id}"] input, .notes-block[data-id="${block.id}"] textarea`);
    if (last) last.focus();
  }

  function renderListItems(block) {
    const isChecklist = block.style === "toggle";
    if (!Array.isArray(block.items) || !block.items.length) {
      block.items = [{ text: "", done: false }];
    } else {
      block.items = block.items.map((x) => (typeof x === "object" && x !== null ? x : { text: String(x), done: false }));
    }

    const wrap = h("div", { class: "notes-list-items" });
    const drawItems = (focusIdx = null) => {
      wrap.replaceChildren(
        ...block.items.map((item, idx) => {
          const inp = wrapField(item.text || "", {
            class: isChecklist ? "notes-item-text notes-check-text" : "notes-item-text",
            placeholder: isChecklist ? "To-do item…" : "List item…",
            oninput: (e) => {
              block.items[idx].text = e.target.value;
              scheduleSave();
            },
            onkeydown: (e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                block.items.splice(idx + 1, 0, { text: "", done: false });
                drawItems(idx + 1);
                scheduleSave();
              } else if (e.key === "Backspace" && !block.items[idx].text && block.items.length > 1) {
                e.preventDefault();
                block.items.splice(idx, 1);
                drawItems(Math.max(0, idx - 1));
                scheduleSave();
              }
            },
          });

          const marker = isChecklist
            ? h("input", {
                type: "checkbox",
                class: "notes-check",
                checked: !!item.done,
                "aria-label": "Toggle done",
                onchange: (e) => {
                  block.items[idx].done = e.target.checked;
                  drawItems();
                  scheduleSave();
                },
              })
            : h("span", { class: "notes-list-marker" }, block.style === "numbered" ? `${idx + 1}.` : "•");

          return h(
            "div",
            { class: `notes-list-row${isChecklist && item.done ? " done" : ""}` },
            marker,
            inp,
            block.items.length > 1
              ? h(
                  "button",
                  {
                    class: "icon-btn notes-mini-btn",
                    type: "button",
                    title: "Remove item",
                    onclick: () => {
                      block.items.splice(idx, 1);
                      drawItems(Math.max(0, idx - 1));
                      scheduleSave();
                    },
                  },
                  "×",
                )
              : null,
          );
        }),
        h(
          "div",
          { class: "notes-block-subactions" },
          h(
            "button",
            {
              class: "notes-mini-btn",
              type: "button",
              onclick: () => {
                block.items.push({ text: "", done: false });
                drawItems(block.items.length - 1);
                scheduleSave();
              },
            },
            "+ Item",
          ),
        ),
      );
      if (focusIdx !== null) {
        const inputs = wrap.querySelectorAll(".notes-item-text");
        if (inputs[focusIdx]) inputs[focusIdx].focus();
      }
    };
    drawItems();
    return wrap;
  }

  // A field measured before it is on the page reads 0 high; wait for it to be there.
  function autoSize(ta, tries = 8) {
    if (!ta.isConnected && tries) return requestAnimationFrame(() => autoSize(ta, tries - 1));
    ta.style.height = "auto";
    ta.style.height = `${Math.max(24, ta.scrollHeight)}px`;
  }

  // A field that holds one line of text but wraps instead of running out of its box.
  function wrapField(value, attrs) {
    const { oninput, onkeydown, ...rest } = attrs;
    const ta = h("textarea", {
      rows: 1,
      ...rest,
      value,
      oninput: (e) => {
        if (/[\r\n]/.test(ta.value)) ta.value = ta.value.replace(/[\r\n]+/g, " ");
        autoSize(ta);
        oninput(e);
      },
      onkeydown: (e) => {
        if (e.key === "Enter") e.preventDefault();
        onkeydown?.(e);
      },
    });
    requestAnimationFrame(() => autoSize(ta));
    return ta;
  }

  function textClass(style) {
    if (style === "h1") return "notes-text-input notes-h1";
    if (style === "h2") return "notes-text-input notes-h2";
    return "notes-text-input";
  }

  function renderBlockBody(block) {
    if (block.type === "text") {
      const style = block.style || "text";
      const ta = h("textarea", {
        class: textClass(style),
        rows: 1,
        placeholder: style === "h1" ? "Heading 1" : style === "h2" ? "Heading 2" : "Write something…",
        value: block.text || "",
        oninput: (e) => {
          block.text = e.target.value;
          autoSize(ta);
          scheduleSave();
        },
      });
      requestAnimationFrame(() => autoSize(ta));
      return ta;
    }

    if (block.type === "list") {
      return renderListItems(block);
    }

    // table
    const container = h("div");
    const drawTable = () => {
      const rows = block.rows || [["Column 1", "Column 2"], ["", ""]];
      const cols = rows[0]?.length || 1;
      const tbl = h(
        "table",
        { class: "notes-table" },
        ...rows.map((row, rIdx) =>
          h(
            "tr",
            {},
            ...row.map((cell, cIdx) =>
              h(
                rIdx === 0 ? "th" : "td",
                {},
                wrapField(cell, {
                  placeholder: rIdx === 0 ? `Col ${cIdx + 1}` : "",
                  oninput: (e) => {
                    block.rows[rIdx][cIdx] = e.target.value;
                    scheduleSave();
                  },
                }),
              ),
            ),
          ),
        ),
      );
      container.replaceChildren(
        h("div", { class: "notes-table-wrap" }, tbl),
        h(
          "div",
          { class: "notes-block-subactions" },
          h(
            "button",
            {
              class: "notes-mini-btn",
              type: "button",
              onclick: () => {
                block.rows.push(Array(cols).fill(""));
                drawTable();
                scheduleSave();
              },
            },
            "+ Row",
          ),
          h(
            "button",
            {
              class: "notes-mini-btn",
              type: "button",
              disabled: rows.length <= 1,
              onclick: () => {
                if (block.rows.length > 1) {
                  block.rows.pop();
                  drawTable();
                  scheduleSave();
                }
              },
            },
            "- Row",
          ),
          h(
            "button",
            {
              class: "notes-mini-btn",
              type: "button",
              onclick: () => {
                block.rows.forEach((r, idx) => r.push(idx === 0 ? `Column ${r.length + 1}` : ""));
                drawTable();
                scheduleSave();
              },
            },
            "+ Col",
          ),
          h(
            "button",
            {
              class: "notes-mini-btn",
              type: "button",
              disabled: cols <= 1,
              onclick: () => {
                if (cols > 1) {
                  block.rows.forEach((r) => r.pop());
                  drawTable();
                  scheduleSave();
                }
              },
            },
            "- Col",
          ),
        ),
      );
    };
    drawTable();
    return container;
  }

  function renderStyleSelect(block) {
    if (block.type === "text") {
      return ctx.uiSelect({
        class: "notes-style-sel",
        ariaLabel: "Text style",
        value: block.style || "text",
        options: [
          { value: "text", label: "Text" },
          { value: "h1", label: "Heading 1" },
          { value: "h2", label: "Heading 2" },
        ],
        onchange: (e) => {
          block.style = e.value;
          drawEditor();
          scheduleSave();
        },
      });
    }
    if (block.type === "list") {
      return ctx.uiSelect({
        class: "notes-style-sel",
        ariaLabel: "List style",
        value: block.style || "bullet",
        options: [
          { value: "bullet", label: "Bullet" },
          { value: "numbered", label: "Numbered" },
          { value: "toggle", label: "Toggle" },
        ],
        onchange: (e) => {
          block.style = e.value;
          drawEditor();
          scheduleSave();
        },
      });
    }
    return null;
  }

  function drawEditor(focusTitle = false) {
    if (!activePage) {
      editor.replaceChildren(
        h("div", { class: "app-empty" }, "Select a page or create a new one."),
      );
      return;
    }

    const titleInput = wrapField(activePage.title, {
      class: "notes-title",
      placeholder: "Page title",
      "aria-label": "Page title",
      oninput: (e) => {
        activePage.title = e.target.value;
        scheduleSave();
      },
      onblur: () => {
        if (!activePage.title.trim()) {
          activePage.title = "Untitled";
          titleInput.value = "Untitled";
        }
        flushSave();
      },
    });

    const blocksWrap = h(
      "div",
      { class: "notes-blocks" },
      ...(activePage.blocks.length
        ? activePage.blocks.map((block, idx) => {
            let allowDrag = false;
            const blockEl = h(
              "div",
              {
                class: "notes-block",
                "data-id": block.id,
                draggable: "true",
                ondragstart: (e) => {
                  const tag = e.target?.tagName;
                  if (!allowDrag && (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT")) {
                    e.preventDefault();
                    return;
                  }
                  dragIdx = idx;
                  e.dataTransfer.effectAllowed = "move";
                  e.dataTransfer.setData("text/plain", String(idx));
                  blockEl.classList.add("dragging");
                },
                ondragover: (e) => {
                  if (dragIdx === null || dragIdx === idx) return;
                  e.preventDefault();
                  e.dataTransfer.dropEffect = "move";
                  const rect = blockEl.getBoundingClientRect();
                  const before = e.clientY < rect.top + rect.height / 2;
                  clearDropMarks();
                  blockEl.classList.add(before ? "drop-before" : "drop-after");
                },
                ondragleave: (e) => {
                  if (!blockEl.contains(e.relatedTarget)) {
                    blockEl.classList.remove("drop-before", "drop-after");
                  }
                },
                ondrop: (e) => {
                  if (dragIdx === null) return;
                  e.preventDefault();
                  const rect = blockEl.getBoundingClientRect();
                  const before = e.clientY < rect.top + rect.height / 2;
                  const from = dragIdx;
                  dragIdx = null;
                  clearDropMarks();
                  let target = before ? idx : idx + 1;
                  if (from < target) target -= 1;
                  reorderBlock(from, target);
                },
                ondragend: () => {
                  allowDrag = false;
                  dragIdx = null;
                  blockEl.classList.remove("dragging");
                  clearDropMarks();
                },
              },
              h(
                "button",
                {
                  class: "notes-drag-handle",
                  type: "button",
                  title: "Drag to reorder",
                  "aria-label": "Drag to reorder",
                  onpointerdown: () => {
                    allowDrag = true;
                  },
                  onpointerup: () => {
                    allowDrag = false;
                  },
                },
                icon("grip", 13),
              ),
              h(
                "div",
                { class: "notes-block-bar" },
                renderStyleSelect(block),
                h(
                  "button",
                  {
                    class: "notes-mini-btn",
                    type: "button",
                    title: "Move up",
                    disabled: idx === 0,
                    onclick: () => moveBlock(idx, -1),
                  },
                  "↑",
                ),
                h(
                  "button",
                  {
                    class: "notes-mini-btn",
                    type: "button",
                    title: "Move down",
                    disabled: idx === activePage.blocks.length - 1,
                    onclick: () => moveBlock(idx, 1),
                  },
                  "↓",
                ),
                h(
                  "button",
                  {
                    class: "notes-mini-btn",
                    type: "button",
                    title: "Delete block",
                    onclick: () => removeBlock(idx),
                  },
                  "×",
                ),
              ),
              renderBlockBody(block),
            );
            return blockEl;
          })
        : [
            h(
              "div",
              { class: "app-empty", style: { padding: "18px 8px" } },
              "Empty page. Insert text, a list, a toggle list, or a table above.",
            ),
          ]),
    );

    editor.replaceChildren(
      h(
        "div",
        { class: "notes-head" },
        h(
          "button",
          {
            type: "button",
            class: "pane-back-btn",
            title: "Back",
            "aria-label": "Back",
            onclick: () => selectPage(null),
          },
          "←",
        ),
        titleInput,
        h("button", { type: "button", class: "notes-mini-btn", title: "Reference this page in chat", onclick: () => ctx.reference?.() }, "Ask AI"),
        h("span", { class: "notes-status" }, "Saved"),
        h("button", {
          type: "button",
          class: "icon-btn",
          title: "Close page",
          "aria-label": "Close page",
          onclick: () => selectPage(null),
        }, icon("x", 14)),
      ),
      h(
        "div",
        { class: "notes-insert-bar" },
        h("button", { type: "button", onclick: () => insertBlock("text", "text") }, "+ Text"),
        h("button", { type: "button", onclick: () => insertBlock("list", "bullet") }, "+ List"),
        h("button", { type: "button", onclick: () => insertBlock("table") }, "+ Table"),
      ),
      blocksWrap,
    );

    if (focusTitle) {
      titleInput.focus();
      titleInput.select();
    }
  }

  async function loadPages(reloadActive = true) {
    try {
      pages = await ctx.call("list_pages");
    } catch (e) {
      ctx.toast(e.message, true);
      pages = [];
    }
    if (selectedId && !pages.some((p) => p.id === selectedId)) {
      selectedId = null;
      activePage = null;
      mainBox.classList.remove("has-detail");
    }
    drawList();
    if (reloadActive && selectedId) {
      try {
        activePage = await ctx.call("read_page", { page: selectedId });
        mainBox.classList.add("has-detail");
      } catch {
        activePage = null;
      }
      drawEditor();
    } else if (!selectedId) {
      drawEditor();
    }
  }

  ctx.on("server:app_data", (m) => {
    if (m.app === "notes" && pendingLocalSaves === 0) loadPages();
  });
  ctx.on("server:undone", () => loadPages());
  ctx.onClose(() => {
    if (saveTimer) clearTimeout(saveTimer);
  });
  ctx.expose({
    refresh: () => loadPages(),
    current: () => (activePage ? `the note page "${activePage.title}"` : ""),
    context: () => (activePage ? { label: activePage.title, detail: `page_id=${activePage.id}, title=${activePage.title}, blocks=${activePage.blocks.length}` } : null),
    navigate: (params) => selectPage(params.page || null),
  });
  loadPages();
}
