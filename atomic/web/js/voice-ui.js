// The live voice orb: shown while voice is on, over everything, with its approval cards. It moves with whoever speaks.

import { api, setActor } from "./api.js";
import { cardContent } from "./cards.js";
import { h, icon } from "./dom.js";
import * as keys from "./keys.js";
import { on, emit, state, load, save } from "./store.js";
import { voice, level, startVoice, endVoice, toggleMute } from "./voice.js";

const LABEL = { starting: "Starting…", connecting: "Connecting…", reconnecting: "Reconnecting…", listening: "Listening", speaking: "Speaking" };

let el = null;
let parts = null;

export function toggleVoice() {
  if (voice.on) endVoice();
  else startVoice();
}

/** The centered "Talk to Atomic" button in the bottom bar. */
export function voiceButton() {
  const shortcut = keys.describe("voice.toggle");
  const text = voice.on ? "End voice" : "Talk to Atomic";
  const title = `${voice.on ? "End live voice" : "Talk to Atomic"}${shortcut ? ` (${shortcut})` : ""}`;
  return h("button", {
    type: "button",
    class: `voice-btn voice-center-btn${voice.on ? " on" : ""}`,
    title,
    "aria-label": title,
    "aria-pressed": String(voice.on),
    onpointerdown: keepCursor,
    onclick: toggleVoice,
  },
  icon("voice", 13),
  h("span", { class: "voice-btn-label" }, text));
}

// Clicking the orb must not take the cursor out of the field the owner is dictating into.
const keepCursor = (e) => e.preventDefault();

// Drag the orb out of the way; it comes back where it was left.
function draggable(orb) {
  let at = load("voice-place", { x: 0, y: 0 });
  const put = (x, y) => {
    at = { x: Math.max(60 - innerWidth / 2, Math.min(innerWidth / 2 - 60, x)), y: Math.max(200 - innerHeight, Math.min(60, y)) };
    el.style.translate = `${at.x}px ${at.y}px`;
  };
  put(at.x, at.y);
  orb.onpointerdown = (e) => {
    const from = { x: at.x - e.clientX, y: at.y - e.clientY };
    orb.setPointerCapture(e.pointerId);
    orb.onpointermove = (m) => put(from.x + m.clientX, from.y + m.clientY);
    orb.onpointerup = orb.onpointercancel = () => { orb.onpointermove = null; save("voice-place", at); };
  };
}

function build() {
  const label = h("span", { class: "voice-label", role: "status" });
  const mute = h("button", { type: "button", class: "icon-btn voice-mute", onclick: toggleMute });
  const orb = h("div", { class: "orb", "aria-hidden": "true" }, h("div", { class: "orb-ball" }, h("i"), h("i"), h("i"), h("b")));
  const cards = h("div", { class: "voice-cards" });
  el = h("div", { class: "voice-ui", role: "region", "aria-label": "Live voice", onpointerdown: keepCursor }, cards, orb,
    h("div", { class: "voice-pill" }, mute, label, h("button", { type: "button", class: "icon-btn voice-end", title: "End", "aria-label": "End live voice", onclick: endVoice }, icon("x", 14))));
  parts = { label, mute, orb, cards, muted: null };
  document.body.append(el);
  draggable(orb);
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");
  const mine = el;
  let now = 0;
  const move = () => {
    if (el !== mine) return;
    now += (level() - now) * 0.25;
    orb.style.setProperty("--level", still.matches ? "0" : now.toFixed(3));
    requestAnimationFrame(move);
  };
  move();
}

// Voice is already off by now; this is only the orb closing (.leaving in app.css).
function leave() {
  if (!el) return;
  const old = el;
  parts.cards.replaceChildren();
  el = parts = null;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { old.remove(); return; }
  old.classList.add("leaving");
  setTimeout(() => old.remove(), 620);
}

function draw() {
  if (!voice.on) {
    leave();
    return;
  }
  if (!el) build();
  el.dataset.status = voice.muted ? "muted" : voice.status;
  parts.label.textContent = voice.muted ? "Microphone off" : voice.doing || LABEL[voice.status];
  if (parts.muted !== voice.muted) {   // only then: a button redrawn under the pointer loses its click
    parts.muted = voice.muted;
    const title = voice.muted ? "Turn the microphone on" : "Turn the microphone off";
    parts.mute.replaceChildren(icon(voice.muted ? "mic_off" : "mic", 14));
    Object.assign(parts.mute, { title, ariaLabel: title, ariaPressed: String(voice.muted) });
  }
}

async function answer(e, card, approved) {
  if (!e.isTrusted) return;                        // only a real click approves
  const buttons = e.currentTarget.parentElement.querySelectorAll("button");
  buttons.forEach((b) => { b.disabled = true; });
  try { await api.post(`/api/approvals/${card.id}`, { approved }); }
  catch (err) { emit("toast", { text: err.message, error: true }); buttons.forEach((b) => { b.disabled = false; }); }
  setActor(true);                                  // what was waiting goes on as voice's
}

function addCard(card) {
  if (!parts || card.conversation !== "voice" || card.status !== "waiting") return;
  parts.cards.append(h("div", { class: "card waiting", "data-card": card.id },
    h("div", { class: "card-kicker" }, icon("bell", 12), "Needs your approval"),
    ...cardContent(card),
    h("div", { class: "card-actions" },
      h("button", { type: "button", class: "primary", onclick: (e) => answer(e, card, true) }, "Approve ", h("kbd", {}, keys.describe("approval.approve"))),
      h("button", { type: "button", onclick: (e) => answer(e, card, false) }, "Deny"))));
}

on("voice-changed", draw);
on("server:approval", (m) => addCard(m.card));
on("server:approval_done", (m) => el?.querySelector(`[data-card="${m.id}"]`)?.remove());
on("server:run", (m) => {
  if (m.conversation !== "voice" || !voice.on) return;
  const { kind, name } = m.event;
  if (kind !== "tool_start" && kind !== "tool_end") return;
  const app = state.apps.find((a) => name?.startsWith(`${a.id}_`));
  const rest = (app ? name.slice(app.id.length + 1) : name.replace(/^(ui|screen|voice)_/, "")).replace(/_/g, " ");
  voice.doing = kind === "tool_start" ? (app ? `${app.name}: ${rest}` : rest[0].toUpperCase() + rest.slice(1)) : "";
  draw();
});
