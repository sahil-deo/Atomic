// Liquid glass: bends what is behind an element at its rim, and slides one glass pill between the choices of a
// tab strip. Everything is attached here by class name, so apps only write their usual markup. The other themes keep
// the pill, drawn flat by their own CSS, and have no lenses.

import { h } from "./dom.js";

const calm = matchMedia("(prefers-reduced-motion: reduce)");
// Only Chromium draws SVG filters in backdrop-filter. The others still claim support through CSS.supports, so the
// engine is checked by name; they get the plain frosted look in app.css.
const canRefract = /Chrome\/\d/.test(navigator.userAgent);

const isGlass = () => (document.documentElement.dataset.style || "glass") === "glass";

/* ---- which elements are glass ---- */

// rim: width of the curved edge; depth: how far it bends; frost: blur in the flat middle, for glass that carries text;
// tall: how much of the bend applies up and down, less for a pill hardly taller than the label it lies on.
const LENSES = [
  [".glide", { rim: 11, depth: 12, tall: 0.35 }],
  [".chat-composer, .toast, .voice-pill, .jump-latest, .drop-float, .drag-ghost", { rim: 14, depth: 20, frost: 7 }],
  [".sidebar, .statusbar", { rim: 16, depth: 22, frost: 9 }],
  [".ui-menu, .ui-dialog, .layout-pop, .bar, .settings-modal, .prompt-modal, .app-acct-modal, .popup, .cal-detail, .keep-modal, .slk-suggest, .wb-bar, .floating",
    { rim: 18, depth: 20, frost: 13 }],
];
const ANY_LENS = LENSES.map(([sel]) => sel).join(", ");

// Strips with one chosen button. The pill can be dragged along the ones in DRAGGABLE.
const TRACKS = ".segmented, .cal-seg, .set-nav, .tabbar, .keep-tabs, .sg-tabs, .tg-filters, .telem-filters, .files-tabs";
const DRAGGABLE = ".segmented, .cal-seg, .keep-tabs, .sg-tabs";
const CHOSEN = ":scope > :is(button, .tab):is(.active, .on, [aria-selected=true], [aria-pressed=true])";

/* ---- the lens ---- */

// How far a ray lands from where it entered, t = 0 at the rim to 1 where the glass is flat. The rim is a convex
// squircle; light bends by Snell's law with glass at n = 1.5.
function rimBend(t) {
  const u = 1 - Math.max(t, 0.02);
  const height = (1 - u ** 4) ** 0.25;
  const tilt = Math.atan(u ** 3 / (1 - u ** 4) ** 0.75);
  return Math.tan(tilt - Math.asin(Math.sin(tilt) / 1.5)) * (height + 0.6);
}
const STEPS = 256;
const BEND = Array.from({ length: STEPS + 1 }, (_, i) => rimBend(i / STEPS));
const BEND_MAX = Math.max(...BEND);

function toUrl(img) {
  const canvas = Object.assign(document.createElement("canvas"), { width: img.width, height: img.height });
  canvas.getContext("2d").putImageData(img, 0, 0);
  return canvas.toDataURL();
}

// bend: red and green hold the x and y shift, mid-grey is none. mask: white at the rim, black in the flat middle.
// Two images, because the display's colour conversion leaks one channel into another.
function drawMaps(w, h, radius, rim, tall) {
  const bend = new ImageData(w, h), mask = new ImageData(w, h);
  new Uint32Array(bend.data.buffer).fill(0xff808080);
  new Uint32Array(mask.data.buffer).fill(0xff000000);
  const reach = Math.ceil(Math.max(rim, radius));
  for (let y = 0; y < h; y++) {
    const edgeRow = y < reach || y >= h - reach;
    for (let x = 0; x < w; x++) {
      if (!edgeRow && x === reach && w - reach > x) x = w - reach;   // the flat middle is already filled in
      const px = x + 0.5 - w / 2, py = y + 0.5 - h / 2;
      const qx = Math.abs(px) - (w / 2 - radius), qy = Math.abs(py) - (h / 2 - radius);
      const ox = Math.max(qx, 0), oy = Math.max(qy, 0), len = Math.hypot(ox, oy);
      const t = Math.max(0, (radius - len - Math.min(Math.max(qx, qy), 0)) / rim);
      if (t >= 1) continue;
      let nx = 0, ny = 0;
      if (len > 0) { nx = (ox / len) * Math.sign(px); ny = (oy / len) * Math.sign(py); }
      else if (qx > qy) nx = Math.sign(px);
      else ny = Math.sign(py);
      const b = BEND[Math.round(t * STEPS)] / BEND_MAX, i = (y * w + x) * 4, edge = 255 * (1 - t * t * (3 - 2 * t));
      bend.data[i] = 127.5 - nx * b * 127.5;
      bend.data[i + 1] = 127.5 - ny * tall * b * 127.5;
      mask.data[i] = mask.data[i + 1] = mask.data[i + 2] = edge;
    }
  }
  return { bend: toUrl(bend), mask: toUrl(mask) };
}
const drawn = new Map();   // the last sizes used: menus and pills come back at the same size again and again
function lensMaps(...size) {
  const key = size.join("x");
  const maps = drawn.get(key) || drawMaps(...size);
  drawn.delete(key);
  drawn.set(key, maps);
  if (drawn.size > 40) drawn.delete(drawn.keys().next().value);
  return maps;
}

const FRINGE = 0.12;   // red bends a little more than blue
let defs = null, count = 0;
const lenses = new WeakMap();   // element -> { opts, size, filter, timer }

function buildLens(el, lens) {
  const { rim, depth, frost = 0, tall = 1 } = lens.opts;
  const w = el.offsetWidth, hgt = el.offsetHeight;
  const radius = Math.min(parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0, w / 2, hgt / 2);
  const id = `lens-${++count}`;
  // Chromium converts filter colours to the display's own curve, so mid-grey reads as a small shift. Moving the
  // source back by the same grey first cancels it on any display.
  const channel = (name, row, k) => `
    <feDisplacementMap in="SourceGraphic" in2="still" scale="${-2 * depth * k}" xChannelSelector="R" yChannelSelector="G" result="${name}Level"/>
    <feDisplacementMap in="${name}Level" in2="map" scale="${2 * depth * k}" xChannelSelector="R" yChannelSelector="G" result="${name}Bent"/>
    <feColorMatrix in="${name}Bent" values="${[0, 1, 2].map((n) => (n === row ? [0, 1, 2].map((c) => +(c === row)).join(" ") + " 0 0" : "0 0 0 0 0")).join(" ")} 0 0 0 1 0" result="${name}"/>`;
  const next = document.createElementNS("http://www.w3.org/2000/svg", "filter");
  for (const [k, v] of Object.entries({ id, filterUnits: "userSpaceOnUse", x: 0, y: 0, width: w, height: hgt, "color-interpolation-filters": "sRGB" })) next.setAttribute(k, v);
  const maps = lensMaps(w, hgt, radius, Math.min(rim, w / 2, hgt / 2), tall);
  const image = (href, name) => `<feImage href="${href}" x="0" y="0" width="${w}" height="${hgt}" preserveAspectRatio="none" result="${name}"/>`;
  next.innerHTML = `
    ${image(maps.bend, "map")}${image(maps.mask, "mask")}
    <feFlood flood-color="rgb(128,128,128)" result="still"/>
    ${channel("r", 0, 1 + FRINGE)}${channel("g", 1, 1)}${channel("b", 2, 1 - FRINGE)}
    <feBlend in="r" in2="g" mode="screen" result="rg"/>
    <feBlend in="rg" in2="b" mode="screen" result="${frost ? "sharp" : "bent"}"/>
    ${frost ? `<feGaussianBlur in="sharp" stdDeviation="1.6" result="bent"/>` : ""}
    ${frost ? `<feGaussianBlur in="SourceGraphic" stdDeviation="${frost}" result="soft"/><feColorMatrix in="soft" type="saturate" values="1.5" result="middle"/>` : `<feOffset in="SourceGraphic" result="middle"/>`}
    <feColorMatrix in="mask" values="0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 ${frost ? 1 : 10} 0 0" result="rimMask"/>
    <feComposite in="bent" in2="rimMask" operator="in" result="rimOnly"/>
    <feMerge result="whole"><feMergeNode in="middle"/><feMergeNode in="rimOnly"/></feMerge>
    <feComposite in="whole" in2="SourceAlpha" operator="in"/>`;   // clear where there is nothing behind, not grey
  defs.append(next);
  el.style.setProperty("--lens", `url(#${id})`);
  lens.filter?.remove();
  lens.filter = next;
}

function dropLens(el, lens) {
  el.style.removeProperty("--lens");
  lens.filter?.remove();
  lens.filter = null;
}

const sizes = new ResizeObserver((entries) => {
  for (const { target: el } of entries) {
    const lens = lenses.get(el);
    if (!isGlass()) continue;
    const size = `${el.offsetWidth}x${el.offsetHeight}`;
    if (!lens || lens.size === size) continue;
    lens.size = size;
    clearTimeout(lens.timer);
    // Hidden, closed or taken off the page.
    if (!el.offsetWidth || !el.offsetHeight) { dropLens(el, lens); continue; }
    // A big sheet being resized is plain frosted glass until it settles.
    if (lens.filter && el.offsetWidth * el.offsetHeight > 90000) {
      dropLens(el, lens);
      lens.timer = setTimeout(() => isGlass() && el.isConnected && el.offsetWidth && buildLens(el, lens), 140);
    } else buildLens(el, lens);
  }
});

function attachLens(el) {
  if (!canRefract || lenses.has(el)) return;
  const kind = LENSES.find(([sel]) => el.matches(sel));
  lenses.set(el, { opts: kind[1], size: "", filter: null, timer: 0 });
  sizes.observe(el, { box: "border-box" });
}

/* ---- the sliding pill ---- */

const SETTLE = { k: 320, c: 23 }, FOLLOW = { k: 1400, c: 62 };
const FLICK = 0.12;    // seconds of travel a release is projected ahead
const OVERRUN = 7;     // furthest it can be pulled past either end, in px
const resist = (over) => OVERRUN * (1 - Math.exp(-over / (OVERRUN * 4)));

// Panels redraw their strips from scratch, so where each pill was is kept by what the strip says.
const lastSpots = new Map();
const nameOf = (track) => `${track.className}|${[...track.querySelectorAll(":scope > button")].map((b) => b.dataset.panel || b.textContent).join("|")}`;

function makePill(track) {
  const el = h("i", { class: "glide", "aria-hidden": "true" });
  // x is the middle of the pill, because scale() works from there.
  const axes = { x: { at: 0, v: 0, to: 0 }, y: { at: 0, v: 0, to: 0 }, w: { at: 1, v: 0, to: 1 } };   // w: width drawn over width laid out
  let ends = [0, 0];    // the middles of the first and last choice: past them the pill is held back
  let width = 0, height = 0, chosen = null, grab = null, dragged = false, raf = 0, last = 0, key = "";

  // Anything in the strip that grows, shows or hides moves the buttons after it, even if the strip stays as wide.
  const around = new ResizeObserver(() => settle());
  const buttons = () => [...track.querySelectorAll(":scope > button")].filter((b) => b.offsetWidth);
  const middle = (b) => b.offsetLeft + b.offsetWidth / 2;

  function draw() {
    const { x, y, w } = axes;
    const speed = Math.hypot(x.v, y.v), stretch = Math.min(speed / 5000, 0.24), across = Math.abs(x.v) >= Math.abs(y.v);
    const left = x.at < ends[0] ? ends[0] - resist(ends[0] - x.at) : x.at > ends[1] ? ends[1] + resist(x.at - ends[1]) : x.at;
    const sx = w.at * (across ? 1 + stretch : 1 - stretch * 0.6), sy = across ? 1 - stretch * 0.6 : 1 + stretch;
    el.style.transform = `translate(${(left - width / 2).toFixed(2)}px, ${y.at.toFixed(2)}px) scale(${sx.toFixed(4)}, ${sy.toFixed(4)})`;
    lastSpots.set(key, { x: x.at, y: y.at, w: w.at * width });
  }
  function frame(now) {
    if (!el.isConnected) { raf = 0; return; }
    let left = Math.min((now - last) / 1000, 1 / 30);
    last = now;
    const { k, c } = grab ? FOLLOW : SETTLE;
    for (; left > 0; left -= 1 / 240) {
      const dt = Math.min(left, 1 / 240);
      for (const a of Object.values(axes)) { a.v += (k * (a.to - a.at) - c * a.v) * dt; a.at += a.v * dt; }
    }
    const { x, y, w } = axes;
    const resting = [x, y].every((a) => Math.abs(a.to - a.at) < 0.1 && Math.abs(a.v) < 4) && Math.abs(w.to - w.at) < 0.002 && Math.abs(w.v) < 0.05;
    if (resting) for (const a of [x, y, w]) { a.at = a.to; a.v = 0; }
    draw();
    raf = resting ? 0 : requestAnimationFrame(frame);
  }
  function run(jump) {
    if (jump || calm.matches) {
      cancelAnimationFrame(raf);
      raf = 0;
      for (const a of Object.values(axes)) { a.at = a.to; a.v = 0; }
      draw();
    } else if (!raf) { last = performance.now(); raf = requestAnimationFrame(frame); }
  }

  // Goes to the chosen button. The size is set at once and the spring stretches it from the old one, so the lens is
  // rebuilt once and not on every frame.
  function settle(jump = false) {
    if (grab && dragged) return;
    if (el.parentElement !== track) track.append(el);
    for (const c of track.children) if (c !== el) around.observe(c);   // redrawn strips have new ones
    const b = track.querySelector(CHOSEN);
    el.hidden = !b || !b.offsetWidth;
    track.classList.toggle("has-glide", !el.hidden);
    if (el.hidden) { chosen = null; return; }
    key = nameOf(track);
    const from = chosen ? null : lastSpots.get(key);
    const shown = from ? from.w : axes.w.at * width;
    if (from) { axes.x.at = from.x; axes.y.at = from.y; }
    // Only a change of choice slides; the same button in a new place is the page being laid out.
    const still = jump || (!raf && !from && (!chosen || chosen === b));
    chosen = b;
    if (b.offsetWidth !== width || b.offsetHeight !== height) {
      width = b.offsetWidth; height = b.offsetHeight;
      el.style.width = `${width}px`;
      el.style.height = `${height}px`;
      el.style.borderRadius = getComputedStyle(b).borderRadius;
      axes.w.at = shown / width || 1;
    }
    axes.x.to = middle(b); axes.y.to = b.offsetTop;
    const all = buttons().filter((c) => c === b || c.classList.contains("tab") === b.classList.contains("tab")).map(middle);
    ends = [Math.min(...all), Math.max(...all)];
    if (from) draw();   // a new pill starts where the old one was, not at the strip's left end for a frame
    run(still);
  }

  function onMove(e) {
    if (e.pointerId !== grab.id) return;
    if (!e.buttons) { onEnd(e); return; }
    const dx = e.clientX - grab.startX;
    if (!dragged && Math.abs(dx) < 4) return;
    if (!dragged) { dragged = true; track.classList.add("dragging"); document.body.classList.add("no-select"); }
    axes.x.to = grab.x + dx;
    run();
  }
  function onEnd(e) {
    if (e.pointerId !== grab.id) return;
    removeEventListener("pointermove", onMove);
    removeEventListener("pointerup", onEnd);
    removeEventListener("pointercancel", onEnd);
    track.classList.remove("dragging");
    document.body.classList.remove("no-select");
    const { x } = axes;
    grab = null;
    if (!dragged) return;
    // From the pointer, not from the glass, which trails behind it. A flick carries one button at most.
    const all = buttons(), at = x.to + Math.max(-width, Math.min(width, x.v * FLICK));
    const far = (b) => Math.abs(middle(b) - at);
    const land = e.type === "pointercancel" ? chosen : all.reduce((best, b) => (far(b) < far(best) ? b : best));
    if (land && land !== chosen) land.click();
    // Letting go also fires a click on whatever is underneath, which the listener below swallows.
    setTimeout(() => { dragged = false; settle(); });
  }
  if (track.matches(DRAGGABLE)) {
    track.addEventListener("pointerdown", (e) => {
      if (grab || e.button !== 0 || !chosen?.contains(e.target)) return;
      dragged = false;
      grab = { id: e.pointerId, startX: e.clientX, x: axes.x.at };
      addEventListener("pointermove", onMove);
      addEventListener("pointerup", onEnd);
      addEventListener("pointercancel", onEnd);
    });
    track.addEventListener("click", (e) => { if (dragged && e.isTrusted) { e.stopPropagation(); e.preventDefault(); } }, true);
  }
  attachLens(el);
  around.observe(track);
  settle();
  return { settle, restyle() { width = 0; settle(true); } };   // another theme may only change the corners
}

/* ---- finding them ---- */

const pills = new WeakMap();
function syncTrack(track) {
  if (pills.has(track)) pills.get(track).settle();
  else if (track.querySelector(CHOSEN)) pills.set(track, makePill(track));
}

// Messages scroll under the message box, so the list ends as far up as the box is tall.
const feet = new ResizeObserver((entries) => {
  for (const { target: el } of entries) {
    const list = el.classList.contains("chat-list");
    el.parentElement?.style.setProperty(list ? "--bar-w" : "--foot-h", `${list ? el.offsetWidth - el.clientWidth : el.offsetHeight}px`);
  }
});

function scan(root) {
  const find = (sel) => [...(root.matches?.(sel) ? [root] : []), ...root.querySelectorAll(sel)];
  find(ANY_LENS).forEach(attachLens);
  find(TRACKS).forEach(syncTrack);
  find(".main-chat > :is(.chat-foot, .chat-list)").forEach((f) => feet.observe(f));
}

// Another theme was picked: lenses go, or are built again, and every pill takes the new shape.
let wasGlass = true, lastStyle = "";
function restyle() {
  const glass = isGlass(), style = document.documentElement.dataset.style;
  if (style === lastStyle) return;   // preferences are applied again on every change of any of them
  lastStyle = style;
  if (glass !== wasGlass) {
    wasGlass = glass;
    document.documentElement.classList.toggle("lens-on", canRefract && glass);
    for (const el of document.querySelectorAll(ANY_LENS)) {
      const lens = lenses.get(el);
      if (!lens) continue;
      clearTimeout(lens.timer);
      dropLens(el, lens);
      lens.size = "";
      sizes.unobserve(el);
      sizes.observe(el, { box: "border-box" });   // reports its size again, which builds the lens
    }
  }
  for (const track of document.querySelectorAll(TRACKS)) pills.get(track)?.restyle();
}

export function install() {
  wasGlass = isGlass();
  if (canRefract) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("aria-hidden", "true");
    svg.style.cssText = "position:absolute;width:0;height:0";
    defs = document.createElementNS("http://www.w3.org/2000/svg", "defs");
    svg.append(defs);
    document.body.append(svg);
    document.documentElement.classList.toggle("lens-on", wasGlass);
  }
  scan(document.body);
  new MutationObserver(restyle).observe(document.documentElement, { attributes: true, attributeFilter: ["data-style"] });
  new MutationObserver((records) => {
    const tracks = new Set();
    for (const r of records) {
      if (r.target.classList?.contains("glide")) continue;
      const track = r.target.closest?.(TRACKS);
      if (track) tracks.add(track);
      for (const n of r.addedNodes) if (n.nodeType === 1 && n.isConnected && !n.classList.contains("glide")) scan(n);
    }
    for (const t of tracks) if (t.isConnected) syncTrack(t);
  }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "aria-selected", "aria-pressed"] });
}
