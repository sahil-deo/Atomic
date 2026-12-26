// Applies theme values from fixed lists to CSS variables. Light and dark come from the same tokens. The design is
// data-style on the root: glass is css/app.css itself, the others are css/themes/<id>.css on top of it.

import { themeFade } from "./fx.js";

export const ACCENTS = { atomic: "#b85c38", blue: "#3b668c", teal: "#2b7a73", green: "#3d7a4f", amber: "#a67028", orange: "#b85c38", red: "#b04646",
  pink: "#a64d73", purple: "#6d598a", graphite: "#585b63" };
export const STYLES = { glass: "Glass", matte: "Matte", brutal: "Neo-brutalism", terminal: "Terminal", paper: "Paper" };
const FONTS = { inter: "Inter, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif", system: "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif", serif: "Georgia, 'Times New Roman', serif",
  mono: "ui-monospace, 'SF Mono', Menlo, Consolas, monospace", rounded: "ui-rounded, 'SF Pro Rounded', system-ui, sans-serif" };
// Set in place of Inter, the font nobody chose. Any other font the owner picks is kept.
const OWN_FONT = { terminal: FONTS.mono, paper: "'Iowan Old Style', Charter, Palatino, 'Palatino Linotype', Georgia, serif" };
const SIDEBAR_W = { compact: "190px", normal: "240px", wide: "300px" };
const GAPS = { flush: ["0px", "1px"], tight: ["8px", "8px"], airy: ["12px", "12px"] };

/** The accent actually painted: the picked hue made vivid enough to glow, so it is kept for the main action, switches
 *  and markers. "none" is the ink colour (monochrome). */
export function accentColor(pick, level, dark) {
  const c = level === "none" ? null : vivid(pick, dark);
  return c ? `hsl(${c.hue} ${Math.round(c.sat * 100)}% ${Math.round(c.light * 100)}%)` : "var(--ink)";
}

/** The text colour on that accent: white on the deeper light-mode tones while it reads well, else whichever is clearer. */
export function onAccent(pick, level, dark) {
  const c = level === "none" ? null : vivid(pick, dark);
  if (!c) return "var(--on-ink)";
  const k = c.sat * Math.min(c.light, 1 - c.light);
  const lum = [0, 8, 4].map((n) => {
    const at = (n + c.hue / 30) % 12, v = c.light - k * Math.max(-1, Math.min(at - 3, 9 - at, 1));
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  const y = 0.2126 * lum[0] + 0.7152 * lum[1] + 0.0722 * lum[2];
  const white = 1.05 / (y + 0.05);
  return white > (dark ? (y + 0.05) / 0.056 : 3.8) ? "#ffffff" : "#15110d";
}

function vivid(pick, dark) {
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(pick || "");
  if (!m) return null;
  const [r, g, b] = [m[1], m[2], m[3]].map((x) => parseInt(x, 16) / 255);
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn, l = (mx + mn) / 2;
  let hue = 0;
  if (d) hue = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  hue = Math.round(((hue * 60) + 360) % 360);
  const sat = d ? d / (1 - Math.abs(2 * l - 1)) : 0;
  // Neo-brutalism paints in flat, loud colour under black outlines.
  if (document.documentElement.dataset.style === "brutal") return { hue, sat: Math.min(sat * 2.1, 0.92), light: 0.64 };
  const style = document.documentElement.dataset.style;
  if (style === "terminal") return { hue, sat: Math.min(sat * 1.7, 0.85), light: dark ? 0.62 : 0.38 };
  if (style === "paper") return { hue, sat: Math.min(sat * 1.15, 0.6), light: dark ? 0.6 : 0.4 };   // ink, not light
  return { hue, sat: Math.min(sat * 1.45, dark ? 0.8 : 0.74), light: dark ? 0.6 : 0.45 };
}

export function applyPrefs(prefs) {
  if (!prefs) return;
  const t = prefs.theme || {};
  const root = document.documentElement;
  const dark = t.mode === "dark" || (t.mode !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  const next = dark ? "dark" : "light";
  const style = STYLES[t.style] ? t.style : "glass";
  if (root.dataset.theme && (root.dataset.theme !== next || root.dataset.style !== style)) themeFade();
  root.dataset.style = style;
  root.dataset.theme = next;
  root.dataset.panelGap = t.panel_gap || "tight";
  root.dataset.toolbar = t.toolbar || "below";
  root.dataset.backdrop = style === "glass" && t.backdrop === "gradient" ? "gradient" : "flat";
  const acc = /^#[0-9a-f]{6}$/i.test(t.accent || "") ? t.accent : (ACCENTS[t.accent] || ACCENTS.atomic);
  const level = t.accent_level === "none" ? "none" : "normal";
  root.dataset.accent = level;
  root.style.setProperty("--accent", accentColor(acc, level, dark));
  root.style.setProperty("--on-accent", onAccent(acc, level, dark));
  root.style.setProperty("--font", (t.font !== "inter" && FONTS[t.font]) || OWN_FONT[style] || FONTS.inter);
  root.style.setProperty("--fs", `${t.font_size || 14}px`);
  root.style.setProperty("--rs", (t.radius ?? 8) / 8);
  root.style.setProperty("--side-w", SIDEBAR_W[t.sidebar_width] || SIDEBAR_W.normal);
  const [wsPad, gutter] = GAPS[t.panel_gap] || GAPS.tight;
  root.style.setProperty("--pad-ws", wsPad);
  root.style.setProperty("--gutter", gutter);
  for (const part of ["sidebar", "statusbar"]) document.body.classList.toggle(`hide-${part}`, (prefs.hidden || []).includes(part));
}

export function watchSystem(getPrefs) {
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    if (!matchMedia("print").matches) applyPrefs(getPrefs());   // browsers report light while printing
  });
}
