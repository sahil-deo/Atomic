// Projects: a project is a folder. Choosing one, with the recent ones first, and browsing for a new one.

import { api } from "./api.js";
import { h, icon, uiConfirm } from "./dom.js";
import { state, emit, load, save } from "./store.js";

const recent = () => load("projects:recent", []);

/** Saved projects, the last opened first. */
export function projects() {
  const order = recent();
  const at = (p) => { const i = order.indexOf(p.id); return i < 0 ? order.length : i; };
  return [...state.projects].sort((a, b) => at(a) - at(b) || a.name.localeCompare(b.name));
}

export const projectOf = (path) => state.projects.filter((p) => path === p.path || path.startsWith(p.path.replace(/[\\/]$/, "") + (p.path.includes("\\") ? "\\" : "/")))
  .sort((a, b) => b.path.length - a.path.length)[0] || null;

/** Make it the project Code starts in. null closes it. */
export function openProject(id) {
  if (id) save("projects:recent", [id, ...recent().filter((x) => x !== id)].slice(0, 30));
  save("project", id);
  state.project = id;
  emit("project-changed", id);
}

/** Open a folder as a project, adding it if it is new. */
export async function addProject(path) {
  const p = await api.post("/api/projects", { path });
  if (!state.projects.some((x) => x.id === p.id)) state.projects = [...state.projects, p];
  openProject(p.id);
  return p;
}

export async function removeProject(p) {
  if (!(await uiConfirm({ title: `Remove ${p.name}?`, message: "Atomic forgets this project and no longer shares its folder. The files stay where they are.", confirmLabel: "Remove" }))) return;
  await api.del(`/api/projects/${p.id}`);
  state.projects = state.projects.filter((x) => x.id !== p.id);
  if (state.project === p.id) openProject(null);
  emit("projects-changed");
}

/** A dialog for finding a folder. Opens it as a project; resolves to the project, or null. */
export function browseForProject() {
  return new Promise((resolve) => {
    let here = null;
    let hi = -1;
    const path = h("input", { class: "folder-path", "aria-label": "Folder path", spellcheck: "false", autocomplete: "off" });
    const up = h("button", { type: "button", class: "icon-btn", title: "Folder above", "aria-label": "Folder above", onclick: () => go(here.parent) }, icon("chevron_up", 15));
    const list = h("ul", { class: "folder-list", role: "listbox", "aria-label": "Folders", tabindex: "0" });
    const err = h("div", { class: "prompt-modal-err", role: "alert" });
    const openBtn = h("button", { type: "submit", class: "primary" }, "Open");
    const form = h("form", { class: "ui-dialog folder-dialog", role: "dialog", "aria-modal": "true", "aria-label": "Open a project folder", onsubmit: submit },
      h("div", { class: "ui-dialog-head" }, h("strong", {}, "Open a project folder"), h("button", { type: "button", class: "icon-btn", title: "Close", "aria-label": "Close", onclick: () => finish(null) }, icon("x", 14))),
      h("div", { class: "folder-bar" }, up, path), list, err,
      h("p", { class: "help" }, "Atomic's apps and assistant will be able to reach everything in this folder."),
      h("div", { class: "ui-dialog-actions" }, openBtn, h("button", { type: "button", onclick: () => finish(null) }, "Cancel")));
    const overlay = h("div", { class: "ui-dialog-overlay", onpointerdown: (e) => { if (e.target === overlay) finish(null); } }, form);

    function finish(value) {
      overlay.classList.add("closing");
      setTimeout(() => overlay.remove(), 170);
      resolve(value);
    }
    async function go(to) {
      try { here = await api.get(`/api/browse${to ? `?path=${encodeURIComponent(to)}` : ""}`); }
      catch (e) { err.textContent = e.message; return false; }
      err.textContent = "";
      hi = -1;
      path.value = here.path;
      up.disabled = !here.parent;
      openBtn.textContent = `Open ${here.name}`;
      list.replaceChildren(...here.folders.map((f, i) => h("li", { role: "option", "aria-label": f.name, "aria-selected": "false", title: f.path, onclick: () => go(f.path), onpointerenter: () => mark(i) },
        icon(f.project ? "code" : "folder", 14), h("span", {}, f.name), f.project ? h("span", { class: "folder-tag" }, "project") : null, icon("chevron_right", 12))),
      ...(here.folders.length ? [] : [h("li", { class: "folder-none" }, "No folders in here.")]));
      list.scrollTop = 0;
      return true;
    }
    function mark(i) {
      hi = i;
      [...list.children].forEach((li, n) => li.setAttribute("aria-selected", String(n === i)));
    }
    async function submit(e) {
      e.preventDefault();
      // A typed path is gone to first, so what opens is what the button says.
      if (path.value.trim() !== here?.path) { await go(path.value.trim()); return; }
      openBtn.disabled = true;
      try { finish(await addProject(here.path)); } catch (ex) { err.textContent = ex.message; openBtn.disabled = false; }
    }
    form.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); finish(null); return; }
      if (!here || !["ArrowDown", "ArrowUp"].includes(e.key) || !here.folders.length) {
        if (e.key === "Enter" && e.target === list && hi >= 0) { e.preventDefault(); go(here.folders[hi].path); }
        return;
      }
      e.preventDefault();
      mark((hi + (e.key === "ArrowDown" ? 1 : -1) + here.folders.length) % here.folders.length);
      list.children[hi].scrollIntoView({ block: "nearest" });
      list.focus();
    });
    document.body.append(overlay);
    const last = projects()[0]?.path;
    go(last ? last.replace(/[\\/][^\\/]+[\\/]?$/, "") || null : null).then((ok) => ok || go(null)).then(() => { path.focus(); path.setSelectionRange(path.value.length, path.value.length); });
  });
}

/** "Which project?": the saved ones and a way to add one. Redraws itself as projects come and go. */
export function projectChooser() {
  const list = h("div", { class: "proj-list" });
  const fail = (e) => emit("toast", { text: e.message, error: true });
  const el = h("div", { class: "proj-chooser" }, icon("code", 28), h("h2", {}, "Open a project"), h("p", { class: "help" }, "A project is a folder. Code starts there, and Atomic can reach its files."), list,
    h("button", { type: "button", class: "proj-browse", onclick: () => browseForProject().catch(fail) }, icon("folder_plus", 15), "Open folder…"));
  el.draw = () => {
    list.replaceChildren(...projects().map((p) => h("div", { class: `proj-row${p.missing ? " missing" : ""}` },
      h("button", { type: "button", class: "proj-open", disabled: p.missing, "aria-label": p.name, title: p.missing ? "This folder is not there any more" : p.path, onclick: () => openProject(p.id) },
        icon("folder", 15), h("span", { class: "proj-name" }, p.name), h("span", { class: "proj-path" }, p.missing ? "folder not found" : `\u200e${p.path}`)),
      h("button", { type: "button", class: "icon-btn", title: "Remove from the list", "aria-label": `Remove ${p.name} from the list`, onclick: () => removeProject(p).catch(fail) }, icon("x", 12)))));
    el.querySelector(".proj-browse").classList.toggle("primary", !state.projects.length);
  };
  el.draw();
  return el;
}
