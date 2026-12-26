// Keeps a panel's toolbar to one row: what does not fit waits behind a "More" button. Apps need no changes.

import { h, icon } from "./dom.js";

const BARS = ".app-toolbar, .cal-bar";

const items = (bar) => [...bar.children].flatMap((c) => (c.classList.contains("cal-bar-group") ? [...c.children] : [c]))
  .filter((c) => !c.classList.contains("tb-more"));

// Smooth hand-over when buttons come and go: those that stay slide to their new place (FLIP), new ones fade in.
const reduced = matchMedia("(prefers-reduced-motion: reduce)");
const seen = new WeakSet();   // bars that have been laid out once; the first layout does not animate
const kids = (bar) => [...bar.querySelectorAll(":scope > *, :scope > .cal-bar-group > *")].filter((c) => c.offsetWidth);

function animated(bar, change) {
  if (reduced.matches || !seen.has(bar)) { change(); seen.add(bar); return; }
  const before = new Map(kids(bar).map((c) => [c, c.getBoundingClientRect()]));   // where they are on screen now
  const more = bar.querySelector(":scope > .tb-more");
  bar.getAnimations({ subtree: true }).forEach((a) => a.cancel());
  change();
  for (const c of kids(bar)) {
    const was = before.get(c) || (c.classList.contains("tb-more") && more ? before.get(more) : null);
    const now = c.getBoundingClientRect();
    if (was) {
      const dx = was.left - now.left, dy = was.top - now.top;
      if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) c.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], { duration: 260, easing: "cubic-bezier(.2,.8,.2,1)" });
    } else {
      c.animate([{ opacity: 0, transform: "scale(.82)" }, { opacity: 1, transform: "none" }], { duration: 220, easing: "cubic-bezier(.2,.8,.2,1)" });
    }
  }
}

function fit(bar, expanded) {
  bar.querySelector(":scope > .tb-more")?.remove();
  bar.classList.remove("tb-fitted", "tb-open");
  for (const c of items(bar)) c.classList.remove("tb-extra");
  if (!bar.clientWidth) return;   // hidden; fitted again when shown

  bar.classList.add("tb-measure");
  const style = getComputedStyle(bar);
  const gap = parseFloat(style.columnGap) || 0;
  const room = bar.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
  // Never tucked away: things to type into, and one main action.
  const shown = items(bar).filter((c) => c.offsetWidth);
  const width = new Map(shown.map((c) => [c, (c.matches("input, textarea") ? Math.min(c.offsetWidth, 140) : c.offsetWidth) + gap]));
  bar.classList.remove("tb-measure");
  if ([...width.values()].reduce((a, b) => a + b, 0) - gap <= room) return;

  const action = shown.find((c) => c.matches("button.primary"));
  const keep = (c) => c === action || c.matches("input, textarea");
  let used = 34 + shown.reduce((sum, c) => sum + (keep(c) ? width.get(c) : 0), 0);
  const extra = [];
  shown.forEach((c) => {
    if (keep(c)) return;
    if (!extra.length && used + width.get(c) <= room) used += width.get(c);
    else extra.push(c);
  });
  if (!extra.length) return;
  bar.classList.add("tb-fitted");
  bar.classList.toggle("tb-open", expanded.has(bar));
  for (const c of extra) c.classList.add("tb-extra");
  const more = h("button", { type: "button", class: "icon-btn tb-more", title: "More", "aria-label": "More",
    "aria-expanded": String(expanded.has(bar)),
    onclick: () => {
      animated(bar, () => {
        expanded.has(bar) ? expanded.delete(bar) : expanded.add(bar);
        bar.classList.toggle("tb-open", expanded.has(bar));
        more.setAttribute("aria-expanded", String(expanded.has(bar)));
      });
    } }, icon("more", 14));
  bar.append(more);
}

// One row (Settings, Appearance): in a panel with one tab, the header is laid over the start of the app's toolbar, which
// makes room for it. Nothing moves in the page, so apps need no changes. A panel with no toolbar across its top keeps both rows.
const TOPS = `${BARS}, .sg-head, .keep-top, .gh-list-controls, .chat-header`;
const ROOM = 200;   // what the toolbar must have left
const root = document.documentElement;
const watchers = new Set();
const settings = new MutationObserver(() => watchers.forEach((schedule) => schedule()));
settings.observe(root, { attributes: true, attributeFilter: ["data-toolbar", "data-style", "style"] });

// A bar that scrolls away would leave the tab behind over the content.
function staysPut(bar, body) {
  if (getComputedStyle(bar).position === "sticky") return true;
  for (let el = bar.parentElement; el !== body; el = el.parentElement) if (/auto|scroll/.test(getComputedStyle(el).overflowY)) return false;
  return body.scrollHeight <= body.clientHeight + 1;
}

function topBar(body) {
  const box = body.getBoundingClientRect();
  return [...body.querySelectorAll(TOPS)].find((bar) => {
    const r = bar.getBoundingClientRect();
    return r.height && Math.abs(r.top - box.top) < 2 && Math.abs(r.width - body.clientWidth) < 2 && staysPut(bar, body);
  });
}

function joinRow(body, head) {
  const panel = head.parentElement;
  const wanted = root.dataset.toolbar === "beside" && !document.body.classList.contains("edit-layout") && head.offsetWidth > 0;
  const bar = wanted ? topBar(body) : null;
  panel.classList.toggle("one-row", !!bar);
  const room = bar && head.offsetWidth;
  for (const b of body.querySelectorAll(".beside-tab")) b.classList.remove("beside-tab");
  if (!bar) return;
  const alone = bar.offsetHeight;
  panel.style.setProperty("--tab-room", `${room}px`);
  bar.classList.add("beside-tab");
  // Too narrow, or a bar that does not fold (fit) would wrap onto a second row: leave them apart.
  if (body.clientWidth - room >= ROOM && (bar.matches(BARS) || bar.offsetHeight <= Math.max(alone, 60))) return;
  bar.classList.remove("beside-tab");
  panel.classList.remove("one-row");
}

// Level with the toolbar's first row, which may have others under it.
function levelRow(body, head) {
  const bar = body.querySelector(".beside-tab");
  const first = bar && items(bar).find((c) => c.offsetHeight);
  if (!bar) { head.style.top = ""; return; }
  const box = (first || bar).getBoundingClientRect();
  head.style.top = `${Math.round(box.top + box.height / 2 - body.getBoundingClientRect().top - head.offsetHeight / 2)}px`;
}

/** Watch a panel body and its header; returns a function that stops watching. */
export function fitToolbars(body, head) {
  const expanded = new WeakSet(), sized = new WeakSet();
  let frame = 0;
  const mutations = new MutationObserver(() => schedule());
  const watch = () => mutations.observe(body, { childList: true, subtree: true });
  const run = () => {
    frame = 0;
    mutations.disconnect();
    joinRow(body, head);
    for (const bar of body.querySelectorAll(BARS)) animated(bar, () => fit(bar, expanded));
    levelRow(body, head);
    for (const bar of body.querySelectorAll(TOPS)) {
      if (sized.has(bar)) continue;   // observing again would report again, forever
      sized.add(bar);
      resize.observe(bar, { box: "border-box" });   // one that is shown or hidden changes size
    }
    watch();
  };
  const schedule = () => { frame ||= requestAnimationFrame(run); };
  const resize = new ResizeObserver(schedule);
  resize.observe(body);
  resize.observe(head, { box: "border-box" });
  watch();
  watchers.add(schedule);
  return () => { watchers.delete(schedule); cancelAnimationFrame(frame); resize.disconnect(); mutations.disconnect(); };
}

/** Lay every panel's top out again, after Edit layout is switched. */
export const refitToolbars = () => watchers.forEach((schedule) => schedule());
