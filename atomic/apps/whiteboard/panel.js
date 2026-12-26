// Whiteboard panel: an SVG canvas to draw on. Shapes, arrows that hold on to them, text and a pen.
//
// Elements (see app.py) are never changed in place: a change makes a new object, so what is on screen, the history and
// what still has to be saved are all found by comparing objects. Only changed elements are sent, so drawing by hand
// and by the assistant at the same time does not lose either.

const SHAPES = ["rect", "ellipse", "diamond", "triangle", "cylinder"];
const COLORS = ["black", "gray", "red", "orange", "yellow", "green", "blue", "purple", "pink"];
const TOOLS = [
  ["select", "cursor", "Select", "v"], ["hand", "hand", "Move the canvas", "h"], null,
  ["rect", "rect", "Rectangle", "r"], ["ellipse", "ellipse", "Ellipse", "o"], ["diamond", "diamond", "Diamond", "d"],
  ["triangle", "triangle", "Triangle", ""], ["cylinder", "cylinder", "Cylinder", ""], null,
  ["arrow", "arrow", "Arrow", "a"], ["line", "line", "Line", "l"], ["pen", "edit", "Pen", "p"], ["text", "text", "Text", "t"], ["eraser", "eraser", "Eraser", "e"],
];
const LINE = 1.3;        // line height
const WORDS = 16;        // letter size in shapes and on arrows
const NS = "http://www.w3.org/2000/svg";

export function render(el, ctx) {
  const { h, icon } = ctx;
  let drawings = [];
  let doc = { id: null, title: "", rev: "" };   // no id: a blank canvas, saved with the first thing drawn
  let els = [];
  let selected = new Set();
  let tool = "select";
  let view = { x: 0, y: 0, z: 1 };              // where the canvas' 0,0 is on screen, and the zoom
  let past = [], future = [];
  let gesture = null;
  let editing = null;                           // {el, box, done}
  let turn = 0;                                 // which open() is the latest
  let clipboard = [];
  let spaceDown = false;
  let fitted = true;                            // the view is still the one fit() chose, so it follows the panel's size
  const look = { color: "black", fill: "none", width: 2, size: 20, ...ctx.state.look };

  const s = (tag, attrs = {}, ...kids) => {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) if (v != null) e.setAttribute(k, v);
    e.append(...kids);
    return e;
  };
  const fail = (e) => ctx.toast(e.message, true);
  const newId = () => Math.random().toString(36).slice(2, 10).padEnd(8, "0");
  const isLine = (e) => e.type === "arrow" || e.type === "line";
  const byId = (id) => els.find((e) => e.id === id);
  const round = (n) => Math.round(n * 10) / 10;

  // ---- the page

  const scene = s("g");
  const over = s("g");
  const svg = s("svg", { "aria-hidden": "true" }, scene, over);
  const hint = h("div", { class: "wb-hint" }, h("div", {}, "A blank canvas"), h("div", {}, "Pick a tool and draw, or ask the assistant: “draw a system design for a URL shortener”."));
  const bar = (label, ...kids) => h("div", { class: "wb-bar", role: "toolbar", "aria-label": label }, ...kids);
  const tap = (name, title, run, more = {}) => h("button", { type: "button", class: "icon-btn", title, "aria-label": title, onclick: run, ...more }, icon(name, 16));
  const sep = () => h("span", { class: "sep" });
  const toolBar = bar("Tools", ...TOOLS.map((t) => (t ? tap(t[1], t[2] + (t[3] ? ` (${t[3].toUpperCase()})` : ""), () => setTool(t[0]), { "data-tool": t[0] }) : sep())));
  const styleBar = bar("Style");
  const zoomText = h("button", { type: "button", class: "icon-btn wb-zoom", title: "Fit the drawing", "aria-label": "Fit the drawing", onclick: () => fit() });
  const undoBtn = tap("undo", "Undo", () => step(past, future));
  const redoBtn = tap("redo", "Redo", () => step(future, past));
  const viewBar = bar("History and zoom", undoBtn, redoBtn, sep(), tap("minus", "Zoom out", () => zoomBy(1 / 1.25)), zoomText, tap("plus", "Zoom in", () => zoomBy(1.25)));
  const stage = h("div", { class: "wb-stage", "data-own-undo": "", tabindex: "0", role: "application", "aria-label": "Canvas" }, svg, hint,
    h("div", { class: "wb-dock top" }, toolBar), h("div", { class: "wb-dock bottom" }, styleBar, viewBar));
  const picker = ctx.uiSelect({ class: "wb-title", icon: "shapes", title: "Drawings", ariaLabel: "Drawings", options: [], placeholder: "New drawing",
    onchange: ({ value }) => { if (value !== (doc.id || "")) open(value); } });
  const ACTIONS = { rename, copy: duplicateDrawing, down: () => tidy("down"), right: () => tidy("right"), png: () => download("png"), svg: () => download("svg"), ask: () => ctx.reference(), remove };
  el.append(h("div", { class: "wb" },
    h("div", { class: "app-toolbar" }, picker, h("button", { type: "button", onclick: () => blank() }, icon("plus", 14), "New"), h("span", { class: "grow" }),
      ctx.uiSelect({ icon: "more", iconOnly: true, actionLabel: "Actions", title: "Drawing actions", ariaLabel: "Drawing actions",
        options: [{ value: "rename", label: "Rename", icon: "edit" }, { value: "copy", label: "Duplicate", icon: "copy" }, { value: "down", label: "Tidy downwards", icon: "layers" },
          { value: "right", label: "Tidy to the right", icon: "layers" }, { value: "png", label: "Download PNG", icon: "save" }, { value: "svg", label: "Download SVG", icon: "save" },
          { value: "ask", label: "Ask AI", icon: "at" }, { value: "remove", label: "Delete", icon: "trash" }],
        onchange: ({ value }) => { if (doc.id || value === "ask") ACTIONS[value](); else ctx.toast("Draw something first.", true); } })),
    stage));

  // ---- geometry

  const pen = document.createElement("canvas").getContext("2d");
  const family = getComputedStyle(document.documentElement).getPropertyValue("--font") || "sans-serif";
  const measure = (text, size) => { pen.font = `${size}px ${family}`; return pen.measureText(text).width; };

  const wrapped = new Map();
  /** The lines of a text no wider than `room`; a longer word is cut. */
  function wrap(text, room, size) {
    const key = `${room}|${size}|${text}`;
    if (wrapped.has(key)) return wrapped.get(key);
    const out = [];
    for (const para of text.split("\n")) {
      let row = "";
      for (let word of para.split(" ")) {
        if (row && measure(`${row} ${word}`, size) > room) { out.push(row); row = ""; }
        while (word.length > 1 && measure(word, size) > room) {
          let n = word.length - 1;
          while (n > 1 && measure(word.slice(0, n), size) > room) n--;
          out.push(word.slice(0, n));
          word = word.slice(n);
        }
        row = row ? `${row} ${word}` : word;
      }
      out.push(row);
    }
    if (wrapped.size > 2000) wrapped.clear();
    wrapped.set(key, out);
    return out;
  }

  /** The part of a shape that holds its words. */
  function inner(e) {
    const [kx, ky, top] = { diamond: [0.56, 0.6, 0], triangle: [0.5, 0.5, e.h * 0.2], ellipse: [0.74, 0.76, 0], cylinder: [1, 0.8, lid(e) * 0.7] }[e.type] || [1, 1, 0];
    return { w: Math.max(20, e.w * kx - (kx === 1 ? 20 : 0)), h: e.h * ky, cx: e.x + e.w / 2, cy: e.y + e.h / 2 + top };
  }
  const loopWords = (b) => [b.x + b.w + 22, b.y - 32];   // beside an arrow from a shape to itself
  const lid = (e) => Math.min(14, e.h * 0.18);

  function bounds(e) {
    if (e.type === "path") {
      const xs = e.points.map((p) => p[0]), ys = e.points.map((p) => p[1]);
      const x = Math.min(...xs), y = Math.min(...ys);
      return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
    }
    if (isLine(e)) {
      const { a, b } = ends(e);
      return { x: Math.min(a[0], b[0]), y: Math.min(a[1], b[1]), w: Math.abs(a[0] - b[0]), h: Math.abs(a[1] - b[1]) };
    }
    if (e.type === "text") {
      const rows = e.text.split("\n");
      return { x: e.x, y: e.y, w: Math.max(8, ...rows.map((r) => measure(r, e.size))), h: rows.length * e.size * LINE };
    }
    return { x: e.x, y: e.y, w: e.w, h: e.h };
  }

  function around(list) {
    const all = list.map(bounds);
    if (!all.length) return null;
    const x = Math.min(...all.map((b) => b.x)), y = Math.min(...all.map((b) => b.y));
    return { x, y, w: Math.max(...all.map((b) => b.x + b.w)) - x, h: Math.max(...all.map((b) => b.y + b.h)) - y };
  }

  function inside(e, [px, py], pad = 0) {
    const b = bounds(e), hw = b.w / 2 + pad, hh = b.h / 2 + pad;
    const dx = (px - b.x - b.w / 2) / (hw || 1), dy = (py - b.y - b.h / 2) / (hh || 1);
    if (Math.abs(dx) > 1 || Math.abs(dy) > 1) return false;
    if (e.type === "ellipse") return dx * dx + dy * dy <= 1;
    if (e.type === "diamond") return Math.abs(dx) + Math.abs(dy) <= 1;
    if (e.type === "triangle") return Math.abs(dx) <= (dy + 1) / 2;
    return true;
  }

  /** Where a line from a point in a shape to a point outside leaves it. */
  function edge(e, from, to) {
    if (inside(e, to, 5)) return to;
    let lo = 0, hi = 1;
    for (let i = 0; i < 18; i++) {
      const mid = (lo + hi) / 2;
      if (inside(e, [from[0] + (to[0] - from[0]) * mid, from[1] + (to[1] - from[1]) * mid], 5)) lo = mid; else hi = mid;
    }
    return [from[0] + (to[0] - from[0]) * hi, from[1] + (to[1] - from[1]) * hi];
  }

  // Arrows between the same two shapes lie side by side: "a|b" -> their ids. Made again when the elements change.
  let pairs = { of: null, map: new Map() };
  function lane(e) {
    if (pairs.of !== els) {
      pairs = { of: els, map: new Map() };
      for (const x of els) if (x.from && x.to) { const k = [x.from, x.to].sort().join("|"); pairs.map.set(k, [...(pairs.map.get(k) || []), x.id]); }
    }
    const all = pairs.map.get([e.from, e.to].sort().join("|")) || [e.id];
    return (all.indexOf(e.id) - (all.length - 1) / 2) * 22 * (e.from < e.to ? 1 : -1);
  }

  /** The visible ends of a line, stopping at the shapes it is attached to. */
  function ends(e) {
    const from = e.from && byId(e.from), to = e.to && byId(e.to);
    const mid = (x) => { const b = bounds(x); return [b.x + b.w / 2, b.y + b.h / 2]; };
    let a = from ? mid(from) : [e.x, e.y], b = to ? mid(to) : [e.x2, e.y2];
    if (from && to && from !== to) {
      const off = lane(e), len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
      const nx = (-(b[1] - a[1]) / len) * off, ny = ((b[0] - a[0]) / len) * off;
      a = [a[0] + nx, a[1] + ny]; b = [b[0] + nx, b[1] + ny];
    }
    return { a: from ? edge(from, a, b) : a, b: to ? edge(to, b, a) : b, loop: from && from === to ? bounds(from) : null };
  }

  // ---- drawing one element

  const paint = (e) => `var(--wb-${COLORS.includes(e.color) ? e.color : "black"})`;
  const stroke = (e) => ({ stroke: paint(e), "stroke-width": e.width, "stroke-linecap": "round", "stroke-linejoin": "round" });
  const filled = (e) => (e.fill === "none" ? { fill: "none" } : { fill: paint(e), "fill-opacity": e.fill === "soft" ? 0.16 : 1 });

  function words(lines, cx, cy, size, color, anchor = "middle") {
    const top = cy - (lines.length * size * LINE) / 2 + size * 1.0;
    return s("text", { "font-family": "var(--font)", "font-size": size, "text-anchor": anchor, fill: color },
      ...lines.map((t, i) => { const x = s("tspan", { x: round(cx), y: round(top + i * size * LINE) }); x.textContent = t || " "; return x; }));
  }

  function outline(e) {
    const { x, y, w, h: tall } = e;
    if (e.type === "rect") return ["rect", { x, y, width: w, height: tall, rx: Math.min(10, w / 4, tall / 4) }];
    if (e.type === "ellipse") return ["ellipse", { cx: x + w / 2, cy: y + tall / 2, rx: w / 2, ry: tall / 2 }];
    if (e.type === "diamond") return ["path", { d: `M${x + w / 2} ${y}L${x + w} ${y + tall / 2}L${x + w / 2} ${y + tall}L${x} ${y + tall / 2}Z` }];
    if (e.type === "triangle") return ["path", { d: `M${x + w / 2} ${y}L${x + w} ${y + tall}L${x} ${y + tall}Z` }];
    const r = lid(e);
    return ["path", { d: `M${x} ${y + r}A${w / 2} ${r} 0 0 1 ${x + w} ${y + r}V${y + tall - r}A${w / 2} ${r} 0 0 1 ${x} ${y + tall - r}Z` }];
  }

  function pathOf(e) {
    const p = e.points;
    const shut = e.fill !== "none" ? "Z" : "";
    if (!e.smooth || p.length < 3) return `M${p.map((q) => q.join(" ")).join("L")}${shut}`;
    let d = `M${p[0].join(" ")}`;
    for (let i = 1; i < p.length - 1; i++) d += `Q${p[i].join(" ")} ${round((p[i][0] + p[i + 1][0]) / 2)} ${round((p[i][1] + p[i + 1][1]) / 2)}`;
    return `${d}L${p.at(-1).join(" ")}${shut}`;
  }

  function lineParts(e) {
    let { a, b, loop } = ends(e);
    const out = [];
    const line = (d) => s("path", { d, fill: "none", ...stroke(e) });
    const f = ([x, y]) => `${round(x)} ${round(y)}`;
    let tip = b, back = a, d, at;
    if (loop) {
      const shape = byId(e.from), right = loop.x + loop.w, mid = [loop.x + loop.w / 2, loop.y + loop.h / 2];   // round the top right corner
      a = edge(shape, mid, [mid[0] + loop.w * 0.35, loop.y - 80]);
      b = edge(shape, mid, [right + 80, mid[1] - loop.h * 0.15]);
      const c1 = [a[0] + 8, loop.y - 48], c2 = [right + 48, b[1] - 12];
      d = `M${f(a)}C${f(c1)} ${f(c2)} ${f(b)}`;
      tip = b; back = c2; at = loopWords(loop);
      out.push(line(d));
    } else {
      d = `M${f(a)}L${f(b)}`;
      at = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    }
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, ux = (b[0] - a[0]) / len, uy = (b[1] - a[1]) / len;
    const showWords = e.text && editing?.el.id !== e.id;
    if (showWords) {
      const rows = wrap(e.text, 190, 14);
      const w = Math.max(...rows.map((r) => measure(r, 14))) / 2 + 6, tall = (rows.length * 14 * LINE) / 2 + 2;
      if (loop) out.push(words(rows, at[0], at[1], 14, paint(e), "start"));
      else {
        const cut = Math.min(w / (Math.abs(ux) || 1e-6), tall / (Math.abs(uy) || 1e-6));   // the line stops before the words
        if (cut * 2 + 34 < len) out.push(line(`M${f(a)}L${f([at[0] - ux * cut, at[1] - uy * cut])}`), line(`M${f([at[0] + ux * cut, at[1] + uy * cut])}L${f(b)}`));
        else {                                                                              // no room on the line: beside it
          const side = Math.abs(uy) * w + Math.abs(ux) * tall + 2;
          at = [at[0] + Math.abs(uy) * side, at[1] - Math.abs(ux) * side];
          out.push(line(d));
        }
        out.push(words(rows, at[0], at[1], 14, paint(e)));
      }
    } else if (!loop) out.push(line(d));
    if (e.type === "arrow" && Math.hypot(tip[0] - back[0], tip[1] - back[1]) > 1) {
      const turnTo = Math.atan2(tip[1] - back[1], tip[0] - back[0]), size = 9 + e.width * 1.5;
      const wing = (r) => f([tip[0] - Math.cos(turnTo + r) * size, tip[1] - Math.sin(turnTo + r) * size]);
      out.push(line(`M${wing(0.45)}L${f(tip)}L${wing(-0.45)}`));
    }
    return { out, d };
  }

  function drawEl(e) {
    const g = s("g", { class: "wb-el", "data-id": e.id });
    const busy = editing?.el.id === e.id;
    if (isLine(e)) {
      const { out, d } = lineParts(e);
      g.append(...out, s("path", { class: "wb-hit", d }));
      return g;
    }
    if (e.type === "path") {
      const d = pathOf(e);
      g.append(s("path", { d, ...filled(e), ...stroke(e) }), s("path", { class: `wb-hit${e.fill === "none" ? "" : " all"}`, d }));
      return g;
    }
    if (e.type === "text") {
      const b = bounds(e);
      if (!busy) g.append(words(e.text.split("\n"), e.x, b.y + b.h / 2, e.size, paint(e), "start"));
      g.append(s("rect", { class: "wb-hit all", x: b.x, y: b.y, width: b.w, height: b.h }));
      return g;
    }
    const [tag, attrs] = outline(e);
    g.append(s(tag, { ...attrs, ...filled(e), ...stroke(e) }));
    if (e.type === "cylinder") { const r = lid(e); g.append(s("path", { d: `M${e.x} ${e.y + r}A${e.w / 2} ${r} 0 0 0 ${e.x + e.w} ${e.y + r}`, fill: "none", ...stroke(e), ...(e.fill === "solid" ? { stroke: "var(--wb-on)" } : {}) })); }
    if (e.text && !busy) { const r = inner(e); g.append(words(wrap(e.text, r.w, WORDS), r.cx, r.cy, WORDS, e.fill === "solid" ? "var(--wb-on)" : "var(--wb-black)")); }
    // An empty outline is only grabbed by its edge, so what is inside it stays in reach.
    g.append(s(tag, { ...attrs, class: `wb-hit${e.fill === "none" && !e.text ? "" : " all"}` }));
    return g;
  }

  // ---- drawing the canvas

  const nodes = new Map();   // id -> {node, key}: what it was drawn from
  function draw() {
    scene.setAttribute("transform", `translate(${view.x} ${view.y}) scale(${view.z})`);
    const index = new Map(els.map((e) => [e.id, e]));
    for (const [id, n] of nodes) if (!index.has(id)) { n.node.remove(); nodes.delete(id); }
    els.forEach((e, i) => {
      const key = [e, index.get(e.from), index.get(e.to), e.from && e.to ? lane(e) : 0, editing?.el.id === e.id];
      let n = nodes.get(e.id);
      if (!n || key.some((k, j) => k !== n.key[j])) {
        const node = drawEl(e);
        n?.node.replaceWith(node);
        n = { node, key };
        nodes.set(e.id, n);
      }
      if (scene.children[i] !== n.node) scene.insertBefore(n.node, scene.children[i] || null);
    });
    drawOver();
    hint.hidden = !!els.length || !!editing || !!gesture;
    stage.style.setProperty("--gx", `${view.x}px`);
    stage.style.setProperty("--gy", `${view.y}px`);
    stage.style.setProperty("--grid", `${24 * view.z * (view.z < 0.4 ? 4 : 1)}px`);
    zoomText.textContent = `${Math.round(view.z * 100)}%`;
    undoBtn.disabled = !past.length;
    redoBtn.disabled = !future.length;
    placeEditor();
  }

  const toScreen = ([x, y]) => [x * view.z + view.x, y * view.z + view.y];

  function drawOver() {
    const kids = [];
    const frame = (b, cls, pad = 5) => { const [x, y] = toScreen([b.x, b.y]); return s("rect", { class: cls, x: x - pad, y: y - pad, width: b.w * view.z + pad * 2, height: b.h * view.z + pad * 2, rx: 4 }); };
    const chosen = els.filter((e) => selected.has(e.id));
    if (!editing) for (const e of chosen) {
      if (chosen.length === 1 && isLine(e)) {
        const { a, b, loop } = ends(e);
        if (!loop) for (const [name, p] of [["start", a], ["end", b]]) { const [cx, cy] = toScreen(p); kids.push(s("circle", { class: "wb-handle", "data-handle": name, cx, cy, r: 5.5 })); }
        else kids.push(frame(loop, "wb-sel"));
        continue;
      }
      const b = bounds(e);
      kids.push(frame(b, "wb-sel"));
      if (chosen.length === 1 && e.type !== "text") {
        for (const [name, px, py] of [["nw", 0, 0], ["ne", 1, 0], ["sw", 0, 1], ["se", 1, 1]]) {
          const [x, y] = toScreen([b.x + b.w * px, b.y + b.h * py]);
          kids.push(s("rect", { class: "wb-handle", "data-handle": name, x: x + (px ? 5 : -5) - 4, y: y + (py ? 5 : -5) - 4, width: 8, height: 8, rx: 2 }));
        }
      }
    }
    if (gesture?.goal) kids.push(frame(bounds(gesture.goal), "wb-sel goal"));
    if (gesture?.marquee) kids.push(frame(gesture.marquee, "wb-marquee", 0));
    over.replaceChildren(...kids);
  }

  function setTool(next) {
    editing?.done();
    tool = next;
    if (next !== "select") selected = new Set();
    stage.dataset.tool = next;
    for (const b of toolBar.querySelectorAll("button")) b.setAttribute("aria-pressed", String(b.dataset.tool === next));
    drawStyle();
    draw();
    stage.focus({ preventScroll: true });
  }

  function select(ids) {
    selected = new Set(ids);
    drawStyle();
    draw();
  }

  /** What can be set for what is chosen, or for what the tool draws next. */
  function drawStyle() {
    const chosen = els.filter((e) => selected.has(e.id));
    const of = chosen.length ? chosen : ["select", "hand", "eraser"].includes(tool) ? [] : [{ type: tool === "pen" ? "path" : tool, ...look }];
    styleBar.hidden = !of.length;
    if (!of.length) return;
    const now = (k) => (of.every((e) => (k in e ? e[k] : of[0][k]) === of[0][k]) ? of[0][k] : null);
    const set = (k, v) => () => {
      look[k] = v;
      ctx.state.look = { ...look };
      if (chosen.length) change(els.map((e) => (selected.has(e.id) && k in e ? { ...e, [k]: v } : e)));
      drawStyle();
      stage.focus({ preventScroll: true });
    };
    const pick = (k, v, title, attrs) => h("button", { type: "button", title, "aria-label": title, "aria-pressed": String(now(k) === v), onclick: set(k, v), ...attrs, class: `icon-btn ${attrs.class}` }, attrs.words);
    const kids = COLORS.map((c) => pick("color", c, c[0].toUpperCase() + c.slice(1), { class: "wb-swatch", style: { "--c": `var(--wb-${c})` } }));
    if (of.some((e) => "fill" in e && (e.type === "path" || SHAPES.includes(e.type)))) kids.push(sep(), ...[["none", "No fill"], ["soft", "Light fill"], ["solid", "Solid fill"]].map(([v, t]) => pick("fill", v, t, { class: "wb-fill", "data-fill": v })));
    if (of.some((e) => e.type !== "text")) kids.push(sep(), ...[[2, "Thin line"], [4, "Medium line"], [7, "Thick line"]].map(([v, t]) => pick("width", v, t, { class: "wb-width", style: { "--w": `${v}px` } })));
    if (of.some((e) => e.type === "text")) kids.push(sep(), ...[[16, "Small text", "S"], [20, "Medium text", "M"], [32, "Large text", "L"], [48, "Extra large text", "XL"]].map(([v, t, w]) => pick("size", v, t, { class: "wb-size", words: w })));
    if (chosen.length) kids.push(sep(), tap("layers", "Bring to front", () => layer(true)), tap("slides", "Send to back", () => layer(false)), tap("copy", "Duplicate", () => paste(chosen)), tap("trash", "Delete", () => erase(selected)));
    styleBar.replaceChildren(...kids);
  }

  // ---- changes, history and saving

  /** Record how `before` became the elements now on screen, for Undo and (unless it came from the server) saving. */
  function commit(before, save = true) {
    const was = new Map(before.map((e) => [e.id, e])), now = new Map(els.map((e) => [e.id, e]));
    const entry = { from: new Map(), to: new Map(), orderFrom: before.map((e) => e.id), orderTo: els.map((e) => e.id) };
    for (const [id, e] of now) if (was.get(id) !== e) { entry.from.set(id, was.get(id) || null); entry.to.set(id, e); }
    for (const [id, e] of was) if (!now.has(id)) { entry.from.set(id, e); entry.to.set(id, null); }
    if (!entry.to.size && entry.orderFrom.join() === entry.orderTo.join()) return;
    past.push(entry);
    if (past.length > 200) past.shift();
    future = [];
    if (save) { toSave(entry.to.keys()); fitted = false; }
    draw();
  }

  function change(next) {
    const before = els;
    els = next;
    commit(before);
  }

  function step(from, to) {
    if (gesture) return;
    editing?.done();
    const entry = from.pop();
    if (!entry) return;
    const undo = from === past;
    const now = new Map(els.map((e) => [e.id, e]));
    for (const [id, e] of undo ? entry.from : entry.to) if (e) now.set(id, e); else now.delete(id);
    const order = new Map((undo ? entry.orderFrom : entry.orderTo).map((id, i) => [id, i]));
    els = [...now.values()].sort((a, b) => (order.get(a.id) ?? 1e9) - (order.get(b.id) ?? 1e9));
    to.push(entry);
    toSave(entry.to.keys());
    select([...selected].filter((id) => now.has(id)));
  }

  const unsaved = new Set();
  let timer = null, saving = null, stale = false;
  function toSave(ids) {
    for (const id of ids) unsaved.add(id);
    clearTimeout(timer);
    timer = setTimeout(flush, 250);
  }

  /** Send what changed. One at a time; what changes meanwhile goes with the next. Resolves false if it failed. */
  async function flush() {
    clearTimeout(timer);
    timer = null;
    while (saving) await saving;
    if (timer === null && (unsaved.size || (doc.orderSaved && doc.orderSaved !== els.map((e) => e.id).join()))) {
      const mine = doc, ids = [...unsaved], now = new Map(els.map((e) => [e.id, e])), order = els.map((e) => e.id);
      unsaved.clear();
      let ok = true;
      saving = (async () => {
        try {
          if (mine.id) {
            const r = await ctx.call("save_changes", { drawing_id: mine.id, put: ids.map((i) => now.get(i)).filter(Boolean), remove: ids.filter((i) => !now.has(i)), order });
            const alone = r.was === mine.rev;
            mine.rev = alone ? r.rev : "";      // someone else changed it too: load what they did
            if (!alone) stale = true;
          } else {
            const made = await ctx.call("new_drawing", { title: mine.title, elements: [...now.values()] });
            Object.assign(mine, { id: made.id, title: made.title, rev: made.rev });
            if (doc === mine) ctx.setParams({ drawing: made.id });
            loadList();
          }
          mine.orderSaved = order.join();
        } catch (e) {
          ok = false;
          if (doc === mine) for (const i of ids) unsaved.add(i);   // tried again with the next change
          fail(e);
        }
      })();
      await saving;
      saving = null;
      if (!ok) return false;
    }
    if (stale && !gesture && !editing && !timer) reload();
    return true;
  }

  /** The drawing changed somewhere else: by the assistant, by Undo in the chat, or in another panel. */
  async function reload() {
    if (!doc.id) return;
    if (gesture || editing || timer || saving || unsaved.size) { stale = true; return; }
    stale = false;
    const mine = doc, asked = mine.rev;
    let r;
    try { r = await ctx.call("load", { drawing_id: mine.id }); } catch (e) {
      if (doc === mine && /no longer exists/.test(e.message)) { turn++; use({ id: null, title: "", rev: "" }, []); } else fail(e);
      return;
    }
    if (doc !== mine || r.rev === mine.rev) return;
    if (mine.rev !== asked) return reload();   // saved meanwhile: what came back may be older
    if (gesture || editing || timer || saving || unsaved.size) { stale = true; return; }
    const before = els, had = new Map(els.map((e) => [e.id, e]));
    // An attached end is worked out from its shape, so the numbers stored for it do not count as a change.
    const plain = (e) => JSON.stringify(Object.entries(e).filter(([k]) => !(e.from && (k === "x" || k === "y")) && !(e.to && (k === "x2" || k === "y2"))).sort());
    els = r.elements.map((e) => (had.has(e.id) && plain(had.get(e.id)) === plain(e) ? had.get(e.id) : e));
    Object.assign(mine, { title: r.title, rev: r.rev, orderSaved: els.map((e) => e.id).join() });
    commit(before, false);
    select([...selected].filter((id) => byId(id)));
    const b = around(els.filter((e) => had.get(e.id) !== e));    // what is new or different should be in sight
    if (!b) return;
    const [left, top] = toScreen([b.x, b.y]), [right, low] = toScreen([b.x + b.w, b.y + b.h]), room = clear();
    if (fitted || left < 0 || top < room.top || right > stage.clientWidth || low > stage.clientHeight - room.low) fit();
  }

  // ---- things to do with elements

  function erase(ids) {
    const gone = new Set(ids);
    if (!gone.size) return;
    change(els.filter((e) => !gone.has(e.id) && !gone.has(e.from) && !gone.has(e.to)));
    select([...selected].filter((id) => byId(id)));
  }

  function layer(front) {
    const chosen = els.filter((e) => selected.has(e.id)), rest = els.filter((e) => !selected.has(e.id));
    change(front ? [...rest, ...chosen] : [...chosen, ...rest]);
  }

  const shift = (e, dx, dy) => (e.type === "path" ? { ...e, points: e.points.map(([x, y]) => [round(x + dx), round(y + dy)]) }
    : { ...e, x: round(e.x + dx), y: round(e.y + dy), ...(isLine(e) ? { x2: round(e.x2 + dx), y2: round(e.y2 + dy) } : {}) });

  function paste(list) {
    if (!list.length) return;
    const names = new Map(list.map((e) => [e.id, newId()]));
    const made = list.map((e) => {
      const line = isLine(e) && ends(e);
      const c = shift(line ? { ...e, x: line.a[0], y: line.a[1], x2: line.b[0], y2: line.b[1] } : e, 24, 24);
      c.id = names.get(e.id);
      for (const k of ["from", "to"]) if (k in c) { if (names.has(c[k])) c[k] = names.get(c[k]); else delete c[k]; }
      return c;
    });
    change([...els, ...made]);
    select(made.map((e) => e.id));
  }

  // ---- the pointer

  const point = (e) => { const r = stage.getBoundingClientRect(); return [(e.clientX - r.left - view.x) / view.z, (e.clientY - r.top - view.y) / view.z]; };
  const under = (e) => { const n = document.elementFromPoint(e.clientX, e.clientY)?.closest?.(".wb-el"); return n && scene.contains(n) ? byId(n.dataset.id) : null; };
  /** The shape an arrow end dropped here would hold on to. */
  const holder = (p, not) => els.findLast((e) => e.id !== not && (SHAPES.includes(e.type) || e.type === "text") && inside(e, p, 6));

  stage.addEventListener("pointerdown", (e) => {
    if (e.target.closest(".wb-bar, .wb-edit") || gesture) return;
    if (editing) { editing.done(); if (tool === "text") return void setTool("select"); }
    stage.focus({ preventScroll: true });
    const p = point(e), start = [e.clientX, e.clientY], before = els;
    const begin = (g) => { gesture = { before, ...g }; stage.setPointerCapture(e.pointerId); e.preventDefault(); };
    if (e.button === 1 || (e.button === 0 && (tool === "hand" || spaceDown))) {
      const from = { ...view };
      fitted = false;
      stage.classList.add("panning");
      return begin({ move: (m) => { view = { ...from, x: from.x + m.clientX - start[0], y: from.y + m.clientY - start[1] }; }, end: () => stage.classList.remove("panning") });
    }
    if (e.button !== 0) return;
    const add = (made) => { els = [...els, made]; return made.id; };
    const put = (id, more) => { els = els.map((x) => (x.id === id ? { ...x, ...more } : x)); };
    const base = { id: newId(), color: look.color, width: look.width };

    if (tool === "text") { e.preventDefault(); return void write({ id: newId(), type: "text", x: round(p[0]), y: round(p[1] - look.size * LINE / 2), text: "", size: look.size, color: look.color, width: 2 }, true); }
    if (tool === "eraser") {
      const rub = (m) => { const hit = under(m); if (hit) { els = els.filter((x) => x !== hit && x.from !== hit.id && x.to !== hit.id); } };
      begin({ move: rub, end: () => commit(before) });
      rub(e);
      return draw();
    }
    if (tool === "pen") {
      const points = [p.map(round)];
      const id = add({ ...base, type: "path", points: [points[0], [points[0][0] + 0.1, points[0][1]]], smooth: true, fill: look.fill });
      return begin({
        move: (m) => {
          for (const c of m.getCoalescedEvents?.().length ? m.getCoalescedEvents() : [m]) {
            const q = point(c);
            if (points.length < 4900 && Math.hypot(q[0] - points.at(-1)[0], q[1] - points.at(-1)[1]) * view.z > 2.5) points.push(q.map(round));
          }
          if (points.length > 1) put(id, { points: [...points] });
        },
        end: () => commit(before),
      });
    }
    if (tool === "arrow" || tool === "line") {
      const from = holder(p);
      const id = add({ ...base, type: tool, x: round(p[0]), y: round(p[1]), x2: round(p[0]), y2: round(p[1]), text: "", ...(from ? { from: from.id } : {}) });
      return begin({
        move: (m) => { dragEnd(id, "end", point(m)); },
        end: (m) => {
          const moved = Math.hypot(m.clientX - start[0], m.clientY - start[1]) > 6;
          if (!moved) els = before;
          commit(before);
          setTool("select");
          if (moved) select([id]);
        },
      });
    }
    if (SHAPES.includes(tool)) {
      const id = add({ ...base, type: tool, x: round(p[0]), y: round(p[1]), w: 1, h: 1, text: "", fill: look.fill });
      return begin({
        move: (m) => {
          const q = point(m);
          let w = q[0] - p[0], tall = q[1] - p[1];
          if (m.shiftKey) { const side = Math.max(Math.abs(w), Math.abs(tall)); w = side * (Math.sign(w) || 1); tall = side * (Math.sign(tall) || 1); }
          put(id, { x: round(Math.min(p[0], p[0] + w)), y: round(Math.min(p[1], p[1] + tall)), w: round(Math.max(1, Math.abs(w))), h: round(Math.max(1, Math.abs(tall))) });
        },
        end: () => {
          const made = byId(id);
          if (made.w < 6 && made.h < 6) put(id, { x: round(p[0] - 70), y: round(p[1] - 40), w: 140, h: 80 });   // a click: a usual size
          commit(before);
          setTool("select");
          select([id]);
        },
      });
    }

    // Select: a handle, an element, or a box around several.
    const handle = e.target.dataset?.handle;
    if (handle) {
      const [one] = els.filter((x) => selected.has(x.id));
      if (isLine(one)) return begin({ move: (m) => dragEnd(one.id, handle, point(m)), end: () => commit(before) });
      const b = bounds(one), left = handle.includes("w"), top = handle.includes("n");
      const fx = left ? b.x + b.w : b.x, fy = top ? b.y + b.h : b.y;         // the corner that stays
      return begin({
        move: (m) => {
          const q = point(m);
          let w = Math.max(8, left ? fx - q[0] : q[0] - fx), tall = Math.max(8, top ? fy - q[1] : q[1] - fy);
          if (m.shiftKey && b.w && b.h) { const k = Math.max(w / b.w, tall / b.h); w = b.w * k; tall = b.h * k; }
          const x = left ? fx - w : fx, y = top ? fy - tall : fy;
          if (one.type === "path") put(one.id, { points: one.points.map(([px, py]) => [round(x + (px - b.x) * (w / (b.w || 1))), round(y + (py - b.y) * (tall / (b.h || 1)))]) });
          else put(one.id, { x: round(x), y: round(y), w: round(w), h: round(tall) });
        },
        end: () => commit(before),
      });
    }
    const hit = under(e);
    if (hit) {
      if (e.shiftKey) { const next = new Set(selected); if (!next.delete(hit.id)) next.add(hit.id); return select(next); }
      if (!selected.has(hit.id)) select([hit.id]);
      const mine = new Set(selected);
      return begin({
        move: (m) => {
          const dx = (m.clientX - start[0]) / view.z, dy = (m.clientY - start[1]) / view.z;
          if (els === before && Math.hypot(m.clientX - start[0], m.clientY - start[1]) < 3) return;
          els = before.map((x) => (mine.has(x.id) ? shift(x, dx, dy) : x));
        },
        end: () => commit(before),
      });
    }
    const kept = e.shiftKey ? [...selected] : [];
    select(kept);
    begin({
      move: (m) => {
        const q = point(m);
        const box = { x: Math.min(p[0], q[0]), y: Math.min(p[1], q[1]), w: Math.abs(q[0] - p[0]), h: Math.abs(q[1] - p[1]) };
        gesture.marquee = box;
        selected = new Set([...kept, ...els.filter((x) => { const b = bounds(x); return b.x >= box.x && b.y >= box.y && b.x + b.w <= box.x + box.w && b.y + b.h <= box.y + box.h; }).map((x) => x.id)]);
      },
      end: () => {},
    });
  });

  function dragEnd(id, which, p) {
    const one = byId(id), other = which === "end" ? one.from : one.to;
    const goal = holder(p, other);
    gesture.goal = goal || null;
    const { from, to, ...rest } = one;
    const link = which === "end" ? { ...(from ? { from } : {}), ...(goal ? { to: goal.id } : {}) } : { ...(to ? { to } : {}), ...(goal ? { from: goal.id } : {}) };
    const next = { ...rest, ...link, ...(which === "end" ? { x2: round(p[0]), y2: round(p[1]) } : { x: round(p[0]), y: round(p[1]) }) };
    els = els.map((x) => (x.id === id ? next : x));
  }

  let frame = 0;
  stage.addEventListener("pointermove", (e) => {
    if (!gesture) return;
    gesture.move(e);
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; draw(); });
  });
  function finish(e) {
    if (!gesture) return;
    const g = gesture;
    if (e.type === "pointercancel") { gesture = null; els = g.before; stage.classList.remove("panning"); draw(); } else {
      gesture = null;
      g.end(e);
      drawStyle();
      draw();
    }
    if (stale) flush();
  }
  stage.addEventListener("pointerup", finish);
  stage.addEventListener("pointercancel", finish);

  stage.addEventListener("dblclick", (e) => {
    if (tool !== "select" || e.target.closest(".wb-bar, .wb-edit")) return;
    const hit = under(e), p = point(e);
    if (hit) { if (hit.type !== "path") write(hit); return; }
    write({ id: newId(), type: "text", x: round(p[0]), y: round(p[1] - look.size * LINE / 2), text: "", size: look.size, color: look.color, width: 2 }, true);
  });

  stage.addEventListener("wheel", (e) => {
    if (e.target.closest(".wb-bar")) return;
    e.preventDefault();
    if (e.ctrlKey || e.metaKey) { const r = stage.getBoundingClientRect(); return zoomBy(Math.exp(-Math.max(-60, Math.min(60, e.deltaY)) * 0.01), [e.clientX - r.left, e.clientY - r.top]); }
    const k = e.deltaMode === 1 ? 20 : 1;
    fitted = false;
    view = { ...view, x: view.x - (e.shiftKey && !e.deltaX ? e.deltaY : e.deltaX) * k, y: view.y - (e.shiftKey && !e.deltaX ? 0 : e.deltaY) * k };
    draw();
  }, { passive: false });

  function zoomBy(k, at = [stage.clientWidth / 2, stage.clientHeight / 2]) {
    const z = Math.max(0.1, Math.min(5, view.z * k));
    fitted = false;
    view = { z, x: at[0] - ((at[0] - view.x) * z) / view.z, y: at[1] - ((at[1] - view.y) * z) / view.z };
    draw();
  }

  const clear = () => ({ top: toolBar.offsetHeight + 24, low: viewBar.offsetHeight + 24 });   // what the bars cover

  /** Show the whole drawing, clear of the bars. */
  function fit() {
    const b = around(els), W = stage.clientWidth, H = stage.clientHeight;
    if (!W) return;
    if (!b) view = { x: 0, y: 0, z: 1 };
    else {
      const { top, low } = clear();
      const z = Math.max(0.1, Math.min(1.2, (W - 60) / (b.w || 1), (H - top - low) / (b.h || 1)));
      view = { z, x: W / 2 - (b.x + b.w / 2) * z, y: top + (H - top - low) / 2 - (b.y + b.h / 2) * z };
    }
    fitted = true;
    draw();
  }

  // ---- writing on things

  function write(target, fresh = false) {
    editing?.done();
    const before = els;
    if (fresh) els = [...els, target];
    const box = h("textarea", { class: "wb-edit", "aria-label": "Text", spellcheck: "true", value: target.text });
    let closed = false;
    const done = (keep = true) => {
      if (closed) return;
      closed = true;
      const text = keep ? box.value.trimEnd() : target.text;
      editing = null;
      box.remove();
      els = before;
      if (target.type === "text" && !text.trim()) { if (!fresh) erase([target.id]); } else if (fresh) change([...before, { ...target, text }]);
      else if (text !== target.text) {
        const next = { ...target, text };
        if (SHAPES.includes(target.type)) {       // room for all the words
          const need = wrap(text, inner(next).w, WORDS).length * WORDS * LINE + 14, has = inner(next).h;
          if (need > has) next.h = round((target.h * need) / has);
        }
        change(els.map((e) => (e.id === target.id ? next : e)));
      }
      if (tool === "text") setTool("select");
      select(byId(target.id) ? [target.id] : []);
      if (stale) flush();
    };
    editing = { el: target, box, done };
    box.addEventListener("input", placeEditor);
    box.addEventListener("blur", () => done());
    box.addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Escape" || (e.key === "Enter" && (e.metaKey || e.ctrlKey))) { e.preventDefault(); done(); stage.focus({ preventScroll: true }); }
    });
    stage.append(box);
    draw();
    box.focus({ preventScroll: true });
    box.select();
  }

  function placeEditor() {
    if (!editing) return;
    const { el: e, box } = editing;
    const size = e.type === "text" ? e.size : isLine(e) ? 14 : WORDS;
    const rows = box.value.split("\n");
    let w, x, y, tall;
    if (e.type === "text") {
      w = Math.max(size, ...rows.map((r) => measure(r, size))) + size * 0.6; x = e.x; y = e.y; tall = rows.length * size * LINE;
    } else {
      let cx, cy;
      if (isLine(e)) { const { a, b, loop } = ends(e); [cx, cy] = loop ? [loopWords(loop)[0] + 95, loopWords(loop)[1]] : [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]; w = 190; } else ({ cx, cy, w } = inner(e));
      tall = wrap(box.value, w, size).length * size * LINE;
      x = cx - w / 2; y = cy - tall / 2;
    }
    const [left, top] = toScreen([x, y]);
    Object.assign(box.style, { left: `${left}px`, top: `${top}px`, width: `${w}px`, height: `${tall}px`, fontSize: `${size}px`, transform: `scale(${view.z})`,
      textAlign: e.type === "text" ? "left" : "center", whiteSpace: e.type === "text" ? "pre" : "pre-wrap", color: e.fill === "solid" ? "var(--wb-on)" : SHAPES.includes(e.type) ? "var(--wb-black)" : paint(e) });
  }

  // ---- keys

  stage.addEventListener("keydown", (e) => {
    if (e.target !== stage && (e.key === " " || e.key === "Enter" || !e.target.closest(".wb-bar"))) return;   // a button's own keys
    const mod = e.metaKey || e.ctrlKey, key = e.key.toLowerCase();
    const chosen = () => els.filter((x) => selected.has(x.id));
    const nudge = { arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, -1], arrowdown: [0, 1] }[key];
    let run = null;
    if (mod && key === "z") run = () => (e.shiftKey ? step(future, past) : step(past, future));
    else if (mod && key === "y") run = () => step(future, past);
    else if (mod && key === "a") run = () => { setTool("select"); select(els.map((x) => x.id)); };
    else if (mod && key === "d") run = () => paste(chosen());
    else if (mod && (key === "c" || key === "x") && selected.size) run = () => { clipboard = chosen(); if (key === "x") erase(selected); };
    else if (mod && key === "v" && clipboard.length) run = () => paste(clipboard);
    else if (mod || e.altKey) return;
    else if (key === "delete" || key === "backspace") run = () => erase(selected);
    else if (key === "escape" && (selected.size || tool !== "select")) run = () => { setTool("select"); select([]); };
    else if (key === "enter" && selected.size === 1) run = () => { const [one] = chosen(); if (one.type !== "path") write(one); };
    else if (nudge && selected.size) run = () => { const k = e.shiftKey ? 10 : 1; change(els.map((x) => (selected.has(x.id) ? shift(x, nudge[0] * k, nudge[1] * k) : x))); };
    else if (key === " ") run = () => { spaceDown = true; };
    else { const t = TOOLS.find((x) => x && x[3] === key); if (t) run = () => setTool(t[0]); }
    if (!run) return;
    e.preventDefault();
    e.stopPropagation();
    if (!gesture) run();
  });
  stage.addEventListener("keyup", (e) => { if (e.key === " ") spaceDown = false; });
  stage.addEventListener("blur", () => { spaceDown = false; });

  // ---- drawings

  function use(next, elements) {
    doc = next;
    els = elements;
    past = [];
    future = [];
    unsaved.clear();
    stale = false;
    selected = new Set();
    setTool("select");
    fit();
    ctx.setParams(doc.id ? { drawing: doc.id } : {});
    drawList();
  }

  /** Save before leaving; if that fails the owner chooses, so nothing is lost without a word. */
  async function leave() {
    editing?.done();
    if (await flush() && !unsaved.size) return true;
    return ctx.uiConfirm({ title: "Not saved", message: "The last changes could not be saved. Leave without them?", confirmLabel: "Leave", danger: true });
  }

  async function open(id) {
    const mine = ++turn;
    if (id === doc.id) return reload();
    if (!await leave() || mine !== turn) return drawList();
    try {
      const r = await ctx.call("load", { drawing_id: id });
      if (mine !== turn) return;
      use({ id: r.id, title: r.title, rev: r.rev, orderSaved: r.elements.map((e) => e.id).join() }, r.elements);
      if (!drawings.some((d) => d.id === id)) loadList();
    } catch (e) { fail(e); loadList(); }
  }

  async function blank() {
    const mine = ++turn;
    if (!doc.id && !els.length) return setTool("select");
    if (!await leave() || mine !== turn) return;
    use({ id: null, title: "", rev: "" }, []);
  }

  function drawList() {
    const now = drawings.find((d) => d.id === doc.id);
    if (now && doc.title) now.title = doc.title;
    picker.setOptions([...(doc.id ? [] : [{ value: "", label: "New drawing", icon: "plus" }]), ...drawings.map((d) => ({ value: d.id, label: d.title, icon: "shapes" }))], doc.id || "");
  }

  async function loadList() {
    try { drawings = await ctx.call("list_drawings"); } catch (e) { fail(e); }
    drawList();
  }

  async function rename() {
    const title = (await ctx.uiPrompt({ title: "Rename the drawing", value: doc.title, confirmLabel: "Rename" }))?.trim();
    if (!title || title === doc.title) return;
    await flush();
    const mine = doc;
    try { Object.assign(mine, await ctx.call("rename_drawing", { drawing_id: mine.id, title })); loadList(); } catch (e) { fail(e); }
  }

  async function duplicateDrawing() {
    if (!await flush()) return;
    try { const made = await ctx.call("new_drawing", { title: `${doc.title} copy`, elements: els }); await loadList(); open(made.id); } catch (e) { fail(e); }
  }

  async function tidy(direction) {
    if (!await flush()) return;
    try { await ctx.call("tidy_drawing", { drawing: doc.id, direction }); await reload(); fit(); } catch (e) { fail(e); }
  }

  async function remove() {
    if (!await ctx.uiConfirm({ title: "Delete the drawing", message: `Delete "${doc.title}"?`, confirmLabel: "Delete", danger: true })) return;
    clearTimeout(timer);
    timer = null;
    while (saving) await saving;
    unsaved.clear();
    const id = doc.id;
    turn++;
    use({ id: null, title: "", rev: "" }, []);
    try { await ctx.call("delete_drawing", { drawing: id }); } catch (e) { fail(e); }
    loadList();
  }

  /** The drawing as a file: always in the light colours, on white. */
  async function download(kind) {
    const b = around(els);
    if (!b) return ctx.toast("There is nothing to download yet.", true);
    const pad = 40, w = Math.ceil(b.w + pad * 2), tall = Math.ceil(b.h + pad * 2);
    const copy = scene.cloneNode(true);
    copy.removeAttribute("transform");
    copy.querySelectorAll(".wb-hit").forEach((n) => n.remove());
    const page = s("svg", { xmlns: NS, viewBox: `${round(b.x - pad)} ${round(b.y - pad)} ${w} ${tall}`, width: w, height: tall },
      s("rect", { x: round(b.x - pad), y: round(b.y - pad), width: w, height: tall, fill: "#ffffff" }), copy);
    const light = { black: "#2a2824", gray: "#7c7a74", red: "#c93b37", orange: "#c4661a", yellow: "#a67c00", green: "#2f7d4f", blue: "#2f66b5", purple: "#7a52c0", pink: "#bd4684", on: "#ffffff" };
    for (const n of page.querySelectorAll("*")) for (const k of ["fill", "stroke", "font-family"]) {
      const v = n.getAttribute(k);
      if (v?.startsWith("var(--wb-")) n.setAttribute(k, light[v.slice(9, -1)]);
      else if (v === "var(--font)") n.setAttribute(k, "Inter, system-ui, sans-serif");
    }
    const code = new Blob([new XMLSerializer().serializeToString(page)], { type: "image/svg+xml" });
    const save = (blob) => {
      const url = URL.createObjectURL(blob);
      h("a", { href: url, download: `${doc.title.replace(/[\\/:*?"<>|]+/g, " ").trim() || "drawing"}.${kind}` }).click();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
    };
    if (kind === "svg") return save(code);
    const url = URL.createObjectURL(code);
    try {
      const img = new Image();
      img.src = url;
      await img.decode();
      const k = Math.min(2, 8000 / Math.max(w, tall));
      const canvas = h("canvas", { width: Math.round(w * k), height: Math.round(tall * k) });
      canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
      const png = await new Promise((r) => canvas.toBlob(r, "image/png"));
      if (!png) throw new Error("The picture could not be made. Download the SVG instead.");
      save(png);
    } catch (e) { fail(e); } finally { URL.revokeObjectURL(url); }
  }

  // ---- start

  ctx.on("server:app_data", (m) => { if (m.app === ctx.app) { loadList(); reload(); } });
  ctx.on("server:undone", () => { loadList(); reload(); });
  const sizes = new ResizeObserver(() => { if (fitted && !gesture && !editing) fit(); });
  sizes.observe(stage);
  ctx.onClose(() => { editing?.done(); if (timer || unsaved.size) flush(); sizes.disconnect(); cancelAnimationFrame(frame); });
  ctx.expose({
    refresh: () => { loadList(); reload(); },
    current: () => {
      if (!doc.id) return "";
      const names = els.filter((e) => selected.has(e.id)).map((e) => (e.text ? `"${e.text}"` : e.type) + ` (id ${e.id})`);
      return `the drawing "${doc.title}"${names.length ? `, with ${names.slice(0, 6).join(", ")} selected` : ""}`;
    },
    context: () => (doc.id ? { label: doc.title, detail: `drawing "${doc.title}"` } : null),
    navigate: (p) => { if (p.drawing) open(p.drawing); },
  });
  setTool("select");
  loadList().then(() => {
    const first = ctx.params.drawing || drawings[0]?.id;
    if (first && !doc.id && !els.length && !turn) open(first);
  });
}
