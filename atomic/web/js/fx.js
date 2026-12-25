// Purposeful, subtle motion that CSS alone cannot trigger. Every effect is purely decorative
// and skipped automatically when prefers-reduced-motion is enabled.

const calm = matchMedia("(prefers-reduced-motion: reduce)");

function flash(el, cls, ms) {
  if (!el) return;
  el.classList.remove(cls);
  void el.offsetWidth;
  el.classList.add(cls);
  setTimeout(() => el.classList.remove(cls), ms);
}

// The paper plane takes off when a message is sent.
function onSend(e) {
  const btn = e.target.closest?.(".send-btn");
  const enter = e.type === "keydown" && e.key === "Enter" && !e.shiftKey && e.target.matches?.(".chat-input");
  if (!btn && !enter) return;
  const send = btn || e.target.closest(".composer")?.querySelector(".send-btn");
  if (send && !send.disabled && !calm.matches) flash(send, "fx-sent", 520);
}

// The bell wiggles gently and its badge pops when a notification arrives.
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

// Switching light and dark fades colours smoothly instead of snapping.
export function themeFade() {
  if (calm.matches) return;
  const root = document.documentElement;
  root.classList.add("theme-fade");
  setTimeout(() => root.classList.remove("theme-fade"), 360);
}

// Lists and card grids settle in once when they first appear; subsequent data refreshes stay calm.
const ENTER = ".app-list, .today-cards, .bar-list";
function watchLists() {
  if (calm.matches) return;
  new MutationObserver((records) => {
    for (const r of records) for (const n of r.addedNodes) {
      if (n.nodeType !== 1) continue;
      for (const t of n.matches(ENTER) ? [n] : n.querySelectorAll(ENTER)) {
        t.classList.add("fx-enter");
        setTimeout(() => t.classList.remove("fx-enter"), 550);
      }
    }
  }).observe(document.body, { childList: true, subtree: true });
}

// Prevent entrance animations from replaying if a node is detached and re-attached during layout moves.
const ENTRANCES = new Set(["riseIn", "rowIn", "sendIn", "replyIn", "chipIn", "panelIn", "viewFade", "msgIn", "popIn", "toastIn"]);
function markDone(e) {
  if (ENTRANCES.has(e.animationName)) e.target.setAttribute("data-fx-done", "");
}

export function install() {
  document.addEventListener("animationend", markDone, true);
  watchLists();
  document.addEventListener("click", onSend);
  document.addEventListener("keydown", onSend);
  let tries = 0;
  const timer = setInterval(() => { if (watchBell() || ++tries > 40) clearInterval(timer); }, 250);
}
