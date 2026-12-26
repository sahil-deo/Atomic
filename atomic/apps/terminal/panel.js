// Terminal panel: an interactive terminal (xterm.js) on a live shell, plus a log of commands the agent ran.

function loadScript(src) {
  if (document.querySelector(`script[src="${src}"]`)) return window.Terminal ? Promise.resolve() : new Promise((r) => document.querySelector(`script[src="${src}"]`).addEventListener("load", r));
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src;
    s.onload = resolve;
    s.onerror = () => reject(new Error(`Could not load ${src}`));
    document.head.append(s);
  });
}

function loadCss(href) {
  if (document.querySelector(`link[href="${href}"]`)) return;
  const l = document.createElement("link");
  l.rel = "stylesheet";
  l.href = href;
  document.head.append(l);
}

export async function render(el, ctx) {
  const { h } = ctx;
  const box = h("div", { class: "term-box" });
  el.append(box);
  loadCss("/static/vendor/xterm/xterm.css");
  await loadScript("/static/vendor/xterm/xterm.js");
  await loadScript("/static/vendor/xterm/addon-fit.js");
  const css = getComputedStyle(document.documentElement);
  const colours = () => ({ background: "#00000000", foreground: css.getPropertyValue("--text").trim(), cursor: css.getPropertyValue("--accent").trim(), selectionBackground: css.getPropertyValue("--border-2").trim() });
  const term = new window.Terminal({
    fontFamily: css.getPropertyValue("--mono") || "monospace", fontSize: 13, cursorBlink: true, scrollback: 5000, allowTransparency: true,
    theme: colours(),
  });
  // Light and dark, or a new accent, while it is open.
  const themeWatch = new MutationObserver(() => { term.options.theme = colours(); });
  themeWatch.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "data-style", "style"] });
  ctx.onClose(() => themeWatch.disconnect());
  const fit = new window.FitAddon.FitAddon();
  term.loadAddon(fit);
  term.open(box);
  try { fit.fit(); } catch { /* not visible yet */ }

  let ws = null;
  function connect() {
    const q = new URLSearchParams({ app: ctx.app, rows: term.rows, cols: term.cols });
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/terminal/ws?${q}`);
    ws.onmessage = (e) => term.write(e.data);
    ws.onclose = () => term.write("\r\n[disconnected; press Enter to reconnect]\r\n");
  }
  connect();
  const type = (d) => {
    if (!ws || ws.readyState !== WebSocket.OPEN) { if (d === "\r") { term.reset(); connect(); } return; }
    ws.send(d);
  };
  term.onData(type);
  const resize = () => {
    try { fit.fit(); } catch { return; }
    if (ws?.readyState === WebSocket.OPEN) ws.send("\x00" + JSON.stringify({ rows: term.rows, cols: term.cols }));
  };
  const ro = new ResizeObserver(resize);
  ro.observe(box);

  // Commands the agent ran show here in full; the model only sees the end of long output.
  ctx.on("server:terminal_run", (m) => {
    term.write(`\r\n\x1b[2m── Atomic ran: ${m.command}  (in ${m.cwd}, exit ${m.exit_code ?? "stopped"}) ──\x1b[0m\r\n`);
    term.write(m.output.replace(/\r?\n/g, "\r\n"));
    term.write("\x1b[2m──\x1b[0m\r\n");
  });
  ctx.onClose(() => { ro.disconnect(); ws?.close(); term.dispose(); });
  ctx.expose({
    current: () => "the terminal",
    type,   // live voice, after the owner approved it
    context: () => ({ label: "Terminal", detail: "interactive shell session" }),
  });
}
