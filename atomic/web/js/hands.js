// What live voice can do to the page: look, read, click, type, press keys and scroll, as the owner would.
// Requests the page makes afterwards are marked as voice's (api.js) until the owner clicks or types again, so the
// server asks for approval where it would ask the assistant.

import { setActor } from "./api.js";
import * as panels from "./panels.js";
import { hidePopup, popupOpen, showPopup } from "./popup.js";
import { state } from "./store.js";

const FIELD = "textarea, select, [contenteditable=''], [contenteditable=true], input:not([type=button], [type=submit], [type=checkbox], [type=radio], [type=file], [type=hidden], [type=image], [type=reset])";
const CONTROL = `${FIELD}, a[href], button, summary, input:not([type=hidden]), [role=button], [role=tab], [role=option], [role=menuitem], [role=checkbox], [role=switch], [role=link]`;
const DIALOG = "[role=dialog], .bar-overlay, .ui-menu";
const OURS = ".voice-ui";                                        // voice does not work its own controls
const OWNER_ONLY = "[data-card], [data-approval], .auto-btn";    // approving, and turning approvals off
const MAX_TEXT = 9000;
const isMac = navigator.platform.toUpperCase().includes("MAC");
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
const short = (s, n = 100) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

class Problem extends Error {}

const numbers = new WeakMap();   // element -> the number it was given
const numbered = new Map();      // number -> WeakRef(element)
let count = 0;
let lastField = null;            // where the cursor was, also after a click on the orb or a card

document.addEventListener("focusin", (e) => { if (e.target.matches?.(FIELD) && !e.target.closest(OURS)) lastField = e.target; }, true);
for (const kind of ["pointerdown", "keydown"]) window.addEventListener(kind, (e) => { if (e.isTrusted) setActor(false); }, true);

function numberOf(el) {
  if (!numbers.has(el)) { numbers.set(el, ++count); numbered.set(count, new WeakRef(el)); }
  return numbers.get(el);
}

const shown = (el) => el.isConnected && el.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && el.getClientRects().length > 0;

// The words beside a bare checkbox or field, when nothing names it properly.
function beside(el) {
  if (!el.matches("input, textarea, select")) return "";
  const next = el.type === "checkbox" || el.type === "radio" ? clean(el.nextSibling?.textContent) : "";
  if (next && next.length <= 80) return next;
  for (let up = el.parentElement, n = 0; up && n < 3; up = up.parentElement, n++) {
    const words = clean(up.innerText);
    if (words) return words.length <= 80 ? words : "";
  }
  return "";
}

const textOf = (el) => (el.matches(FIELD) ? "" : clean(el.innerText));

function labelOf(el) {
  return short(clean(el.getAttribute("aria-label")) || clean(el.labels?.[0]?.innerText) || textOf(el) || clean(el.title) || clean(el.placeholder)
    || beside(el) || clean(el.closest("[aria-label]")?.getAttribute("aria-label")) || el.type || el.tagName.toLowerCase());
}

// List rows and cards are often plain elements with a click handler: the pointer cursor gives them away.
function clickable(el, style) {
  if (el.matches(CONTROL)) return true;
  return style.cursor === "pointer" && getComputedStyle(el.parentElement).cursor !== "pointer" && !el.closest("label");
}

// Panels mark the tab, row or option in use in different ways.
const chosen = (el) => ["aria-selected", "aria-pressed", "aria-current"].some((a) => el.hasAttribute(a) && el.getAttribute(a) !== "false")
  || ["active", "selected", "sel", "on"].some((c) => el.classList.contains(c));

function describe(el) {
  const kind = el.matches(FIELD) ? (el.matches("select") ? "choice" : "field") : el.getAttribute("role") || { A: "link", BUTTON: "button", SUMMARY: "button", INPUT: el.type }[el.tagName] || "item";
  const says = textOf(el);   // a dropdown is named by its label and shows what is chosen
  const value = el.type === "password" ? (el.value ? "(hidden)" : "") : el.matches("select") ? el.selectedOptions[0]?.text : el.value ?? (el.isContentEditable ? el.innerText : "");
  const notes = [el.disabled && "disabled", el.checked && "checked", chosen(el) && "on", el.getAttribute("aria-expanded") === "true" && "open", el === document.activeElement && "cursor here"].filter(Boolean);
  return `[${numberOf(el)}] ${kind} "${labelOf(el)}"${el.matches(FIELD) ? ` = "${short(String(value || ""), 1500)}"` : says && el.hasAttribute("aria-label") && says !== labelOf(el) ? ` = "${short(says)}"` : ""}${notes.length ? ` (${notes.join(", ")})` : ""}`;
}

const overlap = (a, b) => ({ left: Math.max(a.left, b.left), top: Math.max(a.top, b.top), right: Math.min(a.right, b.right), bottom: Math.min(a.bottom, b.bottom) });
const empty = (b) => b.right - b.left < 2 || b.bottom - b.top < 2;

/** The visible words and controls under an element, in reading order. `hide` are apps whose panels stay private. */
function readout(root, hide) {
  const lines = [];
  let line = "";
  const flush = () => { if (clean(line)) lines.push(clean(line)); line = ""; };
  const walk = (node, clip, controlsOnly) => {
    for (const el of node.childNodes) {
      if (el.nodeType === Node.TEXT_NODE) { if (!controlsOnly) line += el.data; continue; }
      if (el.nodeType !== Node.ELEMENT_NODE || el.matches(`script, style, svg, ${OURS}`)) continue;
      const style = getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden" || style.opacity === "0") continue;
      const rect = el.getBoundingClientRect();
      const box = overlap(rect, clip);
      if (rect.width && rect.height && empty(box)) continue;
      const panel = el.matches("[data-panel]") ? panels.all().get(el.dataset.panel) : null;
      if (panel) { flush(); lines.push(`== ${panels.appInfo(panel.app).name} panel ==`); }
      if (panel && hide.includes(panel.app)) { lines.push("(This app is private. Its text is not read.)"); continue; }
      if (el.matches(DIALOG)) { flush(); lines.push("-- on top --"); }
      const inner = style.overflowY === "visible" ? clip : box;
      if (clickable(el, style)) { flush(); lines.push(describe(el)); if (!el.matches(FIELD)) walk(el, inner, true); continue; }
      const inline = style.display.startsWith("inline") || style.display === "contents";
      if (inline) line += " "; else flush();
      if (el.tagName === "IFRAME") lines.push("(An embedded page, which cannot be read here.)");
      walk(el, inner, controlsOnly);
      if (inline) line += " "; else flush();
      if (["auto", "scroll"].includes(style.overflowY) && el.scrollTop + el.clientHeight < el.scrollHeight - 8) lines.push("(More below: scroll down.)");
    }
  };
  walk({ childNodes: [root] }, { left: 0, top: 0, right: innerWidth, bottom: innerHeight }, false);
  flush();
  const text = lines.join("\n");
  return text.length > MAX_TEXT ? `${text.slice(0, MAX_TEXT)}\n(Cut off. Read one panel, or scroll.)` : text;
}

const onScreen = (inst) => inst.el.isConnected && !inst.el.closest(".tab-hidden");

/** An open app, as {el, app}. Settings is a dialog over everything. */
function findPanel(name) {
  const want = clean(name).toLowerCase().replace(/ (panel|window|app)$/, "");
  const dialog = topDialogs().reverse().find((d) => d.getAttribute("aria-label")?.toLowerCase() === want);
  if (dialog) return { el: dialog, app: want };
  const hits = [...panels.all().values()].filter((i) => i.app === want || panels.appInfo(i.app).name.toLowerCase() === want);
  const inst = hits.find(onScreen);
  if (inst) return inst;
  const e = new Problem(hits.length ? `${name} is open in a hidden tab. Focus it first with ui_focus_panel.` : `${name} is not open. Open it with ui_open_panel.`);
  e.missing = true;   // the server may open it and ask again
  throw e;
}

const topDialogs = () => [...document.querySelectorAll(DIALOG)].filter((d) => shown(d) && !d.closest(`${OURS}, .closing`));

const SECTION_WORDS = / (view|tab|section|page|settings|folder|list|panel)$/;

/** Try again for a moment: a panel that was just opened is still drawing. */
async function soon(fn, ms = 1500) {
  for (const end = Date.now() + ms; ;) {
    try { return fn(); } catch (e) {
      if (!(e instanceof Problem) || e.apps || e.missing || Date.now() > end) throw e;
    }
    await wait(120);
  }
}

const controlsIn = (root) => [...root.querySelectorAll("*")].filter((el) => !el.closest(`svg, .panel-head, ${OURS}`) && shown(el) && !el.matches(FIELD) && clickable(el, getComputedStyle(el)));

// Tabs come in groups: a nav, a tab list, or a row where one is marked as in use.
const inTabs = (el) => !!el.closest("nav, [role=tablist], .segmented") || [...el.parentElement.children].some((x) => x.matches("button, a") && chosen(x));

function findSection(root, name) {
  const want = clean(name).toLowerCase();
  const all = controlsIn(root).map((el) => [el, [labelOf(el), textOf(el)].map((t) => t.toLowerCase()).filter(Boolean)]);
  const tabs = all.filter(([el]) => inTabs(el));
  for (const w of new Set([want, want.replace(SECTION_WORDS, "")])) {
    for (const fits of [(l) => l === w, (l) => l.startsWith(`${w} `), (l) => l.startsWith(w), (l) => l.length > 2 && w.split(/[^\p{L}\p{N}]+/u).includes(l), (l) => l.includes(w)]) {
      for (const group of [tabs, all]) {
        const hit = group.find(([, labels]) => labels.some(fits));
        if (hit) return hit[0];
      }
    }
  }
  const names = [...new Set(tabs.map(([el]) => labelOf(el)))].slice(0, 25);
  throw new Problem(`There is no section called "${name}".${names.length ? ` There are: ${names.join(", ")}.` : ""}`);
}

/** One element by its number, or by the label on it. What is on top wins over what is behind it. */
function find(target, panel, fieldsOnly) {
  const want = clean(target).toLowerCase();
  const known = /^\[?\d+\]?$/.test(want) && numbered.get(Number(want.replace(/\D/g, "")))?.deref();
  if (known && shown(known) && (!fieldsOnly || known.matches(FIELD))) return known;
  const roots = panel ? [findPanel(panel).el] : [...topDialogs().reverse(), document.body];
  for (const root of roots) {
    const all = [...root.querySelectorAll(fieldsOnly ? FIELD : "*")].filter((el) => !el.closest(`svg, ${OURS}`) && shown(el) && (fieldsOnly || clickable(el, getComputedStyle(el))));
    const named = all.map((el) => [el, [labelOf(el), textOf(el)].map((t) => t.toLowerCase()).filter(Boolean)]);
    for (const fits of [(l) => l === want, (l) => l.startsWith(want), (l) => l.includes(want)]) {
      const hits = named.filter(([, labels]) => labels.some(fits)).map(([el]) => el);
      if (hits.length === 1) return hits[0];
      if (hits.length) {
        const e = new Problem(`${hits.length} things match "${target}". Use a number:\n${hits.slice(0, 8).map(describe).join("\n")}`);
        e.apps = appsIn(root);
        throw e;
      }
    }
  }
  throw new Problem(`Nothing called "${target}" is on the screen${fieldsOnly ? " to type in" : ""}. Use screen_read to see what is.`);
}

const appsIn = (root) => [...panels.all().values()].filter((i) => onScreen(i) && (root.contains(i.el) || i.el.contains(root) || root !== i.el && !root.closest("[data-panel]"))).map((i) => i.app);

function overview() {
  const all = [...panels.all().values()];
  const names = (list) => list.map((i) => panels.appInfo(i.app).name).join(", ") || "none";
  const field = cursor();
  const waiting = state.approvals.filter((c) => c.status === "waiting").length;
  const problem = clean(document.querySelector(".toast.error span")?.innerText);
  return [
    `On screen: ${names(all.filter(onScreen))}.`,
    all.some((i) => !onScreen(i)) && `In hidden tabs: ${names(all.filter((i) => !onScreen(i)))}.`,
    panels.screen().describe,
    ...topDialogs().map((d) => `On top: ${d.getAttribute("aria-label") || clean(d.querySelector("h1, h2, h3, strong")?.innerText) || "a menu or dialog"}.`),
    field ? `The cursor is in the field "${labelOf(field)}".` : "The cursor is not in a field.",
    waiting && `${waiting} approval card${waiting > 1 ? "s are" : " is"} waiting for the owner.`,
    problem && `A message says: ${problem}`,
  ].filter(Boolean).join("\n");
}

function cursor() {
  const el = document.activeElement?.matches(FIELD) && !document.activeElement.closest(OURS) ? document.activeElement : lastField;
  return el && shown(el) ? el : null;
}

function mayUse(el) {
  if (el.closest(OWNER_ONLY)) throw new Problem("Only the owner may use that. Ask them to click it.");
  if (el.disabled) throw new Problem(`"${labelOf(el)}" is turned off right now.`);
  if (el.type === "file") throw new Problem("The owner has to choose a file themselves.");
}

function press(el) {
  mayUse(el);
  el.scrollIntoView({ block: "nearest", inline: "nearest" });
  const r = el.getBoundingClientRect();
  const at = { bubbles: true, cancelable: true, composed: true, view: window, button: 0, clientX: r.x + r.width / 2, clientY: r.y + r.height / 2 };
  el.dispatchEvent(new PointerEvent("pointerdown", { ...at, buttons: 1, pointerId: 1, isPrimary: true }));
  el.dispatchEvent(new MouseEvent("mousedown", { ...at, buttons: 1 }));
  el.focus?.({ preventScroll: true });
  el.dispatchEvent(new PointerEvent("pointerup", { ...at, pointerId: 1, isPrimary: true }));
  el.dispatchEvent(new MouseEvent("mouseup", at));
  el.click();
}

// Typing goes through the browser's own editing, so undo works in the field and the panel sees normal input events.
function insert(el, text) {
  const before = el.value ?? el.innerHTML;
  document.execCommand(text ? "insertText" : "delete", false, text);
  if (text && before === (el.value ?? el.innerHTML) && el.setRangeText) {
    el.setRangeText(text, el.selectionStart ?? el.value.length, el.selectionEnd ?? el.value.length, "end");
    el.dispatchEvent(new InputEvent("input", { bubbles: true, data: text, inputType: "insertText" }));
  }
}

function charBefore(el) {
  if (el.value !== undefined) { try { return el.value.slice(0, el.selectionStart ?? undefined).slice(-1); } catch { return ""; } }
  const s = getSelection();
  return s.rangeCount && s.anchorNode?.nodeType === Node.TEXT_NODE ? s.anchorNode.data.slice(0, s.anchorOffset).slice(-1) : "";
}

const terminalOf = (el) => { const p = el?.closest(".panel-terminal"); return p && panels.all().get(p.dataset.panel); };

/** A panel with an editor of its own (Code) takes text itself, at its cursor. */
const editorOf = (el) => { const p = el?.closest(".monaco-editor")?.closest("[data-panel]"); return p && panels.all().get(p.dataset.panel)?.exposed?.typeText; };

const KEY_CODES = { Enter: 13, Escape: 27, Backspace: 8, Delete: 46, Tab: 9, Home: 36, End: 35, PageUp: 33, PageDown: 34, ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40 };

const TERMINAL_KEYS = { enter: "\r", escape: "\x1b", backspace: "\x7f", tab: "\t", arrowup: "\x1b[A", arrowdown: "\x1b[B", arrowright: "\x1b[C", arrowleft: "\x1b[D" };

/** A key as if pressed: the page's own shortcuts first, then what the browser would have done. */
function pressKey(name, el) {
  const parts = clean(name).toLowerCase().replace(/\b(cmd|command|meta)\b/, "mod").replace(/\bcontrol\b/, "ctrl").replace(/\boption\b/, "alt").split(/\s*\+\s*/);
  const raw = { esc: "escape", return: "enter", del: "delete", up: "arrowup", down: "arrowdown", left: "arrowleft", right: "arrowright", space: " " }[parts.at(-1)] || parts.at(-1);
  const key = { escape: "Escape", enter: "Enter", backspace: "Backspace", delete: "Delete", tab: "Tab", home: "Home", end: "End", arrowup: "ArrowUp", arrowdown: "ArrowDown", arrowleft: "ArrowLeft", arrowright: "ArrowRight", pageup: "PageUp", pagedown: "PageDown" }[raw] || raw;
  const mod = parts.includes("mod");
  const at = { key, keyCode: KEY_CODES[key] || (key.length === 1 ? key.toUpperCase().charCodeAt(0) : 0), bubbles: true, cancelable: true, composed: true, ctrlKey: parts.includes("ctrl") || (mod && !isMac), metaKey: mod && isMac, altKey: parts.includes("alt"), shiftKey: parts.includes("shift") };
  const on = el || document.activeElement || document.body;
  if (key === "Enter") mayUse(on);
  const goOn = on.dispatchEvent(new KeyboardEvent("keydown", at));
  on.dispatchEvent(new KeyboardEvent("keyup", at));
  if (!goOn) return;
  const field = on.matches(FIELD);
  if (mod || at.ctrlKey) {
    if (key === "a" && field) on.select ? on.select() : document.execCommand("selectAll");
    else if ((key === "z" || key === "y") && field) document.execCommand(key === "y" || at.shiftKey ? "redo" : "undo");
    return;
  }
  if (key === "Enter") {
    if (on.matches("textarea")) insert(on, "\n");
    else if (on.isContentEditable) document.execCommand("insertParagraph");
    else if (field) on.form?.requestSubmit();
    else if (on !== document.body) press(on);
  } else if (key === "Tab") {
    const stops = [...document.querySelectorAll(CONTROL)].filter((x) => shown(x) && !x.disabled && x.tabIndex >= 0 && !x.closest(OURS));
    stops.at((stops.indexOf(on) + (at.shiftKey ? -1 : 1)) % stops.length)?.focus();
  } else if (field && key === "Backspace") document.execCommand("delete");
  else if (field && key === "Delete") document.execCommand("forwardDelete");
  else if (field && on.setSelectionRange && on.selectionStart !== null) {
    const to = { Home: 0, End: on.value.length, ArrowLeft: Math.max(0, on.selectionStart - 1), ArrowRight: on.selectionEnd + 1 }[key];
    if (to !== undefined) on.setSelectionRange(to, to);
    else if (key.length === 1) insert(on, key);
  } else if (field && key.length === 1) insert(on, key);
}

const ACTIONS = {
  async look() { return { text: overview() }; },

  async read({ panel, hide = [] }) {
    const inst = panel ? findPanel(panel) : null;
    const root = inst ? inst.el : document.body;
    const text = readout(root, hide);
    const over = inst && topDialogs().some((d) => !inst.el.contains(d)) ? "\n(Something is open on top. Read the whole screen to see it.)" : "";
    return { text: text + over, apps: inst ? [inst.app] : [...appsIn(root), ...(popupOpen() ? ["the pop-up"] : [])] };
  },

  async show(card) {
    showPopup(card);
    return { text: "It is on the screen. Say one short sentence about it. Do not read it out." };
  },

  async hide() {
    return { text: hidePopup() ? "Closed." : "No pop-up is open. Use ui_close_panel to close a panel." };
  },

  // "Accounts > Google" goes one step at a time.
  async go({ panel, section }) {
    const { el: root, app } = await soon(() => findPanel(panel));
    const steps = String(section).split(/\s*(?:>|→|›)\s*/).filter(Boolean);
    for (const step of steps) {
      let el;
      try { el = await soon(() => findSection(root, step), 2500); }
      catch (problem) {
        // In a narrow panel some of the toolbar is folded into "More".
        const more = controlsIn(root).find((x) => labelOf(x) === "More");
        if (!more || more.getAttribute("aria-expanded") === "true") throw problem;
        press(more);     // it unfolds in place
        el = await soon(() => findSection(root, step));
      }
      if (!chosen(el) && el.getAttribute("aria-expanded") !== "true") press(el);
      await wait(350);
    }
    return { text: `Showing ${steps.join(" > ")} in ${panels.appInfo(app).name}. Use screen_read to see what it says.` };
  },

  async click({ target, panel }) {
    const el = await soon(() => find(target, panel));
    const label = labelOf(el);
    press(el);
    await wait(400);
    return { text: `Clicked "${label}".\n${overview()}` };
  },

  async type({ text, field, panel, replace, enter, confirmed }) {
    const inst = panel && !field ? findPanel(panel) : null;
    const el = inst?.app === "terminal" ? inst.el : field ? await soon(() => find(field, panel, true)) : cursor();
    if (!el || (inst && !inst.el.contains(el))) throw new Problem("The cursor is not in a field there. Say which field, using its label.");
    const terminal = terminalOf(el);
    if (confirmed && !terminal) throw new Problem("The cursor left the terminal while the card was waiting, so nothing was typed.");
    if (terminal) {
      if (!confirmed) return { confirm: "terminal" };
      terminal.exposed.type(text.replace(/\r?\n/g, "\r") + (enter ? "\r" : ""));
      return { text: "Typed in the terminal. Read the terminal panel to see what it shows." };
    }
    mayUse(el);
    if (el.type === "password") throw new Problem("The owner has to type passwords and keys themselves.");
    if (el.readOnly) throw new Problem(`"${labelOf(el)}" cannot be changed.`);
    if (el.matches("select")) {
      const option = [...el.options].find((o) => clean(o.text).toLowerCase() === clean(text).toLowerCase());
      if (!option) throw new Problem(`The choices are: ${[...el.options].map((o) => o.text).join(", ")}.`);
      el.value = option.value;
      el.dispatchEvent(new Event("change", { bubbles: true }));
      return { text: `Chose ${option.text}.` };
    }
    const typeText = editorOf(el);
    if (typeText) {
      el.focus({ preventScroll: true });
      if (!typeText(text + (enter ? "\n" : ""), replace)) throw new Problem("This file is read-only.");
      return { text: "Typed it in the code editor. It is not saved yet: press mod+s to save." };
    }
    el.scrollIntoView({ block: "nearest" });
    const fresh = el !== lastField;   // a field the cursor was never in starts at its end
    el.focus({ preventScroll: true });
    if (["date", "time", "datetime-local", "month", "week", "number", "range", "color"].includes(el.type)) {
      el.value = text;
      if (!el.value) throw new Problem(`"${text}" does not fit this ${el.type} field.`);
      for (const kind of ["input", "change"]) el.dispatchEvent(new Event(kind, { bubbles: true }));
    } else {
      if (replace) el.select ? el.select() : document.execCommand("selectAll");
      else if (fresh && el.setSelectionRange) { try { el.setSelectionRange(el.value.length, el.value.length); } catch { /* not for this type */ } }
      else if (fresh) getSelection().selectAllChildren(el), getSelection().collapseToEnd();
      const gap = !replace && /\S/.test(charBefore(el)) && /^[\p{L}\p{N}("'“‘]/u.test(text) ? " " : "";
      insert(el, gap + text);
    }
    const label = labelOf(el);
    if (enter) { pressKey("enter", el); await wait(400); }
    return { text: `Typed it in "${label}"${enter ? " and pressed Enter" : ""}.` };
  },

  async key({ key, times = 1, confirmed }) {
    const el = cursor();
    const terminal = document.activeElement?.matches(FIELD) || confirmed || document.activeElement === document.body ? terminalOf(el) : null;
    if (confirmed && !terminal) throw new Problem("The cursor left the terminal while the card was waiting, so nothing was pressed.");
    const n = Math.min(50, Math.max(1, times));
    if (terminal) {
      if (!confirmed) return { confirm: "terminal" };
      const name = clean(key).toLowerCase().replace(/\bcontrol\b/, "ctrl");
      const code = TERMINAL_KEYS[name] || (/^ctrl\+[a-z]$/.test(name) ? String.fromCharCode(name.charCodeAt(5) - 96) : name.length === 1 ? key : null);
      if (!code) throw new Problem(`The terminal has no key ${key} here.`);
      terminal.exposed.type(code.repeat(n));
      return { text: `Pressed ${key} in the terminal.` };
    }
    if (el && document.activeElement === document.body) el.focus({ preventScroll: true });
    for (let i = 0; i < n; i++) pressKey(key);
    await wait(400);
    return { text: `Pressed ${key}.\n${overview()}` };
  },

  async scroll({ direction, panel }) {
    const root = panel ? findPanel(panel).el : topDialogs().at(-1) || panels.all().get(state.focus)?.el || document.body;
    const area = (el) => el.clientWidth * el.clientHeight;
    const box = [root, ...root.querySelectorAll("*")].filter((el) => shown(el) && el.scrollHeight > el.clientHeight + 8 && ["auto", "scroll"].includes(getComputedStyle(el).overflowY))
      .sort((a, b) => area(b) - area(a))[0];
    if (!box) throw new Problem("Nothing there scrolls.");
    const before = box.scrollTop;
    box.scrollTop = { up: before - box.clientHeight * 0.85, down: before + box.clientHeight * 0.85, top: 0, bottom: box.scrollHeight }[direction];
    await wait(250);
    return { text: box.scrollTop === before ? `It is already at the ${direction === "up" || direction === "top" ? "top" : "bottom"}.` : `Scrolled ${direction}.` };
  },
};

/** Do one thing for live voice. Never throws: what went wrong is the answer. */
export async function perform(action, args) {
  try {
    if (!["look", "read", "show", "hide"].includes(action)) setActor(true);
    return { ok: true, ...(await ACTIONS[action](args || {})) };
  } catch (e) {
    if (!(e instanceof Problem)) console.warn("voice", action, e);
    return { ok: false, text: e.message, apps: e.apps, missing: e.missing };
  }
}
