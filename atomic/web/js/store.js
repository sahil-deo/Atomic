// Shared state and a small event bus between modules. Server events arrive as "server:<kind>".

export const state = {
  apps: [], panels: {}, layout: null, layouts: [], prefs: null, projects: [], models: {}, skills: [], approvals: [], running: {}, notifications: [],
  conversation: null,   // the open conversation id
  project: null,        // the current project id, or null for none
  focus: null,          // the focused panel id
};

const handlers = new Map();

export function on(name, fn) {
  if (!handlers.has(name)) handlers.set(name, new Set());
  handlers.get(name).add(fn);
  return () => handlers.get(name)?.delete(fn);
}

export function emit(name, detail) {
  for (const fn of [...(handlers.get(name) || [])]) {
    try { fn(detail); } catch (e) { console.error(e); }
  }
}

let source = null;

/** Connect to the server's event stream; reconnects on its own. */
export function connect() {
  source?.close();
  // The server leaves out the system notification when a page says it can show its own.
  const desktop = window.Notification?.permission === "granted";
  source = new EventSource(desktop ? "/api/events?desktop=1" : "/api/events");
  source.addEventListener("hello", () => emit("connected"));
  source.onmessage = (e) => {
    let msg;
    try { msg = JSON.parse(e.data); } catch { return; }
    emit(`server:${msg.kind}`, msg);
  };
  source.onerror = () => emit("disconnected");
}

export function load(key, fallback) {
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
}

export function save(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private mode */ }
}
