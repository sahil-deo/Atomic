// The guided setup for the owner's own Google OAuth client: one action per step, then import the downloaded file.
// Links and button names follow Google's documentation (December 2026).

import { api } from "./api.js";
import { h } from "./dom.js";

const CONSOLE = "https://console.cloud.google.com";
const AUTH = "https://console.developers.google.com/auth";

const STEPS = [
  ["Create a project", "Any name will do. Keep it selected for the steps below.", [["New project", `${CONSOLE}/projectcreate`]]],
  ["Enable the two APIs", "Open each link, check your project is chosen, and click Enable.", [
    ["Gmail API", `${CONSOLE}/apis/enableflow;apiid=gmail.googleapis.com`],
    ["Calendar API", `${CONSOLE}/apis/enableflow;apiid=calendar-json.googleapis.com`]]],
  ["Set up the app's name", "Click Get Started if asked. Give it a name and your email, and choose External.", [["Branding", `${AUTH}/branding`]]],
  ["Publish the app", "Click Publish app. While it stays in Testing, Google signs you out every 7 days.", [["Audience", `${AUTH}/audience`]]],
  ["Create a Desktop client", "Click Create Client, choose Desktop app, then download the JSON straight away: Google shows the secret only once.", [["Clients", `${AUTH}/clients`]]],
];

// done: a client is already saved. onSaved redraws the page.
export function googleSetup({ done, onSaved, toast }) {
  const save = async (body) => {
    try { await api.post("/api/accounts/google/client", body); toast("Saved the Google client."); onSaved(); } catch (e) { toast(e.message, true); }
  };
  const file = h("input", { type: "file", accept: ".json,application/json", "aria-label": "Google client file",
    onchange: async () => { const f = file.files[0]; if (!f) return; await save({ json: await f.text() }); file.value = ""; } });
  const cid = h("input", { placeholder: "OAuth client ID" });
  const secret = h("input", { type: "password", placeholder: "OAuth client secret" });
  const steps = h("ol", { class: "setup-steps" },
    ...STEPS.map(([title, text, links]) => h("li", {}, h("strong", {}, title), h("p", { class: "help" }, text),
      h("div", { class: "row" }, ...links.map(([label, href]) => h("a", { class: "setup-link", href, target: "_blank", rel: "noopener noreferrer" }, `${label} ↗`))))),
    h("li", {}, h("strong", {}, "Import the downloaded file"), file,
      h("details", {}, h("summary", { class: "help" }, "Or paste the ID and secret"), cid, secret,
        h("button", { onclick: () => {
          if (!cid.value.trim() || !secret.value.trim()) return toast("Enter both the ID and the secret.");
          save({ client_id: cid.value.trim(), client_secret: secret.value.trim() });
        } }, "Save client"))));
  return h("details", { class: "proj google-setup", open: !done },
    h("summary", {}, done ? "Google client saved. Change it or review the steps" : "Set up Google (once)"),
    h("p", { class: "help" }, "Atomic signs in with a client that you own, so your mail goes only between this computer and Google."),
    steps,
    h("p", { class: "help" }, "When you sign in, Google may say it has not verified this app. It is your own: choose Advanced, then continue."));
}
