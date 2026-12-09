// Applies theme values from fixed lists to CSS variables. Light and dark come from the same tokens.

import { themeFade } from "./fx.js";

const ACCENTS = { atomic: "#5a5cf0", blue: "#3b6fe0", teal: "#11867f", green: "#2f8a3e", amber: "#b7791f", orange: "#d0602a", red: "#c93c3c",
  pink: "#c2417f", purple: "#7a4fd0", graphite: "#5b6270" };
const FONTS = { inter: "Inter, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif", system: "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif", serif: "Georgia, 'Times New Roman', serif",
  mono: "ui-monospace, 'SF Mono', Menlo, Consolas, monospace", rounded: "ui-rounded, 'SF Pro Rounded', system-ui, sans-serif" };
const DENSITY = { compact: 0.75, normal: 1, comfortable: 1.3 };
const SIDEBAR_W = { compact: "190px", normal: "240px", wide: "300px" };
const GAPS = { flush: ["0px", "1px"], tight: ["8px", "7px"], airy: ["12px", "11px"] };

/** The accent actually painted. "none" is the ink colour (monochrome); otherwise the chosen hue with its saturation capped,
 *  so it reads as a quiet tint rather than a brand colour. */
export function accentColor(pick, level, dark) {
  if (level === "none") return "var(--ink)";
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(pick || "");
  if (!m) return "var(--ink)";
  const [r, g, b] = [m[1], m[2], m[3]].map((x) => parseInt(x, 16) / 255);
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn, l = (mx + mn) / 2;
  let hue = 0;
  if (d) hue = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  hue = Math.round(((hue * 60) + 360) % 360);
  const sat = d ? d / (1 - Math.abs(2 * l - 1)) : 0;
  return `hsl(${hue} ${Math.round(Math.min(sat, 0.24) * 100)}% ${dark ? 58 : 48}%)`;
}

export function applyPrefs(prefs) {
  if (!prefs) return;
  const t = prefs.theme || {};
  const root = document.documentElement;
  const dark = t.mode === "dark" || (t.mode !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  const next = dark ? "dark" : "light";
  if (root.dataset.theme && root.dataset.theme !== next) themeFade();
  root.dataset.theme = next;
  root.dataset.panelGap = t.panel_gap || "tight";
  root.dataset.chrome = t.chrome || "full";
  const acc = /^#[0-9a-f]{6}$/i.test(t.accent || "") ? t.accent : (ACCENTS[t.accent] || ACCENTS.atomic);
  const level = t.accent_level === "none" ? "none" : "normal";
  root.dataset.accent = level;
  root.style.setProperty("--accent", accentColor(acc, level, dark));
  root.style.setProperty("--on-accent", level === "none" ? "var(--on-ink)" : "#ffffff");
  root.style.setProperty("--font", FONTS[t.font] || FONTS.inter);
  root.style.setProperty("--fs", `${t.font_size || 14}px`);
  root.style.setProperty("--dens", DENSITY[t.density] || 1);
  root.style.setProperty("--rs", (t.radius ?? 8) / 8);
  root.style.setProperty("--side-w", SIDEBAR_W[t.sidebar_width] || SIDEBAR_W.normal);
  const [wsPad, gutter] = GAPS[t.panel_gap] || GAPS.tight;
  root.style.setProperty("--pad-ws", wsPad);
  root.style.setProperty("--gutter", gutter);
  for (const part of ["sidebar", "statusbar", "topbar"]) document.body.classList.toggle(`hide-${part}`, (prefs.hidden || []).includes(part));
}

export function watchSystem(getPrefs) {
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => applyPrefs(getPrefs()));
}
