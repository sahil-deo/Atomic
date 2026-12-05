// Small, playful effects that CSS alone cannot do. Each one is decoration: the UI works the same without it,
// and none runs when the system asks for reduced motion.

const calm = matchMedia("(prefers-reduced-motion: reduce)");

// Briefly adds a class, restarting its animation if it is already on.
function flash(el, cls, ms) {
  el.classList.remove(cls);
  void el.offsetWidth;
  el.classList.add(cls);
  setTimeout(() => el.classList.remove(cls), ms);
}

// A soft ring grows from where a button was pressed.
function ripple(e) {
  const b = e.target.closest?.("button.primary, .send-btn, .new-chat, .starter, .prompt-add, .model-suggest");
  if (!b || b.disabled || calm.matches) return;
  const r = b.getBoundingClientRect();
  const size = Math.max(r.width, r.height) * 2;
  const dot = document.createElement("span");
  dot.className = "fx-ripple";
  dot.style.cssText = `width:${size}px;height:${size}px;left:${e.clientX - r.left - size / 2}px;top:${e.clientY - r.top - size / 2}px`;
  b.append(dot);
  dot.addEventListener("animationend", () => dot.remove());
}

// Ticking a to-do throws a few sparks.
const SPARKS = 9;
function burst(box) {
  if (calm.matches) return;
  const r = box.getBoundingClientRect();
  const layer = document.createElement("div");
  layer.className = "fx-burst";
  layer.style.cssText = `left:${r.left + r.width / 2}px;top:${r.top + r.height / 2}px`;
  for (let i = 0; i < SPARKS; i++) {
    const a = (i / SPARKS) * Math.PI * 2 + Math.random() * 0.5;
    const d = 14 + Math.random() * 12;
    const s = document.createElement("i");
    s.style.cssText = `--dx:${Math.cos(a) * d}px;--dy:${Math.sin(a) * d}px;--hue:${i % 3}`;
    layer.append(s);
  }
  document.body.append(layer);
  setTimeout(() => layer.remove(), 650);
}

function onChange(e) {
  const t = e.target;
  if (t.matches?.(".round-check, .notes-check") && t.checked) burst(t);
}

// The paper plane takes off when a message is sent.
function onSend(e) {
  const btn = e.target.closest?.(".send-btn");
  const enter = e.type === "keydown" && e.key === "Enter" && !e.shiftKey && e.target.matches?.(".chat-input");
  if (!btn && !enter) return;
  const send = btn || e.target.closest(".composer")?.querySelector(".send-btn");
  if (send && !send.disabled && !calm.matches) flash(send, "fx-sent", 520);
}

// The bell wiggles when a notification arrives.
function watchBell() {
  const count = document.querySelector(".bell-count");
  if (!count) return false;
  let last = count.textContent;
  new MutationObserver(() => {
    const now = count.textContent;
    if (now !== last && now && !calm.matches) flash(count.closest(".bell-btn"), "fx-wiggle", 700);
    if (now !== last) flash(count, "fx-pop", 320);
    last = now;
  }).observe(count, { childList: true, characterData: true, subtree: true });
  return true;
}

// Switching light and dark fades colours instead of snapping.
export function themeFade() {
  if (calm.matches) return;
  const root = document.documentElement;
  root.classList.add("theme-fade");
  setTimeout(() => root.classList.remove("theme-fade"), 450);
}

// Lists and card grids animate in once, when they first appear. Redrawing their rows later stays still,
// so a refresh or an optimistic update never makes them flash.
const ENTER = ".app-list, .today-cards, .bar-list";
function watchLists() {
  if (calm.matches) return;
  new MutationObserver((records) => {
    for (const r of records) for (const n of r.addedNodes) {
      if (n.nodeType !== 1) continue;
      for (const t of n.matches(ENTER) ? [n] : n.querySelectorAll(ENTER)) {
        t.classList.add("fx-enter");
        setTimeout(() => t.classList.remove("fx-enter"), 700);
      }
    }
  }).observe(document.body, { childList: true, subtree: true });
}

// Once an entrance animation has played, it never plays again on that element, even if a redraw
// detaches and re-attaches it (some browsers restart animations when that happens).
const ENTRANCES = new Set(["riseIn", "rowIn", "sendIn", "replyIn", "chipIn", "panelIn", "viewFade", "msgIn", "popIn", "toastIn"]);
function markDone(e) {
  if (ENTRANCES.has(e.animationName)) e.target.setAttribute("data-fx-done", "");
}

export function install() {
  document.addEventListener("animationend", markDone, true);
  watchLists();
  document.addEventListener("pointerdown", ripple, { passive: true });
  document.addEventListener("change", onChange);
  document.addEventListener("click", onSend);
  document.addEventListener("keydown", onSend);
  // The bell is drawn after boot; look for it until it is there.
  let tries = 0;
  const timer = setInterval(() => { if (watchBell() || ++tries > 40) clearInterval(timer); }, 250);
}
