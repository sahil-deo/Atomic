// The pop-up live voice shows things in: one card in the middle of the screen, over everything but approval cards.
// It stays until closed or replaced, and the rest of Atomic can be used meanwhile.

import { api } from "./api.js";
import { h, icon } from "./dom.js";
import { md } from "./markdown.js";
import { emit, state } from "./store.js";
import { viewEl } from "./views.js";

let open = null;

// Every app, each opening when pressed. `about` is app id -> what it is for.
const appList = (about) => h("div", { class: "popup-apps" }, ...Object.entries(about).filter(([id]) => state.panels[id]).map(([id, text]) =>
  h("button", { type: "button", class: "popup-app", "aria-label": `Open ${state.panels[id]}`, onclick: () => { hidePopup(); emit("open-app", id); } },
    icon(state.apps.find((a) => a.id === id)?.icon || (id === "chat" ? "chat" : "box"), 17), h("span", {}, h("strong", {}, state.panels[id]), h("span", { class: "popup-about" }, text)))));

/** `view` is what an app's own tool found, with its buttons (views.js); `apps` lists Atomic's apps; otherwise `text` is markdown. */
export function showPopup({ title, view, apps, text }) {
  const body = h("div", { class: "popup-body" }, apps ? appList(apps) : view ? viewEl({ ...view, title: "" }, run) : h("div", { class: "md", html: md(text || "") }));
  const el = h("section", { class: "popup", role: "dialog", "aria-label": title, tabindex: "-1" },
    h("header", { class: "popup-head" }, h("strong", {}, title), h("button", { type: "button", class: "icon-btn", title: "Close (Esc)", "aria-label": `Close ${title}`, onclick: hidePopup }, icon("x", 15))),
    body);
  open?.remove();
  open = el;
  document.body.append(el);
}

export function hidePopup() {
  if (!open) return false;
  const el = open;
  open = null;
  el.classList.add("closing");
  setTimeout(() => el.remove(), 170);
  return true;
}

export const popupOpen = () => !!open;

// A button runs the app's own tool as the owner, as it would in the app's panel.
async function run(name, args) {
  const app = state.apps.find((a) => name.startsWith(`${a.id}_`));
  const tool = name.slice(app.id.length + 1);
  try { await api.post(`/api/apps/${app.id}/call/${tool}`, { args, project: state.project }); }
  catch (e) { emit("toast", { text: e.message, error: true }); throw e; }
  if (tool.startsWith("open_")) hidePopup();       // it is in the app's panel now
  else emit("server:app_changed", { app: app.id, origin: "popup" });
}

document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !open || document.querySelector(".bar-overlay:not(.closing), .ui-menu:not(.closing)")) return;
  e.preventDefault();
  e.stopPropagation();
  hidePopup();
}, true);
