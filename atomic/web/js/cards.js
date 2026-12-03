// What an approval card says will happen. Shared by the chat and the notification list, so both show all of it.

import { h } from "./dom.js";

export function cardContent(card) {
  const d = card.detail || {};
  return [
    h("div", { class: "card-title" }, h("span", { class: `effect effect-${card.effect}` }, card.effect), card.text),
    d.diff ? h("pre", { class: "diff" }, ...d.diff.split("\n").map((l) => h("span", { class: l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "" }, l + "\n"))) : null,
    d.command ? h("pre", { class: "cmd" }, d.command) : null,
    d.warnings?.length ? h("ul", { class: "card-warn" }, ...d.warnings.map((w) => h("li", {}, w))) : null,
    d.body ? h("pre", { class: "card-body" }, d.body) : null,
    d.fields ? h("dl", { class: "card-fields" }, ...Object.entries(d.fields).flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, String(v))])) : null,
    card.untrusted?.length ? h("div", { class: "card-untrusted" }, "This request read content from outside: ",
      card.untrusted.map((u) => u.what).join("; ")) : null,
  ].filter(Boolean);
}
