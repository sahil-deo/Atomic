// Applies theme values from fixed lists to CSS variables. Light and dark come from the same tokens.

const ACCENTS = { blue: "#3b6fe0", teal: "#11867f", green: "#2f8a3e", amber: "#b7791f", orange: "#d0602a", red: "#c93c3c",
  pink: "#c2417f", purple: "#7a4fd0", graphite: "#5b6270" };
const FONTS = { system: "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif", serif: "Georgia, 'Times New Roman', serif",
  mono: "ui-monospace, 'SF Mono', Menlo, Consolas, monospace", rounded: "ui-rounded, 'SF Pro Rounded', system-ui, sans-serif" };
const DENSITY = { compact: 0.75, normal: 1, comfortable: 1.3 };

export function applyPrefs(prefs) {
  if (!prefs) return;
  const t = prefs.theme || {};
  const root = document.documentElement;
  const dark = t.mode === "dark" || (t.mode !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  root.dataset.theme = dark ? "dark" : "light";
  root.style.setProperty("--accent", ACCENTS[t.accent] || ACCENTS.blue);
  root.style.setProperty("--font", FONTS[t.font] || FONTS.system);
  root.style.setProperty("--fs", `${t.font_size || 14}px`);
  root.style.setProperty("--dens", DENSITY[t.density] || 1);
  root.style.setProperty("--rs", (t.radius ?? 8) / 8);
  for (const part of ["sidebar", "statusbar", "topbar"]) document.body.classList.toggle(`hide-${part}`, (prefs.hidden || []).includes(part));
}

export function watchSystem(getPrefs) {
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => applyPrefs(getPrefs()));
}
