// DOM helpers: h() builds elements, $ queries, esc() escapes text for the rare html: attribute.

/** h("div", {class: "x", onclick: fn}, "text", child) */
export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "html") el.innerHTML = v;
    else if (k === "style" && typeof v === "object") {
      for (const [sk, sv] of Object.entries(v)) {
        if (sv == null) continue;
        if (sk.startsWith("--")) el.style.setProperty(sk, sv);
        else el.style[sk] = sv;
      }
    }
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

export function clear(el) {
  while (el.firstChild) el.firstChild.remove();
  return el;
}

/** Small icon set as inline SVG paths (24x24, stroke). */
const ICONS = {
  chevron_up: "M6 15l6-6 6 6",
  format: "M4 6h16M4 10h10M4 14h16M4 18h10",
  folder_plus: "M3 6h6l2 2h10v11H3zM12 11v5M9.5 13.5h5",
  file: "M6 3h8l4 4v14H6zM14 3v5h4",
  code: "M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16",
  chat: "M4 5h16v11H8l-4 4z", bell: "M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 20a2 2 0 0 0 4 0", folder: "M3 6h6l2 2h10v11H3z",
  sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4",
  terminal: "M4 5h16v14H4zM7 9l3 3-3 3M12 15h5", mail: "M3 6h18v12H3zM3 6l9 7 9-7", calendar: "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4",
  github: "M9 19c-4 1-4-2-6-2m12 4v-3.5c0-1 .1-1.4-.5-2 2.8-.3 5.5-1.4 5.5-6a4.6 4.6 0 0 0-1.3-3.2 4.2 4.2 0 0 0-.1-3.2s-1-.3-3.4 1.3a11.6 11.6 0 0 0-6.2 0C6.6 2.8 5.6 3.1 5.6 3.1a4.2 4.2 0 0 0-.1 3.2A4.6 4.6 0 0 0 4.2 9.5c0 4.6 2.7 5.7 5.5 6-.6.6-.6 1.2-.5 2V21",
  globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18", clock: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 3",
  gear: "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM19 12l2-1-1-3-2 .2-1.3-1.3L17 5l-3-1-1 2h-2L10 4 7 5l.3 2L6 8.3 4 8l-1 3 2 1v0l-2 1 1 3 2-.2L7.3 17 7 19l3 1 1-2h2l1 2 3-1-.3-2 1.3-1.3 2 .3 1-3z",
  box: "M4 7l8-4 8 4v10l-8 4-8-4zM4 7l8 4 8-4M12 11v10", plus: "M12 5v14M5 12h14", x: "M6 6l12 12M18 6L6 18",
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-5-5", undo: "M9 14L4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3", stop: "M7 7h10v10H7z",
  max: "M4 4h6M4 4v6M20 4h-6M20 4v6M4 20h6M4 20v-6M20 20h-6M20 20v-6", plug: "M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4",
  menu: "M4 6h16M4 12h16M4 18h16", send: "M4 12l16-8-6 16-2-7z", voice: "M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4", mic: "M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3", mic_off: "M15 9.3V6a3 3 0 0 0-5.9-.7M9 9v2a3 3 0 0 0 5 2.2M5 11a7 7 0 0 0 11.5 5.3M19 11a7 7 0 0 1-.5 2.6M12 18v3M4 4l16 16", zap: "M13 3L4 14h7l-1 7 9-11h-7z", lock: "M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3", cloud: "M7 18a4 4 0 0 1-.5-8 6 6 0 0 1 11.5 1.5A3.5 3.5 0 0 1 17.5 18z",
  dock: "M4 5h16v14H4zM14 5v14",
  split_right: "M4 5h16v14H4zM12 5v14",
  split_down: "M4 5h16v14H4zM4 12h16",
  edit: "M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z",
  chevron_down: "M6 9l6 6 6-6",
  chevron_left: "M15 6l-6 6 6 6",
  chevron_right: "M9 6l6 6-6 6",
  check: "M5 13l4 4L19 7",
  copy: "M9 9h11v11H9zM5 15H4V4h11v1",
  more: "M5 12h.01M12 12h.01M19 12h.01",
  grip: "M9 6v.01M9 12v.01M9 18v.01M15 6v.01M15 12v.01M15 18v.01",
  at: "M16 12a4 4 0 1 1-4-4 4 4 0 0 1 4 4zm0 0v1.5a2.5 2.5 0 0 0 5 0V12a9 9 0 1 0-3.6 7.2",
  activity: "M3 12h4l3-8 4 16 3-8h4",
  refresh: "M21 12a9 9 0 1 1-2.64-6.36M21 3v6h-6",
  apps: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
  save: "M5 4h11l3 3v13H5zM9 4v5h6V4M8 20v-6h8v6",
  layers: "M12 3l9 4.5-9 4.5-9-4.5zM3 12l9 4.5 9-4.5M3 16.5L12 21l9-4.5",
  bot: "M5 8h14v11H5zM12 8V4M9 13h.01M15 13h.01M9 16h6M2 12v3M22 12v3",
  slack: "M10 3L8 21M16 3l-2 18M4 9h17M3 15h17",
  telegram: "M21 4L3 11l6 2.5L11 20l3-4 5 3.5zM9 13.5L21 4",
  pin: "M9 4h6l-1 6 3 3H7l3-3zM12 13v8",
  spark: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 15l.8 2.2 2.2.8-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z",
  trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
  slash: "M16 4L8 20",
  arrow_up: "M12 19V5M6 11l6-6 6 6",
  slides: "M3 4h18M5 4v11h14V4M12 15v3M8 21l4-3 4 3",
  sidebar: "M4 5h16v14H4zM9 5v14",
  shapes: "M12 3l4.5 7.5h-9zM4 14h6.5v6.5H4zM17 14a3.25 3.25 0 1 0 0 6.5 3.25 3.25 0 0 0 0-6.5z",
  cursor: "M5 4l14 6-6 2.5L10.5 19z",
  hand: "M8 12V6a1.5 1.5 0 0 1 3 0v5M11 11V4.5a1.5 1.5 0 0 1 3 0V11M14 11V6a1.5 1.5 0 0 1 3 0v8c0 4-2 7-5.5 7S7 19.500 5.500 17L3.700 13.800a1.400 1.400 0 0 1 2.400-1.400L8 15",
  rect: "M4 6h16v12H4z",
  ellipse: "M12 5c5 0 9 3.100 9 7s-4 7-9 7-9-3.100-9-7 4-7 9-7z",
  diamond: "M12 3l9 9-9 9-9-9z",
  triangle: "M12 4l9 16H3z",
  cylinder: "M5 6c0-1.700 3.100-3 7-3s7 1.300 7 3v12c0 1.700-3.100 3-7 3s-7-1.300-7-3zM5 6c0 1.700 3.100 3 7 3s7-1.300 7-3",
  arrow: "M5 19L19 5M10 5h9v9",
  line: "M5 19L19 5",
  text: "M5 7V5h14v2M12 5v14M9 19h6",
  eraser: "M9 19l-5-5L14 4l6 6-9 9zM8.500 9.500l6 6M9 19h11",
  redo: "M15 14l5-5-5-5M20 9H10a6 6 0 0 0 0 12h3",
  minus: "M5 12h14",
};

/** Clean geometric Atomic mark (24x24, monochrome currentColor). */
export function brandMark(size = 16) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", size);
  svg.setAttribute("height", size);
  svg.setAttribute("class", "brand-mark");
  svg.setAttribute("aria-hidden", "true");
  const core = document.createElementNS(ns, "circle");
  core.setAttribute("cx", "12");
  core.setAttribute("cy", "12");
  core.setAttribute("r", "2.4");
  core.setAttribute("fill", "currentColor");
  const g = document.createElementNS(ns, "g");
  g.setAttribute("fill", "none");
  g.setAttribute("stroke", "currentColor");
  g.setAttribute("stroke-width", "1.75");
  for (const rot of ["45 12 12", "-45 12 12"]) {
    const el = document.createElementNS(ns, "ellipse");
    el.setAttribute("cx", "12");
    el.setAttribute("cy", "12");
    el.setAttribute("rx", "9.5");
    el.setAttribute("ry", "3.8");
    el.setAttribute("transform", `rotate(${rot})`);
    g.append(el);
  }
  svg.append(g, core);
  return svg;
}

/** Keeps Tab / Shift+Tab cycling inside a modal container. */
export function trapFocus(container, e) {
  if (e.key !== "Tab") return;
  const sel = "a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), summary, [tabindex]:not([tabindex='-1'])";
  const stops = [...container.querySelectorAll(sel)].filter((x) => x.offsetWidth > 0 || x.offsetHeight > 0 || x.getClientRects().length > 0);
  if (!stops.length) { e.preventDefault(); return; }
  const first = stops[0];
  const last = stops[stops.length - 1];
  if (e.shiftKey && (document.activeElement === first || !container.contains(document.activeElement))) {
    e.preventDefault();
    last.focus();
  } else if (!e.shiftKey && (document.activeElement === last || !container.contains(document.activeElement))) {
    e.preventDefault();
    first.focus();
  }
}

export function icon(name, size = 16) {
  const d = ICONS[name] || ICONS.box;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", size);
  svg.setAttribute("height", size);
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", d);
  svg.append(p);
  return svg;
}

export function timeAgo(t) {
  const s = Date.now() / 1000 - t;
  if (s < 60) return "now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return new Date(t * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

/** Replace an element's children, skipping null and false. */
export function fill(el, ...children) {
  clear(el);
  for (const c of children.flat(Infinity)) if (c != null && c !== false) el.append(c);
  return el;
}

let activeMenu = null;

function closeMenu(immediate = false) {
  if (immediate) document.querySelectorAll(".ui-menu:not(.layout-pop)").forEach((x) => x.remove());
  if (!activeMenu) return;
  const { menu, trigger, cleanup } = activeMenu;
  activeMenu = null;
  cleanup();
  trigger.classList.remove("open");
  trigger.setAttribute("aria-expanded", "false");
  if (immediate) { menu.remove(); return; }
  menu.classList.add("closing");
  setTimeout(() => menu.remove(), 150);
}

export function closeMenus(immediate = false) {
  closeMenu(immediate);
}

/**
 * Custom frosted-glass dropdown menu replacing native browser <select>.
 * Supports both stateful value selection and action-menu mode (`actionLabel`).
 */
export function uiSelect(opts = {}) {
  let items = (opts.options || []).map((o) => (typeof o === "string" ? { value: o, label: o } : o));
  let curVal = opts.value ?? (opts.actionLabel ? "" : (items[0]?.value ?? ""));
  const actionLabel = opts.actionLabel || "";
  const placeholder = opts.placeholder || "Select…";
  const placement = opts.placement || "auto";

  const iconEl = opts.icon ? icon(opts.icon, opts.iconSize || 14) : null;
  const labelEl = opts.iconOnly ? null : h("span", { class: "ui-select-label" });
  const chevEl = opts.iconOnly ? null : icon("chevron_down", 12);
  if (chevEl) chevEl.classList.add("ui-select-chev");

  const btn = h("button", {
    type: "button",
    class: `ui-select${opts.iconOnly ? " ui-select-icon" : ""}${opts.class ? ` ${opts.class}` : ""}`,
    title: opts.title || undefined,
    "aria-label": opts.ariaLabel || undefined,
    "aria-haspopup": "listbox",
    "aria-expanded": "false",
    disabled: !!opts.disabled,
  }, iconEl, labelEl, chevEl);

  const syncLabel = () => {
    if (!labelEl) return;
    if (actionLabel) {
      labelEl.textContent = actionLabel;
      return;
    }
    const match = items.find((o) => o.value === curVal);
    labelEl.textContent = match ? match.label : (curVal || placeholder);
  };
  syncLabel();

  Object.defineProperty(btn, "value", {
    get() { return curVal; },
    set(v) { curVal = v ?? ""; syncLabel(); },
    configurable: true,
  });

  btn.setOptions = (nextOpts, nextVal) => {
    items = (nextOpts || []).map((o) => (typeof o === "string" ? { value: o, label: o } : o));
    if (nextVal !== undefined) curVal = nextVal ?? "";
    else if (!actionLabel && items.length && !items.some((o) => o.value === curVal)) curVal = items[0].value;
    syncLabel();
  };

  const openMenu = (at) => {
    if (btn.disabled || !items.length) return;
    if (activeMenu?.trigger === btn) { closeMenu(); return; }
    closeMenu(true);

    let hi = Math.max(0, items.findIndex((o) => o.value === curVal));
    const menu = h("div", { class: "ui-menu", role: "listbox" });

    const pick = (item) => {
      if (!actionLabel) {
        curVal = item.value;
        syncLabel();
      }
      closeMenu();
      btn.focus();
      const ev = new Event("change", { bubbles: true });
      btn.dispatchEvent(ev);
      if (opts.onchange) opts.onchange({ target: btn, value: item.value, item });
    };

    const rowEls = items.map((item, idx) => {
      const selected = !actionLabel && item.value === curVal;
      const row = h("button", {
        type: "button",
        role: "option",
        class: `ui-menu-item${selected ? " selected" : ""}${idx === hi ? " active" : ""}`,
        "data-value": item.value,
        "aria-selected": selected ? "true" : "false",
        onpointerenter: () => {
          hi = idx;
          rowEls.forEach((r, i) => r.classList.toggle("active", i === hi));
        },
        onclick: (e) => { e.stopPropagation(); pick(item); },
      },
      item.icon ? icon(item.icon, 14) : null,
      h("span", { class: "ui-menu-text" }, item.label),
      item.hint ? h("span", { class: "ui-menu-hint" }, item.hint) : null,
      selected ? icon("check", 13) : null);
      return row;
    });
    menu.append(...rowEls);
    document.body.append(menu);

    const tr = at ? { left: at.x, top: at.y, bottom: at.y, width: 0 } : btn.getBoundingClientRect();
    const mr = menu.getBoundingClientRect();
    const estH = Math.min(mr.height || items.length * 32 + 12, 320);
    const spaceBelow = window.innerHeight - tr.bottom;
    const spaceAbove = tr.top;
    const openUp = placement === "top" || (placement === "auto" && spaceBelow < estH + 14 && spaceAbove > spaceBelow);

    const maxW = window.innerWidth - 16;
    const width = Math.min(maxW, Math.max(tr.width, mr.width, 160));
    const left = Math.max(8, Math.min(tr.left, window.innerWidth - width - 8));
    menu.style.minWidth = `${Math.min(maxW, Math.max(tr.width, 160))}px`;
    menu.style.left = `${left}px`;
    if (openUp) {
      menu.classList.add("up");
      menu.style.bottom = `${Math.max(8, window.innerHeight - tr.top + 6)}px`;
      menu.style.maxHeight = `${Math.max(120, spaceAbove - 14)}px`;
    } else {
      menu.classList.add("down");
      menu.style.top = `${Math.min(window.innerHeight - 120, tr.bottom + 6)}px`;
      menu.style.maxHeight = `${Math.max(120, spaceBelow - 14)}px`;
    }

    btn.classList.add("open");
    btn.setAttribute("aria-expanded", "true");

    const onDown = (e) => {
      if (!menu.contains(e.target) && !btn.contains(e.target)) closeMenu();
    };
    const onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeMenu(); btn.focus(); }
      else if (e.key === "ArrowDown") {
        e.preventDefault();
        hi = (hi + 1) % rowEls.length;
        rowEls.forEach((r, i) => r.classList.toggle("active", i === hi));
        rowEls[hi]?.scrollIntoView({ block: "nearest" });
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        hi = (hi - 1 + rowEls.length) % rowEls.length;
        rowEls.forEach((r, i) => r.classList.toggle("active", i === hi));
        rowEls[hi]?.scrollIntoView({ block: "nearest" });
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (items[hi]) pick(items[hi]);
      } else if (e.key === "Tab") {
        closeMenu();
      }
    };
    const onResize = () => closeMenu(true);

    document.addEventListener("pointerdown", onDown, true);
    document.addEventListener("keydown", onKey, true);
    window.addEventListener("resize", onResize);
    activeMenu = {
      menu,
      trigger: btn,
      cleanup: () => {
        document.removeEventListener("pointerdown", onDown, true);
        document.removeEventListener("keydown", onKey, true);
        window.removeEventListener("resize", onResize);
      },
    };
  };

  btn.addEventListener("click", (e) => { e.stopPropagation(); openMenu(); });
  /** Open as a context menu at a point; the button need not be on screen. */
  btn.openAt = (x, y) => openMenu({ x, y });
  btn.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (activeMenu?.trigger !== btn) openMenu();
    }
  });

  return btn;
}

function showGlassDialog({ title, body, submitLabel = "OK", cancelLabel = "Cancel", danger = false, getValue = () => true, cancelValue = false, focusEl = null }) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (val) => {
      if (settled) return;
      settled = true;
      overlay.classList.add("closing");
      setTimeout(() => overlay.remove(), 170);
      resolve(val);
    };
    const form = h("form", {
      class: "ui-dialog",
      role: "dialog",
      "aria-modal": "true",
      onsubmit: (e) => { e.preventDefault(); finish(getValue()); },
    },
    h("div", { class: "ui-dialog-head" },
      h("strong", {}, title || "Confirm"),
      h("button", { type: "button", class: "icon-btn", title: "Close", onclick: () => finish(cancelValue) }, icon("x", 14))),
    body,
    h("div", { class: "ui-dialog-actions" },
      h("button", { type: "submit", class: danger ? "danger" : "primary" }, submitLabel),
      h("button", { type: "button", onclick: () => finish(cancelValue) }, cancelLabel)));

    const overlay = h("div", {
      class: "ui-dialog-overlay",
      onpointerdown: (e) => { if (e.target === overlay) finish(cancelValue); },
    }, form);
    form.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); finish(cancelValue); }
      else trapFocus(form, e);
    });
    document.body.append(overlay);
    requestAnimationFrame(() => (focusEl || form.querySelector("button[type='submit']"))?.focus());
  });
}

export function uiConfirm({ title = "Confirm", message = "", confirmLabel = "Confirm", cancelLabel = "Cancel", danger = false } = {}) {
  return showGlassDialog({
    title,
    body: h("p", { class: "ui-dialog-msg" }, message),
    submitLabel: confirmLabel,
    cancelLabel,
    danger,
    getValue: () => true,
    cancelValue: false,
  });
}

export function uiPrompt({ title = "Input", message = "", value = "", placeholder = "", confirmLabel = "Save", cancelLabel = "Cancel" } = {}) {
  const inp = h("input", { value, placeholder, class: "ui-dialog-input" });
  return showGlassDialog({
    title,
    body: h("div", { class: "ui-dialog-body" }, message ? h("p", { class: "ui-dialog-msg" }, message) : null, inp),
    submitLabel: confirmLabel,
    cancelLabel,
    getValue: () => inp.value,
    cancelValue: null,
    focusEl: inp,
  });
}

/** Placeholder rows while a list or view loads. Use tag "li" inside a list. */
export function skeleton(tag = "div", rows = 5) {
  const el = h(tag, { class: "skel", role: "status", "aria-label": "Loading" });
  for (let i = 0; i < rows; i++) el.append(h("div", { class: "skel-row" }, h("i"), h("i")));
  return el;
}
