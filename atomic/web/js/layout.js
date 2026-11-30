// Renders the layout tree (splits, tab groups, panels, floating panels, a maximised panel) and lets the owner resize splits.

import { api } from "./api.js";
import { h, clear } from "./dom.js";
import * as panels from "./panels.js";
import { state, emit } from "./store.js";

let root = null;

export function mountLayout(el) {
  root = el;
}

function splitEl(node, path) {
  const box = h("div", { class: `split split-${node.dir}` });
  node.children.forEach((child, i) => {
    if (i > 0) box.append(gutter(box, node, path, i));
    const cell = h("div", { class: "cell", style: { flex: `${node.sizes[i]} 1 0` } }, build(child, [...path, i]));
    box.append(cell);
  });
  return box;
}

function gutter(box, node, path, i) {
  const g = h("div", { class: `gutter gutter-${node.dir}` });
  g.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    g.setPointerCapture(e.pointerId);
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
      const fa = Math.min(Math.max((sizeA + d) / total, 0.08), 0.92);
      sizes[i - 1] = shareTotal * fa;
      sizes[i] = shareTotal * (1 - fa);
      a.style.flex = `${sizes[i - 1]} 1 0`;
      b.style.flex = `${sizes[i]} 1 0`;
    };
    const up = () => {
      g.removeEventListener("pointermove", move);
      g.removeEventListener("pointerup", up);
      api.post("/api/layout/op", { op: "sizes", args: { path, sizes } }).catch((err) => emit("toast", { text: err.message }));
    };
    g.addEventListener("pointermove", move);
    g.addEventListener("pointerup", up);
  });
  return g;
}

function tabsEl(node) {
  const bar = h("div", { class: "tabbar" });
  const body = h("div", { class: "tabs-body" });
  node.children.forEach((leaf, i) => {
    const info = panels.appInfo(leaf.app);
    bar.append(h("button", { class: `tab${i === node.active ? " active" : ""}`,
      onclick: () => api.post("/api/layout/op", { op: "tab", args: { panel: leaf.id } }) }, info.name));
    const inst = panels.get(leaf);
    inst.el.classList.toggle("tab-hidden", i !== node.active);
    body.append(inst.el);
  });
  return h("div", { class: "tabs" }, bar, body);
}

function build(node, path) {
  if (node.type === "split") return splitEl(node, path);
  if (node.type === "tabs") return tabsEl(node);
  const inst = panels.get(node);
  inst.el.classList.remove("tab-hidden");
  return inst.el;
}

function floating(f) {
  const inst = panels.get(f.panel);
  inst.el.classList.remove("tab-hidden");
  const box = h("div", { class: "floating", style: { left: `${f.x}px`, top: `${f.y}px`, width: `${f.w}px`, height: `${f.h}px` } }, inst.el);
  const head = inst.el.querySelector(".panel-head");
  head.onpointerdown = (e) => {
    if (e.target.closest("button")) return;
    const sx = e.clientX - box.offsetLeft, sy = e.clientY - box.offsetTop;
    const move = (ev) => { box.style.left = `${ev.clientX - sx}px`; box.style.top = `${ev.clientY - sy}px`; };
    const up = () => { document.removeEventListener("pointermove", move); document.removeEventListener("pointerup", up); };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", up);
  };
  return box;
}

export function render(lay) {
  if (!root || !lay) return;
  const keep = new Set();
  const walk = (n) => (n.type === "panel" ? keep.add(n.id) : n.children.forEach(walk));
  walk(lay.root);
  lay.floating.forEach((f) => keep.add(f.panel.id));
  for (const id of [...panels.all().keys()]) if (!keep.has(id)) panels.close(id);
  // Detach live panel elements first so building the new tree only moves them.
  for (const inst of panels.all().values()) inst.el.remove();
  clear(root);
  if (lay.maximized) {
    const leaf = findLeaf(lay, lay.maximized);
    if (leaf) {
      const inst = panels.get(leaf);
      inst.el.classList.remove("tab-hidden");
      root.append(h("div", { class: "maximized" }, inst.el));
      return;
    }
  }
  root.append(build(lay.root, []));
  for (const f of lay.floating) root.append(floating(f));
  if (!state.focus || !keep.has(state.focus)) state.focus = [...keep][0];
  emit("layout-rendered");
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
