// Renders the layout tree (splits, tab groups, panels, floating panels, a maximised panel) and lets the owner resize and drag panels.

import { api } from "./api.js";
import * as commands from "./commands.js";
import { h, clear, icon } from "./dom.js";
import * as panels from "./panels.js";
import { state, emit, on } from "./store.js";

let root = null;
let dragCleanup = null;
const flipTimers = new WeakMap();

function clearFlip(el) {
  const tid = flipTimers.get(el);
  if (tid) { clearTimeout(tid); flipTimers.delete(el); }
  el.style.transition = "";
  el.style.transform = "";
  el.style.willChange = "";
}

function animateFlip(el, prev, next) {
  const dx = prev.left - next.left;
  const dy = prev.top - next.top;
  if (Math.abs(dx) < 2 && Math.abs(dy) < 2) return;   // only moves glide: scaling to a new size would squash the text
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
  el.style.willChange = "transform";
  el.style.transition = "none";
  el.style.transform = `translate(${dx}px, ${dy}px)`;
  void el.getBoundingClientRect();
  requestAnimationFrame(() => {
    if (!el.isConnected) return;
    el.style.transition = "transform 220ms cubic-bezier(0.22, 1, 0.36, 1)";
    el.style.transform = "none";
  });
  const done = () => {
    clearFlip(el);
    el.removeEventListener("transitionend", onEnd);
  };
  const onEnd = (e) => { if (e.target === el && e.propertyName === "transform") done(); };
  el.addEventListener("transitionend", onEnd);
  flipTimers.set(el, setTimeout(done, 260));
}

const narrow = window.matchMedia("(max-width: 720px)");
let compactActive = null;   // the panel shown on a narrow screen; never saved

export const isCompact = () => narrow.matches;

// The narrowest each part of the layout stays usable at.
function minWidth(node) {
  if (node.type === "panel") return node.app === "chat" ? 340 : 260;
  if (!node.children?.length) return 0;
  const widths = node.children.map(minWidth);
  if (node.type !== "split" || node.dir !== "row") return Math.max(...widths);
  return widths.reduce((a, b) => a + b, 0) + 7 * (widths.length - 1);
}

/** Where a newly opened panel goes: beside the others if it fits, else as a tab (never over the chat if avoidable). */
export function placeForNew(app) {
  const docked = leaves({ root: state.layout.root, floating: [] });
  if (!docked.length) return { where: "right" };
  const need = minWidth(state.layout.root) + 7 + minWidth({ type: "panel", app });
  if (need <= root.clientWidth - 16) return { where: "right" };
  const host = [...docked].reverse().find((l) => l.app !== "chat") || docked[0];
  return { where: "tab", of: host.id };
}

export function mountLayout(el) {
  root = el;
  root.addEventListener("dblclick", toggleMaximize);
  root.addEventListener("pointerdown", holdRedraw, true);
  root.addEventListener("contextmenu", openPanelMenu);
  root.addEventListener("auxclick", closeOnMiddleClick);
  // Stops middle-button autoscroll on tabs and the bars they sit in, and the right button selecting the header's text.
  root.addEventListener("mousedown", (e) => {
    if ((e.button === 1 && e.target.closest(".panel-head, .chat-header, .code-tabs"))
      || (e.button === 2 && e.target.closest(".panel-head, .chat-header") && !e.target.closest("input, select, textarea, a"))) e.preventDefault();
  });
  narrow.addEventListener("change", () => {
    document.body.classList.remove("show-sidebar");
    if (state.layout) render(state.layout, true);
  });
  on("panel-focus", (id) => {
    const inst = panels.all().get(id);
    if (!inst) return;
    if (isCompact() && inst.el.classList.contains("tab-hidden")) { showers.get(inst.el.closest(".tabs"))?.(id); emit("layout-rendered"); }
    else if (!isCompact()) {
      const scroller = inst.el.closest(".workspace > .split");
      if (!scroller) return;
      const r = inst.el.getBoundingClientRect(), s = scroller.getBoundingClientRect();
      if (r.left < s.left) scroller.scrollLeft -= s.left - r.left;
      else if (r.right > s.right) scroller.scrollLeft += Math.min(r.right - s.right, r.left - s.left);
    }
  });
}

function greeting() {
  const hr = new Date().getHours();
  if (hr < 12) return "Good morning";
  if (hr < 17) return "Good afternoon";
  return "Good evening";
}

function emptyWorkspaceEl() {
  const promptInput = h("input", {
    type: "text",
    class: "home-prompt-input",
    placeholder: "Ask Atomic anything…",
    "aria-label": "Ask Atomic",
    onkeydown: (e) => {
      if (e.key === "Enter" && promptInput.value.trim()) {
        e.preventDefault();
        const text = promptInput.value.trim();
        promptInput.value = "";
        emit("ask-in-chat", text);
      }
    },
  });
  const submitPrompt = () => {
    const text = promptInput.value.trim();
    if (text) {
      promptInput.value = "";
      emit("ask-in-chat", text);
    } else {
      emit("show-chat");
    }
  };
  const panelIds = Object.keys(state.panels || {}).sort((a, b) => (a === "chat" ? -1 : b === "chat" ? 1 : panels.appInfo(a).name.localeCompare(panels.appInfo(b).name)));
  const savedLayouts = state.layouts || [];
  const presets = [
    ["Today", "What needs you, and chat"],
    ["Writing", "Notes beside chat"],
    ["Triage", "Mail, calendar, to-dos"],
    ["Dashboard", "Your day at a glance"],
  ];

  return h("div", { class: "workspace-empty" },
    h("div", { class: "home-screen" },
      h("div", { class: "home-head" },
        h("h2", {}, greeting()),
        h("p", { class: "home-sub" }, "Start a thread, open a panel, or jump into a layout.")),
      h("div", { class: "home-prompt" },
        promptInput,
        h("button", { type: "button", class: "primary home-send", title: "Open Chat", "aria-label": "Open Chat", onclick: submitPrompt }, icon("send", 14))),
      panelIds.length ? h("div", { class: "home-section" },
        h("div", { class: "home-label" }, "Panels"),
        h("div", { class: "home-apps" }, ...panelIds.map((id) => {
          const info = panels.appInfo(id);
          return h("button", {
            type: "button",
            class: `home-app${id === "chat" ? " is-chat" : ""}`,
            onclick: () => (id === "chat" ? emit("show-chat") : emit("open-app", id)),
          }, icon(info.icon, 16), h("span", {}, info.name));
        }))) : null,
      h("div", { class: "home-section" },
        h("div", { class: "home-label" }, "Layouts"),
        h("div", { class: "home-layouts" },
          ...savedLayouts.map((l) => h("button", {
            type: "button",
            class: "home-layout-chip",
            onclick: () => api.post("/api/layouts", { open: l.name }).catch((e) => emit("toast", { text: e.message, error: true })),
          }, icon("layers", 13), l.name)),
          ...presets.map(([name, hint]) => h("button", {
            type: "button",
            class: "home-layout-chip",
            title: hint,
            onclick: () => commands.run(`layout.preset_${name.toLowerCase()}`),
          }, name))))));
}

// A narrow screen shows every panel as one set of tabs. The saved layout is left alone.
function compactEl(lay, opened) {
  const all = leaves(lay);
  if (!all.length) {
    compactActive = state.focus = null;
    return emptyWorkspaceEl();
  }
  if (opened) compactActive = opened;
  let active = all.findIndex((l) => l.id === compactActive);
  if (active < 0) active = Math.max(0, all.findIndex((l) => l.app === "chat"));
  const bar = h("div", { class: "panel-head tabbar" });
  const body = h("div", { class: "tabs-body" });
  all.forEach((leaf) => {
    const info = panels.appInfo(leaf.app);
    bar.append(h("button", { class: "tab", "data-panel": leaf.id, onclick: () => emit("panel-focus", leaf.id) },
      icon(info.icon, 14), info.name,
      h("span", { class: "tab-x", role: "button", title: `Close ${info.name} tab`,
        onclick: (e) => { e.stopPropagation(); commands.run("panel.close", { panel: leaf.id }).catch((err) => emit("toast", { text: err.message, error: true })); } }, icon("x", 11))));
    body.append(panels.get(leaf).el);
  });
  const tools = (leaf) => [h("button", { class: "icon-btn tab-add split-tab-btn", title: "New tab",
    onclick: () => commands.run("panel.split_tab", { panel: leaf.id }).catch((e) => emit("toast", { text: e.message, error: true })) }, icon("plus", 14)),
    h("span", { class: "grow" }),
    leaf.app === "chat" ? h("button", { class: "icon-btn chat-new-tab-btn", title: "New conversation", "aria-label": "New conversation",
      onclick: () => commands.run("chat.new") }, icon("edit", 14)) : null,
    panels.moreMenu(leaf.id, leaf.app)];
  const box = h("div", { class: "tabs compact" }, bar, body);
  const show = tabShower(box, all, tools);
  showers.set(box, (id) => { compactActive = state.focus = id; show(id); });
  showers.get(box)(all[active].id);
  return box;
}

function splitEl(node, path) {
  const box = h("div", { class: `split split-${node.dir}`, "data-path": path.join(".") });
  node.children.forEach((child, i) => {
    if (i > 0) box.append(gutter(box, node, path, i));
    const cell = h("div", { class: "cell", style: { flex: `${node.sizes[i]} 1 0`, minWidth: `${minWidth(child)}px` } }, build(child, [...path, i]));
    box.append(cell);
  });
  return box;
}

function gutter(box, node, path, i) {
  const g = h("div", { class: `gutter gutter-${node.dir}` });
  g.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    g.setPointerCapture(e.pointerId);
    holdSelection();
    const cells = [...box.children].filter((c) => c.classList.contains("cell"));
    const a = cells[i - 1], b = cells[i];
    const horiz = node.dir === "row";
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    const total = horiz ? ra.width + rb.width : ra.height + rb.height;
    const start = horiz ? e.clientX : e.clientY;
    const shareTotal = node.sizes[i - 1] + node.sizes[i];
    const sizeA = horiz ? ra.width : ra.height;
    let sizes = node.sizes.slice();
    const move = (ev) => {
      const d = (horiz ? ev.clientX : ev.clientY) - start;
      const lo = horiz ? Math.min(0.5, parseFloat(a.style.minWidth) / total) : 0.08;
      const hi = horiz ? Math.max(0.5, 1 - parseFloat(b.style.minWidth) / total) : 0.92;
      const fa = Math.min(Math.max((sizeA + d) / total, lo), hi);
      sizes[i - 1] = shareTotal * fa;
      sizes[i] = shareTotal * (1 - fa);
      a.style.flex = `${sizes[i - 1]} 1 0`;
      b.style.flex = `${sizes[i]} 1 0`;
    };
    const up = () => {
      g.removeEventListener("pointermove", move);
      g.removeEventListener("pointerup", up);
      g.removeEventListener("pointercancel", up);
      api.post("/api/layout/op", { op: "sizes", args: { path, sizes } }).catch((err) => emit("toast", { text: err.message, error: true }));
    };
    g.addEventListener("pointermove", move);
    g.addEventListener("pointerup", up);
    g.addEventListener("pointercancel", up);
  });
  return g;
}

const DROP_LABELS = { tab: "Add as tab", left: "Split left", right: "Split right", top: "Split above", bottom: "Split below", floating: "Float" };

function dockedTarget(x, y, dragId, floatZone, dragGroupSet = null) {
  const isSelf = (id) => (dragGroupSet ? dragGroupSet.has(id) : id === dragId);
  if (floatZone) {
    const fr = floatZone.getBoundingClientRect();
    if (x >= fr.left && x <= fr.right && y >= fr.top && y <= fr.bottom) {
      return { where: "floating", rect: fr };
    }
  }
  const els = document.elementsFromPoint(x, y);
  for (const el of els) {
    if (el.closest(".floating")) continue;
    const tabBtn = el.closest(".tab[data-panel]");
    if (tabBtn && !isSelf(tabBtn.dataset.panel)) {
      const bar = tabBtn.closest(".tabs");
      const r = (bar || tabBtn).getBoundingClientRect();
      return { where: "tab", of: tabBtn.dataset.panel, rect: r };
    }
    const tabBar = el.closest(".tabbar");
    if (tabBar) {
      const active = tabBar.querySelector(".tab.active[data-panel]") || tabBar.querySelector(".tab[data-panel]");
      if (active && !isSelf(active.dataset.panel)) {
        return { where: "tab", of: active.dataset.panel, rect: tabBar.closest(".tabs").getBoundingClientRect() };
      }
    }
    const panel = el.closest(".panel[data-panel]");
    if (panel && !isSelf(panel.dataset.panel)) {
      const r = panel.getBoundingClientRect();
      const rx = (x - r.left) / Math.max(1, r.width);
      const ry = (y - r.top) / Math.max(1, r.height);
      if (rx > 0.25 && rx < 0.75 && ry > 0.25 && ry < 0.75) {
        return { where: "tab", of: panel.dataset.panel, rect: r };
      }
      const dists = [
        ["left", rx, { left: r.left, top: r.top, width: r.width * 0.5, height: r.height }],
        ["right", 1 - rx, { left: r.left + r.width * 0.5, top: r.top, width: r.width * 0.5, height: r.height }],
        ["top", ry, { left: r.left, top: r.top, width: r.width, height: r.height * 0.5 }],
        ["bottom", 1 - ry, { left: r.left, top: r.top + r.height * 0.5, width: r.width, height: r.height * 0.5 }],
      ];
      dists.sort((a, b) => a[1] - b[1]);
      return { where: dists[0][0], of: panel.dataset.panel, rect: dists[0][2] };
    }
  }
  return null;
}

// While a panel is dragged or resized, the pointer must not select the text it passes over.
function holdSelection() {
  const done = () => {
    document.body.classList.remove("no-select");
    document.removeEventListener("pointerup", done);
    document.removeEventListener("pointercancel", done);
  };
  document.body.classList.add("no-select");
  document.getSelection()?.removeAllRanges();
  document.addEventListener("pointerup", done);
  document.addEventListener("pointercancel", done);
}

/** The panel a header element stands for: the tab itself, else the header's active tab. */
function headPanelId(el, head) {
  return (el.closest(".tab[data-panel]") || head.querySelector(".tab.active[data-panel]") || head.closest("[data-panel]"))?.dataset.panel;
}

/** Right-clicking a panel's header or a tab opens that panel's ⋯ menu. The panel body keeps the browser's menu. */
function openPanelMenu(e) {
  const head = e.target.closest(".panel-head, .chat-header");
  if (!head || e.target.closest("input, select, textarea, a")) return;
  const id = headPanelId(e.target, head);
  const inst = panels.all().get(id);
  if (!inst) return;
  e.preventDefault();
  panels.moreMenu(id, inst.app).openAt(e.clientX, e.clientY);
}

function closeOnMiddleClick(e) {
  const tab = e.target.closest(".panel-head .tab");
  if (e.button !== 1 || !tab) return;
  e.preventDefault();
  commands.run("panel.close", { panel: headPanelId(tab, tab.closest(".panel-head")) }).catch((err) => emit("toast", { text: err.message, error: true }));
}

/** Double-clicking a panel's header or a tab maximises it, or restores the layout. */
function toggleMaximize(e) {
  const head = e.target.closest(".panel-head");
  if (!head || isCompact() || e.target.closest(".icon-btn, .tab-x, input, select, textarea")) return;
  const id = headPanelId(e.target, head);
  if (!id) return;
  api.post("/api/layout/op", { op: "maximize", args: { panel: state.layout.maximized ? null : id } })
    .then((r) => applyLayout(r))
    .catch((err) => emit("toast", { text: err.message, error: true }));
}

function attachDockDrag(handle, panelId, panelApp, { isTab = false, groupIds = null, tabCount = 0, onDropTabSwitchSkip = null } = {}) {
  const isGroup = Array.isArray(groupIds) && groupIds.length > 1;
  const dragGroupSet = isGroup ? new Set(groupIds) : null;
  handle.onpointerdown = (e) => {
    if (e.button !== 0 || (!isTab && e.target.closest("button, input, select, textarea, a"))) return;
    holdSelection();
    const sx = e.clientX, sy = e.clientY;
    let dragging = false;
    let ghost = null, preview = null, floatZone = null, target = null, order = null;
    const bar = isTab ? handle.closest(".tabbar") : null;
    const label = isGroup ? `panel (${tabCount} tabs)` : panels.appInfo(panelApp).name;

    const cleanup = () => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", up);
      document.removeEventListener("pointercancel", up);
      ghost?.remove();
      preview?.remove();
      floatZone?.remove();
      dragCleanup = null;
    };

    const move = (ev) => {
      if (!dragging) {
        if (Math.hypot(ev.clientX - sx, ev.clientY - sy) < 6) return;
        dragging = true;
        if (onDropTabSwitchSkip) onDropTabSwitchSkip();
        ghost = h("div", { class: "drag-ghost" }, `Move ${label}`);
        preview = h("div", { class: "drop-preview" });
        const docked = leaves({ root: state.layout.root, floating: [] });
        const canFloat = !isGroup && docked.length > 1;
        if (canFloat) floatZone = h("div", { class: "drop-float" }, "Drop here to float");
        document.body.append(ghost, preview);
        if (floatZone) root.append(floatZone);
        dragCleanup = cleanup;
      }
      ghost.style.left = `${Math.min(ev.clientX + 12, innerWidth - ghost.offsetWidth - 8)}px`;
      ghost.style.top = `${Math.min(ev.clientY + 12, innerHeight - ghost.offsetHeight - 8)}px`;
      // Inside its own tab bar a tab is reordered: it follows the pointer and the others slide aside.
      const br = bar?.getBoundingClientRect();
      if (br && ev.clientX > br.left && ev.clientX < br.right && ev.clientY > br.top - 10 && ev.clientY < br.bottom + 10) {
        ghost.style.display = "none";
        preview.style.display = "none";
        floatZone?.classList.remove("active");
        target = { where: "reorder" };
        order = shiftTabs(bar, handle, ev.clientX - sx);
        return;
      }
      if (bar) { shiftTabs(bar); order = null; }
      ghost.style.display = "";
      target = dockedTarget(ev.clientX, ev.clientY, panelId, floatZone, dragGroupSet);
      if (target) {
        const rr = root.getBoundingClientRect();
        preview.style.display = "block";
        preview.dataset.label = DROP_LABELS[target.where];
        preview.style.left = `${target.rect.left - rr.left}px`;
        preview.style.top = `${target.rect.top - rr.top}px`;
        preview.style.width = `${target.rect.width}px`;
        preview.style.height = `${target.rect.height}px`;
        if (preview.parentNode !== root) root.append(preview);
      } else {
        preview.style.display = "none";
      }
      if (floatZone) floatZone.classList.toggle("active", target?.where === "floating");
    };

    const up = () => {
      const drop = target;
      const wasDragging = dragging;
      const shown = tabRects();   // where the tabs are on screen right now
      cleanup();
      if (wasDragging && drop?.where === "reorder" && order) {
        const p = order.indexOf(handle);
        const same = order.every((t, i) => t === [...bar.querySelectorAll(".tab[data-panel]")][i]);
        if (same) { shiftTabs(bar, null, 0, true); glideTabs(shown); return; }
        // The tabs stay where they are until the new layout replaces them, so nothing flickers.
        const after = p === order.length - 1;
        api.post("/api/layout/op", { op: "reorder_tab", args: { panel: panelId, of: order[after ? p - 1 : p + 1].dataset.panel, after } })
          .then((r) => { applyLayout(r); glideTabs(shown); })
          .catch((err) => { shiftTabs(bar, null, 0, true); emit("toast", { text: err.message, error: true }); });
        return;
      }
      if (bar) shiftTabs(bar, null, 0, true);
      if (!wasDragging || !drop) return;
      const op = isGroup ? "move_group" : "move";
      if (drop.where === "floating" && !isGroup) {
        api.post("/api/layout/op", { op: "move", args: { panel: panelId, where: "floating" } }).catch((err) => emit("toast", { text: err.message, error: true }));
      } else if (drop.of && !(isGroup ? dragGroupSet.has(drop.of) : drop.of === panelId)) {
        api.post("/api/layout/op", { op, args: { panel: panelId, where: drop.where, of: drop.of } }).catch((err) => emit("toast", { text: err.message, error: true }));
      }
    };

    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", up);
    document.addEventListener("pointercancel", up);
  };
}

// Tabs slide to their new places after a reorder instead of snapping (FLIP).
const tabRects = () => new Map([...document.querySelectorAll(".tabbar .tab[data-panel]")].map((t) => [t.dataset.panel, t.getBoundingClientRect()]));
/**
 * While `dragged` is held `dx` pixels from its place, the other tabs slide to leave a slot where it would land.
 * Returns the tabs in their new order. With no `dragged` every tab goes back to its place.
 */
function shiftTabs(bar, dragged, dx = 0, instant = false) {
  const tabs = [...bar.querySelectorAll(".tab[data-panel]")];
  const slide = instant ? "none" : "transform .22s cubic-bezier(.22,1,.36,1)";
  bar.classList.toggle("moving", !!dragged);
  for (const t of tabs) t.classList.toggle("held", t === dragged);
  if (!dragged) {
    for (const t of tabs) Object.assign(t.style, { transition: instant ? "none" : slide, transform: "", position: "", zIndex: "", boxShadow: "" });
    return tabs;
  }
  // offsetLeft ignores transforms, so tabs mid-slide measure the same as at rest and their transitions keep running.
  const others = tabs.filter((t) => t !== dragged);
  const lo = tabs[0].offsetLeft - dragged.offsetLeft;
  const last = tabs[tabs.length - 1];
  const hi = last.offsetLeft + last.offsetWidth - dragged.offsetLeft - dragged.offsetWidth;
  dx = Math.min(Math.max(dx, lo), hi);
  // A tab steps aside once the dragged one's leading edge passes its middle.
  const left = dragged.offsetLeft + dx, right = left + dragged.offsetWidth;
  const at = others.filter((t) => {
    const mid = t.offsetLeft + t.offsetWidth / 2;
    return t.offsetLeft > dragged.offsetLeft ? right > mid : left >= mid;
  }).length;
  const order = [...others.slice(0, at), dragged, ...others.slice(at)];
  const gap = tabs.length > 1 ? Math.max(0, tabs[1].offsetLeft - tabs[0].offsetLeft - tabs[0].offsetWidth) : 0;
  let x = tabs[0].offsetLeft;
  for (const t of order) {
    if (t !== dragged) {
      t.style.transition = slide;
      t.style.transform = x - t.offsetLeft ? `translateX(${x - t.offsetLeft}px)` : "";
    }
    x += t.offsetWidth + gap;
  }
  Object.assign(dragged.style, { transition: "none", transform: `translateX(${dx}px)`, position: "relative", zIndex: "5", boxShadow: "var(--shadow)" });
  return order;
}

function glideTabs(from) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  for (const t of document.querySelectorAll(".tabbar .tab[data-panel]")) {
    const was = from.get(t.dataset.panel);
    if (!was) continue;
    const dx = was.left - t.getBoundingClientRect().left;
    if (Math.abs(dx) <= 0.5) continue;
    const bar = t.closest(".tabbar");
    bar.classList.add("moving");
    t.animate([{ transform: `translateX(${dx}px)` }, { transform: "none" }], { duration: 320, easing: "cubic-bezier(.22,1,.36,1)" }).finished.then(() => bar.classList.remove("moving"), () => {});
  }
}

// Choosing a tab changes the strip in place. Built anew, its pill would start over and every panel would be moved.
const showers = new WeakMap();   // .tabs element -> show(panel id)
function tabShower(box, kids, tools) {
  const bar = box.firstChild;
  let shown = null, extras = [];
  const show = (id) => {
    const leaf = kids.find((l) => l.id === id);
    if (!leaf || id === shown) return;
    const inst = (x) => panels.all().get(x);
    if (shown) noteScrolls([inst(shown)]);
    for (const t of bar.querySelectorAll(":scope > .tab[data-panel]")) t.classList.toggle("active", t.dataset.panel === id);
    for (const l of kids) inst(l.id)?.el.classList.toggle("tab-hidden", l.id !== id);
    for (const x of extras) x.remove();
    extras = tools(leaf).filter(Boolean);
    bar.append(...extras);
    if (shown) restoreScrolls([inst(id)]);
    shown = id;
  };
  showers.set(box, show);
  return show;
}

// A click shows its tab at once and then tells the server. Layouts that arrive meanwhile wait for the last answer,
// or quick clicks would be undone by the reply to an earlier one.
let picking = 0, waiting = null, unpicked = null;
async function pickTab(id) {
  const lay = structuredClone(state.layout);
  const group = findTabGroup(lay.root, id);
  const i = group ? group.children.findIndex((c) => c.id === id) : -1;
  if (i < 0 || group.active === i) return;
  group.active = i;
  if (group.children.some((c) => c.id === lay.maximized)) lay.maximized = id;
  if (!picking) unpicked = state.layout;
  state.layout = lay;
  render(lay);
  picking++;
  try {
    const r = await api.post("/api/layout/op", { op: "tab", args: { panel: id } });
    if (!waiting || r.layout_rev >= waiting.layout_rev) waiting = r;
  } catch (err) {
    emit("toast", { text: err.message, error: true });
  }
  if (--picking) return;
  const r = waiting;
  waiting = null;
  if (r) applyLayout(r);
  else { state.layout = unpicked; render(unpicked); }
}

function tabsEl(node) {
  const bar = h("div", { class: "panel-head tabbar" },
    h("span", { class: "panel-grip", title: `Drag entire panel (${node.children.length} tabs)` }, icon("grip", 13)));
  const body = h("div", { class: "tabs-body" });
  node.children.forEach((leaf) => {
    const info = panels.appInfo(leaf.app);
    let skipClick = false;
    const closeTab = h("span", {
      class: "tab-x",
      role: "button",
      title: `Close ${info.name} tab`,
      onpointerdown: (e) => e.stopPropagation(),
      onclick: (e) => {
        e.stopPropagation();
        commands.run("panel.close", { panel: leaf.id }).catch((err) => emit("toast", { text: err.message, error: true }));
      },
    }, icon("x", 11));
    const btn = h("button", { class: "tab", "data-panel": leaf.id,
      onclick: () => { if (skipClick) { skipClick = false; return; } pickTab(leaf.id); emit("panel-focus", leaf.id); } },
      icon(info.icon, 14), info.name, closeTab);
    attachDockDrag(btn, leaf.id, leaf.app, { isTab: true, onDropTabSwitchSkip: () => { skipClick = true; } });
    bar.append(btn);
    body.append(panels.get(leaf).el);
  });
  const tools = (activeLeaf) => {
    attachDockDrag(bar, activeLeaf.id, activeLeaf.app, { groupIds: node.children.map((c) => c.id), tabCount: node.children.length });
    const btns = [
      h("button", { class: "icon-btn tab-add split-tab-btn", title: "New tab",
        onclick: () => commands.run("panel.split_tab", { panel: activeLeaf.id }).catch((e) => emit("toast", { text: e.message, error: true })) }, icon("plus", 14)),
      h("span", { class: "grow" }),
    ];
    if (activeLeaf.app !== "chat") {
      btns.push(h("button", {
        class: `icon-btn ref-panel-btn${panels.isPinned(activeLeaf.id) ? " active" : ""}`,
        "data-ref-panel": activeLeaf.id,
        title: panels.isPinned(activeLeaf.id) ? "Referenced in chat (click to remove)" : "Reference in chat",
        "aria-label": "Reference in chat",
        onclick: () => panels.togglePin(activeLeaf.id),
      }, icon("at", 14)));
    }
    btns.push(
      h("button", { class: "icon-btn split-right-btn", title: "Split horizontally (open right)",
        onclick: () => commands.run("panel.split_right", { panel: activeLeaf.id }).catch((e) => emit("toast", { text: e.message, error: true })) }, icon("split_right", 14)),
      h("button", { class: "icon-btn split-down-btn", title: "Split vertically (open below)",
        onclick: () => commands.run("panel.split_down", { panel: activeLeaf.id }).catch((e) => emit("toast", { text: e.message, error: true })) }, icon("split_down", 14)),
      h("button", { class: "icon-btn", title: "Maximise",
        onclick: () => commands.run("panel.maximize", { panel: activeLeaf.id }) }, icon("max", 14)),
      h("button", { class: "icon-btn panel-close-btn", title: "Close panel and all tabs",
        onclick: () => commands.run("panel.close_group", { panel: activeLeaf.id }).catch((e) => emit("toast", { text: e.message, error: true })) }, icon("x", 14)),
    );
    btns.splice(2, 0, panels.moreMenu(activeLeaf.id, activeLeaf.app));
    return btns;
  };
  const box = h("div", { class: "tabs" }, bar, body);
  tabShower(box, node.children, tools)((node.children[node.active] || node.children[0]).id);
  return box;
}

function bindPanelDrag(inst, leaf) {
  const head = inst.el.querySelector(".panel-head");
  if (head) attachDockDrag(head, leaf.id, leaf.app);
  if (leaf.app === "chat") {
    const ch = inst.el.querySelector(".chat-header");
    if (ch) attachDockDrag(ch, leaf.id, leaf.app);
  }
}

function build(node, path) {
  if (node.type === "split") return splitEl(node, path);
  if (node.type === "tabs") return tabsEl(node);
  const inst = panels.get(node);
  inst.el.classList.remove("tab-hidden");
  bindPanelDrag(inst, node);
  return inst.el;
}

function floating(f) {
  const inst = panels.get(f.panel);
  inst.el.classList.remove("tab-hidden");
  const box = h("div", { class: "floating", "data-panel": f.panel.id, style: { left: `${f.x}px`, top: `${f.y}px`, width: `${f.w}px`, height: `${f.h}px` } }, inst.el);
  const head = inst.el.querySelector(".panel-head");
  if (head) {
    head.onpointerdown = (e) => {
      if (e.button !== 0 || e.target.closest("button, input, select, textarea, a")) return;
      holdSelection();
      const sx = e.clientX - box.offsetLeft, sy = e.clientY - box.offsetTop;
      const startX = e.clientX, startY = e.clientY;
      let preview = h("div", { class: "drop-preview" });
      let target = null;
      const move = (ev) => {
        // Enough of the header stays inside the workspace to take hold of again.
        const nx = Math.min(Math.max(0, ev.clientX - sx), root.clientWidth - 120);
        const ny = Math.min(Math.max(0, ev.clientY - sy), root.clientHeight - 40);
        box.style.left = `${nx}px`;
        box.style.top = `${ny}px`;
        if (Math.hypot(ev.clientX - startX, ev.clientY - startY) < 6) return;
        const rr = root.getBoundingClientRect();
        const atEdge = ev.clientX - rr.left < 24 || rr.right - ev.clientX < 24 || ev.clientY - rr.top < 24 || rr.bottom - ev.clientY < 24;
        target = (ev.shiftKey || atEdge) ? dockedTarget(ev.clientX, ev.clientY, f.panel.id, null) : null;
        if (target) {
          preview.style.display = "block";
          preview.dataset.label = DROP_LABELS[target.where];
          preview.style.left = `${target.rect.left - rr.left}px`;
          preview.style.top = `${target.rect.top - rr.top}px`;
          preview.style.width = `${target.rect.width}px`;
          preview.style.height = `${target.rect.height}px`;
          if (preview.parentNode !== root) root.append(preview);
        } else {
          preview.style.display = "none";
        }
      };
      const up = () => {
        document.removeEventListener("pointermove", move);
        document.removeEventListener("pointerup", up);
        document.removeEventListener("pointercancel", up);
        preview.remove();
        if (target?.of) {
          api.post("/api/layout/op", { op: "move", args: { panel: f.panel.id, where: target.where, of: target.of } }).catch((err) => emit("toast", { text: err.message, error: true }));
        } else {
          const x = parseInt(box.style.left, 10) || 0;
          const y = parseInt(box.style.top, 10) || 0;
          if (x !== f.x || y !== f.y) {
            api.post("/api/layout/op", { op: "float_pos", args: { panel: f.panel.id, x, y } }).catch((err) => emit("toast", { text: err.message, error: true }));
          }
        }
      };
      document.addEventListener("pointermove", move);
      document.addEventListener("pointerup", up);
      document.addEventListener("pointercancel", up);
    };
  }
  return box;
}

// A browser forgets how far something was scrolled once it leaves the page, so it is noted here and put back.
// Kept per panel: one behind another tab stays out of the page until it is chosen.
const scrolls = new WeakMap();   // panel element -> [[element, top, left, was at the end]]

function noteScrolls(insts = panels.all().values()) {
  for (const { el } of insts) {
    if (!el.isConnected || !el.getClientRects().length) continue;   // hidden: keep what was noted before
    const found = [];
    for (const x of el.querySelectorAll("*")) {
      const down = x.scrollHeight - x.clientHeight;
      if (x.scrollTop || x.scrollLeft) found.push([x, x.scrollTop, x.scrollLeft, down - x.scrollTop < 2]);
    }
    scrolls.set(el, found);
  }
}

function restoreScrolls(insts = panels.all().values()) {
  for (const { el } of insts) {
    if (!el.isConnected || !el.getClientRects().length) continue;
    for (const [x, top, left, end] of scrolls.get(el) || []) {
      if (!el.contains(x)) continue;
      x.scrollTop = end ? x.scrollHeight : top;   // at the end stays at the end, even if more has arrived
      x.scrollLeft = left;
    }
  }
}

// What a redraw would change: everything but what each panel is showing. When only that differs (a page
// picked, a filter clicked), the panels are told and nothing is torn down, so no panel reloads.
let drawnShape = null;
// Sizes and floating positions are left out too: they change while a panel is dragged wider, and are applied in place
// (see fitSizes), because tearing the panels down would reload whatever they hold, such as a PDF's page.
const SIZE_KEYS = new Set(["params", "sizes", "x", "y", "w", "h"]);
const shapeOf = (lay, narrowNow) => JSON.stringify([lay, narrowNow], (k, v) => (SIZE_KEYS.has(k) ? undefined : v));

// The same without which tab is chosen. A maximised group stands for whichever of its tabs is maximised.
let drawnFrame = null;
function frameOf(lay, narrowNow) {
  const group = lay.maximized && findTabGroup(lay.root, lay.maximized);
  return JSON.stringify([{ ...lay, maximized: group ? group.children[0].id : lay.maximized }, narrowNow], (k, v) => (k === "active" || SIZE_KEYS.has(k) ? undefined : v));
}

function showChosenTabs(node) {
  if (node.type === "tabs") {
    const id = (node.children[node.active] || node.children[0]).id;
    const box = root.querySelector(`.tab[data-panel="${id}"]`)?.closest(".tabs");
    if (box) showers.get(box)?.(id);
  } else node.children?.forEach(showChosenTabs);
}

function fitSizes(lay) {
  const walk = (n, path) => {
    if (n.type !== "split") return;
    const box = root.querySelector(`.split[data-path="${path.join(".")}"]`);
    const cells = box ? [...box.children].filter((c) => c.classList.contains("cell")) : [];
    cells.forEach((c, i) => { if (n.sizes[i] != null) c.style.flex = `${n.sizes[i]} 1 0`; });
    n.children.forEach((c, i) => walk(c, [...path, i]));
  };
  if (!lay.maximized) walk(lay.root, []);
  for (const f of lay.floating) {
    const box = root.querySelector(`.floating[data-panel="${f.panel.id}"]`);
    if (box) Object.assign(box.style, { left: `${f.x}px`, top: `${f.y}px`, width: `${f.w}px`, height: `${f.h}px` });
  }
}

// force: the page itself changed what is shown (the narrow-screen tab), which the layout data cannot tell.
/** Shows a layout the server sent. Each change arrives twice, as the reply and as a live update, and a reply can come
 *  in after a newer change: that one is dropped, or it would put the old layout back. */
export function applyLayout(r) {
  if (!r?.layout || r.layout_rev < state.layout_rev) return;
  if (picking) {
    if (!waiting || r.layout_rev >= waiting.layout_rev) waiting = r;
    return;
  }
  state.layout = r.layout;
  state.layout_rev = r.layout_rev;
  if (tabHeld) redrawDue = true;
  else render(r.layout);
}

// A redraw replaces the tabs, and a press whose tab is gone never becomes a click. So it waits for the button to be let go.
let tabHeld = 0, presses = 0, redrawDue = false;   // tabHeld: which press, 0 for none
function holdRedraw(e) {
  if (e.button !== 0 || !e.target.closest(".panel-head .tab")) return;
  const press = tabHeld = ++presses;
  const release = () => {
    window.removeEventListener("pointerup", release, true);
    window.removeEventListener("pointercancel", release, true);
    setTimeout(() => {   // after the click and double-click
      if (tabHeld !== press) return;   // pressed again already
      tabHeld = 0;
      if (redrawDue) { redrawDue = false; render(state.layout); }
    });
  };
  window.addEventListener("pointerup", release, true);
  window.addEventListener("pointercancel", release, true);
}

export function render(lay, force = false) {
  if (!root || !lay) return;
  const shape = shapeOf(lay, isCompact()), frame = frameOf(lay, isCompact());
  if (!force && frame === drawnFrame && root.firstChild) {
    for (const leaf of leaves(lay)) panels.get(leaf);
    fitSizes(lay);
    if (shape !== drawnShape) {
      drawnShape = shape;
      if (!isCompact()) showChosenTabs(lay.root);
      emit("layout-rendered");
    }
    return;
  }
  drawnShape = shape;
  drawnFrame = frame;
  noteScrolls();
  draw(lay);
  restoreScrolls();
}

function draw(lay) {
  dragCleanup?.();
  const wasOpen = new Set();
  const prevRects = new Map();
  for (const [id, inst] of panels.all()) {
    wasOpen.add(id);
    clearFlip(inst.el);
    inst.el.classList.remove("panel-entering");
    if (inst.el.isConnected && !inst.el.classList.contains("tab-hidden")) {
      const r = inst.el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) prevRects.set(id, r);
    }
  }
  const keep = new Set();
  const walk = (n) => (n.type === "panel" ? keep.add(n.id) : n.children.forEach(walk));
  walk(lay.root);
  lay.floating.forEach((f) => keep.add(f.panel.id));
  for (const id of [...panels.all().keys()]) if (!keep.has(id)) panels.close(id);
  const scrolled = root.querySelector(":scope > .split")?.scrollLeft || 0;
  // Detach live panel elements first so building the new tree only moves them.
  for (const inst of panels.all().values()) inst.el.remove();
  clear(root);
  const open = leaves(lay);
  const finish = () => {
    for (const [id, inst] of panels.all()) {
      if (inst.el.classList.contains("tab-hidden")) continue;
      if (!wasOpen.has(id)) {
        inst.el.classList.add("panel-entering");
        setTimeout(() => inst.el.classList.remove("panel-entering"), 240);
      } else if (prevRects.has(id)) {
        animateFlip(inst.el, prevRects.get(id), inst.el.getBoundingClientRect());
      }
    }
    emit("layout-rendered");
  };
  if (isCompact()) {
    const opened = wasOpen.size ? leaves(lay).find((l) => !wasOpen.has(l.id))?.id : null;
    root.append(compactEl(lay, opened));
    emit("layout-rendered");
    return;
  }
  if (lay.maximized) {
    const tabGroup = findTabGroup(lay.root, lay.maximized);
    if (tabGroup) {
      const activeTab = tabGroup.children[tabGroup.active] || tabGroup.children[0];
      root.append(h("div", { class: "maximized" }, tabsEl(tabGroup)));
      if (!tabGroup.children.some((c) => c.id === state.focus) && activeTab) state.focus = activeTab.id;
      finish();
      return;
    }
    const leaf = findLeaf(lay, lay.maximized);
    if (leaf) {
      const inst = panels.get(leaf);
      inst.el.classList.remove("tab-hidden");
      root.append(h("div", { class: "maximized" }, inst.el));
      state.focus = leaf.id;
      finish();
      return;
    }
  }
  if (!open.length) {
    root.append(emptyWorkspaceEl());
    state.focus = null;
    finish();
    return;
  }
  root.append(build(lay.root, []));
  root.firstChild.scrollLeft = scrolled;
  for (const f of lay.floating) root.append(floating(f));
  if (!state.focus || !keep.has(state.focus)) state.focus = [...keep][0] ?? null;
  finish();
}

export function findTabGroup(node, id) {
  if (!node || node.type === "panel") return null;
  if (node.type === "tabs") return node.children.some((c) => c.id === id) ? node : null;
  for (const c of node.children) {
    const hit = findTabGroup(c, id);
    if (hit) return hit;
  }
  return null;
}

export function findLeaf(lay, id) {
  let found = null;
  const walk = (n) => {
    if (found) return;
    if (n.type === "panel") { if (n.id === id) found = n; } else n.children.forEach(walk);
  };
  walk(lay.root);
  return found || lay.floating.find((f) => f.panel.id === id)?.panel || null;
}

export function leaves(lay) {
  const out = [];
  const walk = (n) => (n.type === "panel" ? out.push(n) : n.children.forEach(walk));
  walk(lay.root);
  lay.floating.forEach((f) => out.push(f.panel));
  return out;
}
