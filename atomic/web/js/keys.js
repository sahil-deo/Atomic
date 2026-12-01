// Key handling: direct bindings, the owner's own bindings, and leader sequences.

import { LEADER, KEYS, LEADER_KEYS } from "./keymap-defaults.js";
import * as commands from "./commands.js";
import { state, emit } from "./store.js";

const isMac = navigator.platform.toUpperCase().includes("MAC");

/** "ctrl+shift+k" style name for a key event; "mod" is cmd on macOS, ctrl elsewhere. */
export function keyName(e) {
  const parts = [];
  if (e.ctrlKey) parts.push("ctrl");
  if (e.metaKey) parts.push("meta");
  if (e.altKey) parts.push("alt");
  if (e.shiftKey) parts.push("shift");
  let k = e.key.toLowerCase();
  if (k === " ") k = "space";
  if (!["control", "meta", "alt", "shift"].includes(k)) parts.push(k);
  return parts.join("+");
}

function normalize(binding) {
  return String(binding || "").trim().toLowerCase().replace(/\bmod\b/g, isMac ? "meta" : "ctrl");
}

export function currentLeader() {
  return state.prefs?.leader || LEADER;
}

export function effectiveKeys() {
  const merged = { ...KEYS, ...(state.prefs?.keys || {}) };
  return Object.fromEntries(Object.entries(merged).filter(([, v]) => !!v));
}

export function effectiveLeaderKeys() {
  const merged = { ...LEADER_KEYS, ...(state.prefs?.leader_keys || {}) };
  return Object.fromEntries(Object.entries(merged).filter(([, v]) => !!v));
}

let pending = null;   // leader sequence in progress
let pendingTimer = null;

function bindings() {
  const out = {};
  for (const [k, v] of Object.entries(effectiveKeys())) out[normalize(k)] = v;
  return out;
}

function leaderBindings() {
  const out = {};
  for (const [k, v] of Object.entries(effectiveLeaderKeys())) out[k.trim().toLowerCase().split(/\s+/).map(normalize).join(" ")] = v;
  return out;
}

function endLeader() {
  pending = null;
  clearTimeout(pendingTimer);
  emit("leader", null);
}

export function install() {
  document.addEventListener("keydown", (e) => {
    if (e.target.closest?.("[data-key-capture]")) return;
    const name = keyName(e);
    const inTerminal = e.target.closest?.(".xterm");
    if (pending !== null) {
      if (["control", "meta", "alt", "shift"].includes(e.key.toLowerCase())) return;
      e.preventDefault();
      if (name === "escape") return endLeader();
      pending = pending ? `${pending} ${name}` : name;
      const lmap = leaderBindings();
      const exact = lmap[pending];
      const more = Object.keys(lmap).some((k) => k.startsWith(pending + " "));
      if (exact && !more) { endLeader(); commands.run(exact).catch((err) => emit("toast", { text: err.message })); }
      else if (!more) endLeader();
      else emit("leader", pending);
      return;
    }
    if (name === normalize(currentLeader())) {
      e.preventDefault();
      pending = "";
      emit("leader", "");
      pendingTimer = setTimeout(endLeader, 2500);
      return;
    }
    if (inTerminal) return;   // the terminal gets every key but the leader
    const id = bindings()[name];
    if (!id) return;
    const cmd = commands.get(id);
    if (!cmd || (cmd.when && !cmd.when(e))) return;
    e.preventDefault();
    Promise.resolve(commands.run(id)).catch((err) => emit("toast", { text: err.message }));
  }, true);
}

export function describe(id) {
  const all = effectiveKeys();
  const k = Object.entries(all).find(([, v]) => v === id)?.[0];
  if (k) return k.replace("mod", isMac ? "⌘" : "Ctrl").replace(/\+/g, " ");
  const l = Object.entries(effectiveLeaderKeys()).find(([, v]) => v === id)?.[0];
  return l ? `Leader ${l}` : "";
}
