// Things in the chat the owner can press, none of them written by the model:
//   viewEl    a list or details with buttons, built by an app's render= (atomic/core/view.py)
//   formEl    the missing arguments of a tool call, from the tool's own argument list
//   choicesFrom  the options of a question the model asked in plain markdown, as buttons
// `run(tool, args)` runs an app tool as the owner and resolves when it is done.

import { h, icon, uiSelect } from "./dom.js";

function actionBtn(a, run, onDone) {
  let armed = false;
  const b = h("button", { type: "button", class: `view-action${a.confirm ? " confirm" : ""}`, onclick: async () => {
    if (a.confirm && !armed) {
      armed = true;
      b.textContent = `${a.label}?`;
      b.classList.add("armed");
      setTimeout(() => { if (armed && b.isConnected && !b.disabled) { armed = false; b.textContent = a.label; b.classList.remove("armed"); } }, 4000);
      return;
    }
    b.disabled = true;
    try { await run(a.tool, a.args || {}); onDone(a); }
    catch { b.disabled = false; armed = false; b.textContent = a.label; b.classList.remove("armed"); }
  } }, a.label);
  return b;
}

// Once a button on an item has run, the item shows what was done instead of its buttons.
// `ran(action)` says whether it already ran, from the conversation, so a reload shows the same.
function actionsEl(actions, run, owner, ran) {
  if (!actions?.length) return null;
  const row = h("div", { class: "view-actions" });
  const done = (a) => {
    owner.classList.add("acted");
    row.replaceChildren(h("span", { class: "view-done" }, icon("check", 12), a.label));
  };
  const already = actions.find((a) => ran(a));
  if (already) done(already);
  else row.append(...actions.map((a) => actionBtn(a, run, done)));
  return row;
}

// The same tool with the same arguments, whatever the key order.
export function callKey(tool, args) {
  const a = args || {};
  return `${tool} ${JSON.stringify(Object.keys(a).sort().map((k) => [k, a[k]]))}`;
}

export function viewEl(view, run, ran = () => false) {
  const el = h("div", { class: "view" });
  if (view.title) el.append(h("div", { class: "view-title" }, view.title));
  if (view.items) {
    if (!view.items.length) el.append(h("div", { class: "view-empty" }, view.empty || "Nothing to show."));
    else {
      const ul = h("ul", { class: "view-items" });
      for (const it of view.items) {
        const li = h("li", { class: `view-item${it.muted ? " muted" : ""}` });
        li.append(...[h("div", { class: "view-text" },
          h("div", { class: "view-item-title" }, it.title),
          it.meta || it.detail ? h("div", { class: "view-item-sub" }, it.meta ? h("span", { class: "view-meta" }, it.meta) : null,
            it.detail ? h("span", {}, it.detail) : null) : null),
          /^https?:\/\//.test(it.link || "") ? h("a", { class: "view-link", href: it.link, target: "_blank", rel: "noopener noreferrer", title: it.link }, icon("globe", 13)) : null,
          actionsEl(it.actions, run, li, ran)].filter(Boolean));
        ul.append(li);
      }
      el.append(ul);
    }
  }
  if (view.fields) el.append(h("dl", { class: "view-fields" }, ...view.fields.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])));
  if (view.actions?.length) el.append(actionsEl(view.actions, run, el, ran));
  return el;
}

function fieldInput(f) {
  const id = `f-${f.name}-${Math.random().toString(36).slice(2, 7)}`;
  let input;
  let read;
  if (f.enum) {
    input = uiSelect({ options: f.required ? f.enum : ["", ...f.enum].map((v) => ({ value: v, label: v || "—" })), value: f.value ?? (f.required ? f.enum[0] : ""), ariaLabel: f.label });
    read = () => input.value || undefined;
  } else if (f.type === "boolean") {
    input = h("input", { type: "checkbox", id });
    input.checked = !!f.value;
    read = () => input.checked;
  } else {
    const num = f.type === "integer" || f.type === "number";
    const val = Array.isArray(f.value) ? f.value.join(", ") : f.value;
    input = h("input", { type: num ? "number" : "text", id, value: val ?? "", required: f.required, step: f.type === "integer" ? "1" : undefined,
      placeholder: f.type === "array" ? "separate with commas" : f.help || "" });
    read = () => {
      const v = input.value.trim();
      if (!v) return undefined;
      if (num) return Number(v);
      if (f.type === "array") return v.split(",").map((s) => s.trim()).filter(Boolean);
      return v;
    };
  }
  const label = h("label", { for: id }, f.label, f.required ? h("span", { class: "req" }, " *") : null);
  // Text boxes show the description as their placeholder; the rest show it underneath.
  const help = f.help && (f.enum || f.type === "boolean") ? h("div", { class: "form-help" }, f.help) : null;
  return { el: h("div", { class: `form-field${f.type === "boolean" ? " check" : ""}` }, label, input, help), read, f, input };
}

// `submit(tool, args)` runs the call; the form then says it is done.
export function formEl(form, submit) {
  const fields = form.fields.map(fieldInput);
  const btn = h("button", { type: "submit", class: "primary" }, "Do it");
  const el = h("form", { class: "view view-form", onsubmit: async (e) => {
    e.preventDefault();
    const args = {};
    for (const { f, read, input } of fields) {
      const v = read();
      if (v === undefined || (typeof v === "number" && Number.isNaN(v))) {
        if (f.required) { input.focus(); return; }
        continue;
      }
      args[f.name] = v;
    }
    btn.disabled = true;
    try { await submit(form.tool, args); el.classList.add("acted"); el.querySelector(".form-actions").replaceChildren(h("span", { class: "view-done" }, icon("check", 12), "Done")); }
    catch { btn.disabled = false; }
  } },
  h("div", { class: "view-title" }, form.title),
  ...fields.map((x) => x.el),
  h("div", { class: "form-actions" }, btn));
  return el;
}

const plain = (s) => s.replace(/\*\*|__|`/g, "").replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").trim();

// "Which Sam?" followed (or preceded) by a short list, at the end of an answer: the list items as replies.
export function choicesFrom(text) {
  const lines = (text || "").split("\n").map((l) => l.trim()).filter(Boolean);
  const isItem = (l) => /^([-*]|\d+[.)])\s+/.test(l);
  const isQ = (l) => /\?\s*$/.test(plain(l)) && !isItem(l);
  let items = [];
  const last = lines.length - 1;
  if (last < 1) return [];
  if (isQ(lines[last])) {
    let i = last - 1;
    while (i >= 0 && isItem(lines[i])) items.unshift(lines[i--]);
  } else {
    let i = last;
    while (i >= 0 && isItem(lines[i])) items.unshift(lines[i--]);
    if (i < 0 || !isQ(lines[i])) items = [];
  }
  items = items.map((l) => plain(l.replace(/^([-*]|\d+[.)])\s+/, "")));
  if (items.length < 2 || items.length > 8 || items.some((t) => !t || t.length > 80)) return [];
  return items;
}

export function choicesEl(items, pick) {
  return h("div", { class: "choices" }, ...items.map((t) => h("button", { type: "button", class: "choice", onclick: () => pick(t) }, t)));
}
