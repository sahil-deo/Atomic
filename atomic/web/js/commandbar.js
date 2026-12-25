// The command bar: opens with a key, narrows as you type, runs commands by id. Also used to pick from a list.

import * as commands from "./commands.js";
import { h, clear, icon } from "./dom.js";
import { describe } from "./keys.js";
import { emit, load, save } from "./store.js";

let overlay = null;

function commandIcon(id = "") {
  if (id === "chat.new") return "plus";
  if (id.startsWith("chat.")) return "chat";
  if (id.startsWith("voice.")) return "voice";
  if (id.startsWith("theme.")) return "sun";
  if (id.startsWith("settings.")) return "gear";
  if (id === "panel.split_right") return "split_right";
  if (id === "panel.split_down") return "split_down";
  if (id === "panel.split_tab") return "plus";
  if (id === "panel.maximize") return "max";
  if (id === "panel.open") return "apps";
  if (id.startsWith("panel.close")) return "x";
  if (id === "panel.reopen") return "undo";
  if (id === "layout.preset_today") return "sun";
  if (id === "layout.edit") return "edit";
  if (id === "layout.save") return "save";
  if (id.startsWith("layout.")) return "layers";
  if (id.startsWith("project.")) return "folder";
  if (id.startsWith("sidebar.")) return "dock";
  if (id === "edit.undo") return "undo";
  if (id.startsWith("approval.")) return "check";
  return "spark";
}

function score(q, text, boost = 0) {
  q = q.toLowerCase();
  text = text.toLowerCase();
  if (!q) return 1 + boost;
  if (text.startsWith(q)) return 140 + boost;
  if (text.includes(q)) return 100 - Math.min(60, text.indexOf(q)) + boost;
  let i = 0;
  for (const ch of text) if (ch === q[i]) i++;
  return i === q.length ? 15 + boost : 0;
}

/** Show a list and resolve with the chosen item (or null). items: [{label, hint?, icon?, boost?, group?, value}]
 *  Items of a group are given together; its name heads them until something is typed, when the best match leads. */
export function pick(placeholder, items, { allowText = false, textLabel = "Ask Atomic" } = {}) {
  close(true);
  return new Promise((resolve) => {
    const input = h("input", { class: "bar-input", placeholder, autocomplete: "off", spellcheck: "false", "aria-label": placeholder });
    const ul = h("ul", { class: "bar-list", role: "listbox" });
    let shown = [];
    let sel = 0;
    const done = (v) => { close(); resolve(v); };
    const draw = () => {
      const q = input.value.trim();
      shown = items
        .map((it, idx) => ({ it, idx, s: score(q, `${it.label} ${it.hint || ""}`, it.boost || 0) }))
        .filter((x) => x.s > 0)
        .sort((a, b) => (b.s - a.s) || (a.idx - b.idx))
        .map((x) => x.it);
      if (allowText && q) shown.push({ label: `${textLabel}: ${q}`, value: { text: q }, hint: "Enter", icon: "spark" });
      sel = Math.min(sel, Math.max(0, shown.length - 1));
      clear(ul);
      shown.slice(0, 50).forEach((it, i) => ul.append(...(!q && it.group && it.group !== shown[i - 1]?.group ? [h("li", { class: "bar-group", role: "presentation" }, it.group)] : []), h("li", {
        class: i === sel ? "sel" : "",
        role: "option",
        "aria-selected": String(i === sel),
        onpointerenter: () => {
          if (sel === i) return;
          sel = i;
          ul.querySelectorAll("[role=option]").forEach((c, idx) => { c.classList.toggle("sel", idx === sel); c.setAttribute("aria-selected", String(idx === sel)); });
        },
        onpointerdown: (e) => { e.preventDefault(); done(it.value); },
      },
      h("span", { class: "bar-item-main" },
        it.icon ? icon(it.icon, 15) : null,
        h("span", { class: "bar-item-label" }, it.label)),
      it.hint ? h("kbd", {}, it.hint) : null)));
      if (sel) ul.querySelector(".sel")?.scrollIntoView({ block: "nearest" });
      else ul.scrollTop = 0;   // the first heading too
      if (!shown.length) ul.append(h("li", { class: "empty" }, "No matches"));
    };
    input.addEventListener("input", () => { sel = 0; draw(); });
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") { sel = Math.min(sel + 1, Math.max(0, shown.length - 1)); draw(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { sel = Math.max(sel - 1, 0); draw(); e.preventDefault(); }
      else if (e.key === "Enter") { e.preventDefault(); if (shown[sel]) done(shown[sel].value); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(null); }
      else if (e.key === "Tab") { e.preventDefault(); }
    });
    const foot = h("div", { class: "bar-foot", "aria-hidden": "true" },
      h("span", { class: "bar-foot-item" }, h("kbd", {}, "↑↓"), "Navigate"),
      h("span", { class: "bar-foot-item" }, h("kbd", {}, "↵"), "Select"),
      h("span", { class: "bar-foot-item" }, h("kbd", {}, "esc"), "Close"));
    overlay = h("div", { class: "bar-overlay", onpointerdown: (e) => { if (e.target === overlay) done(null); } },
      h("div", { class: "bar", role: "dialog", "aria-modal": "true", "aria-label": placeholder },
        h("div", { class: "bar-head" }, icon("search", 16), input),
        ul,
        foot));
    document.body.append(overlay);
    draw();
    input.focus();
  });
}

export function close(immediate = false) {
  if (immediate) document.querySelectorAll(".bar-overlay:not(.settings-overlay)").forEach((x) => x.remove());
  if (!overlay) return;
  const el = overlay;
  overlay = null;
  if (immediate) { el.remove(); return; }
  el.classList.add("closing");
  setTimeout(() => el.remove(), 170);
}

export async function open() {
  const recent = load("recent-commands", []);
  const items = commands.list().filter((c) => c.id !== "bar.open").map((c) => {
    const rIdx = recent.indexOf(c.id);
    return {
      label: c.title,
      hint: describe(c.id),
      icon: commandIcon(c.id),
      boost: rIdx >= 0 ? (10 - rIdx) : 0,
      value: { id: c.id },
    };
  });
  const v = await pick("Type a command, or a question for Atomic…", items, { allowText: true });
  if (!v) return;
  try {
    if (v.id) {
      save("recent-commands", [v.id, ...recent.filter((x) => x !== v.id)].slice(0, 6));
      await commands.run(v.id);
    } else if (v.text) emit("ask", v.text);
  } catch (e) {
    emit("toast", { text: e.message, error: true });
  }
}
