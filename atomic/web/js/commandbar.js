// The command bar: opens with a key, narrows as you type, runs commands by id. Also used to pick from a list.

import * as commands from "./commands.js";
import { h, clear } from "./dom.js";
import { describe } from "./keys.js";
import { emit } from "./store.js";

let overlay = null;

function score(q, text) {
  q = q.toLowerCase();
  text = text.toLowerCase();
  if (!q) return 1;
  if (text.includes(q)) return 100 - text.indexOf(q);
  let i = 0;
  for (const ch of text) if (ch === q[i]) i++;
  return i === q.length ? 10 : 0;
}

/** Show a list and resolve with the chosen item (or null). items: [{label, hint?, value}] */
export function pick(placeholder, items, { allowText = false, textLabel = "Ask Atomic" } = {}) {
  close(true);
  return new Promise((resolve) => {
    const input = h("input", { class: "bar-input", placeholder, "aria-label": placeholder });
    const ul = h("ul", { class: "bar-list", role: "listbox" });
    let shown = [];
    let sel = 0;
    const done = (v) => { close(); resolve(v); };
    const draw = () => {
      const q = input.value.trim();
      shown = items.map((it) => ({ it, s: score(q, `${it.label} ${it.hint || ""}`) })).filter((x) => x.s > 0).sort((a, b) => b.s - a.s).map((x) => x.it);
      if (allowText && q) shown.push({ label: `${textLabel}: ${q}`, value: { text: q }, hint: "Enter" });
      sel = Math.min(sel, Math.max(0, shown.length - 1));
      clear(ul);
      shown.slice(0, 50).forEach((it, i) => ul.append(h("li", { class: i === sel ? "sel" : "", role: "option",
        onpointerdown: (e) => { e.preventDefault(); done(it.value); } }, h("span", {}, it.label), it.hint ? h("kbd", {}, it.hint) : null)));
      ul.querySelector(".sel")?.scrollIntoView({ block: "nearest" });
      if (!shown.length) ul.append(h("li", { class: "empty" }, "No matches"));
    };
    input.addEventListener("input", () => { sel = 0; draw(); });
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") { sel = Math.min(sel + 1, shown.length - 1); draw(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { sel = Math.max(sel - 1, 0); draw(); e.preventDefault(); }
      else if (e.key === "Enter") { e.preventDefault(); if (shown[sel]) done(shown[sel].value); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(null); }
    });
    overlay = h("div", { class: "bar-overlay", onpointerdown: (e) => { if (e.target === overlay) done(null); } },
      h("div", { class: "bar" }, input, ul));
    document.body.append(overlay);
    draw();
    input.focus();
  });
}

export function close(immediate = false) {
  if (immediate) document.querySelectorAll(".bar-overlay").forEach((x) => x.remove());
  if (!overlay) return;
  const el = overlay;
  overlay = null;
  if (immediate) { el.remove(); return; }
  el.classList.add("closing");
  setTimeout(() => el.remove(), 170);
}

export async function open() {
  const items = commands.list().filter((c) => c.id !== "bar.open").map((c) => ({ label: c.title, hint: describe(c.id), value: { id: c.id } }));
  const v = await pick("Type a command, or a question for Atomic", items, { allowText: true });
  if (!v) return;
  try {
    if (v.id) await commands.run(v.id);
    else if (v.text) emit("ask", v.text);
  } catch (e) {
    emit("toast", { text: e.message, error: true });
  }
}
