// Takes the screenshots in Docs/images: a throwaway server with sample data, sample accounts and scripted model replies.
// Everything else is the real app: the panels, the tools the replies call and the approval card.
// Usage: node scripts/screenshots.mjs [name ...]   (set CHROME to the browser binary if it is not found)

import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { PORT, assert, suite, until, wait } from "./ui/harness.mjs";

const OUT = fileURLToPath(new URL("../Docs/images/", import.meta.url));
const only = process.argv.slice(2);
mkdirSync(OUT, { recursive: true });

// ---- Sample files
const root = mkdtempSync(join(realpathSync(tmpdir()), "atomic-shots-"));
process.on("exit", () => rmSync(root, { recursive: true, force: true }));
const docs = join(root, "Documents"), code = join(root, "trailmap");
mkdirSync(join(docs, "Presentations"), { recursive: true });
mkdirSync(join(code, "trailmap"), { recursive: true });
mkdirSync(join(code, "tests"));
writeFileSync(join(docs, "launch-plan.md"), "# Launch plan\n\n- Beta opens Monday\n");
writeFileSync(join(docs, "Presentations", "Trailmap launch.md"), `# Trailmap 1.0
Offline maps for people who walk

<!-- Thank the beta testers first. -->

---

## What the beta told us

| Question | Before | Now |
|:---------|-------:|----:|
| Maps that open offline | 61% | **98%** |
| Time to first route | 40 s | **9 s** |
| Weekly walkers | 210 | **1,340** |

- Offline first was the right call
- People share routes, not maps

<!-- Pause on the first row: it is why we rebuilt storage. -->

---

## What is next

1. Shared routes
2. Elevation profiles
3. A watch app
`);
writeFileSync(join(code, "README.md"), "# Trailmap\n\nPlan walking routes offline.\n");
writeFileSync(join(code, "pyproject.toml"), '[project]\nname = "trailmap"\nversion = "1.0.0"\n');
writeFileSync(join(code, "trailmap", "__init__.py"), "");
writeFileSync(join(code, "trailmap", "route.py"), `"""Routes: an ordered list of points, with distance and walking time."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from math import asin, cos, radians, sin, sqrt

EARTH_KM = 6371.0
WALKING_KMH = 4.5


@dataclass(frozen=True)
class Point:
    lat: float
    lon: float
    height: float = 0.0

    def distance_to(self, other: Point) -> float:
        """Kilometres to another point, along the surface."""
        dlat = radians(other.lat - self.lat)
        dlon = radians(other.lon - self.lon)
        a = sin(dlat / 2) ** 2 + cos(radians(self.lat)) * cos(radians(other.lat)) * sin(dlon / 2) ** 2
        return 2 * EARTH_KM * asin(sqrt(a))


@dataclass
class Route:
    name: str
    points: list[Point] = field(default_factory=list)

    @property
    def km(self) -> float:
        return sum(a.distance_to(b) for a, b in zip(self.points, self.points[1:]))

    @property
    def climb(self) -> float:
        """Metres gained, ignoring descents."""
        return sum(max(0.0, b.height - a.height) for a, b in zip(self.points, self.points[1:]))

    def hours(self) -> float:
        # Naismith's rule: one extra hour for every 600 m climbed.
        return self.km / WALKING_KMH + self.climb / 600
`);
writeFileSync(join(code, "tests", "test_route.py"), "from trailmap.route import Route\n\n\ndef test_empty_route():\n    assert Route(\"none\").km == 0\n");
try { execFileSync("git", ["init", "-q", code]); } catch { /* the Code panel works without git */ }

// ---- Sample accounts, answered inside the page
const pad = (n) => String(n).padStart(2, "0");
const day = (offset) => { const d = new Date(); d.setDate(d.getDate() + offset); return d; };
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const weekStart = -((new Date().getDay() + 6) % 7);
const ME = "alex@example.com", WORK = "alex@trailmap.example";
let eventNo = 0;
const event = (offset, from, to, title, account = WORK, more = {}) => {
  const d = day(offset), at = (t) => { const x = new Date(d); x.setHours(...t.split(":").map(Number), 0, 0); return x.toISOString(); };
  const label = offset === 0 ? "today" : offset === 1 ? "tomorrow" : d.toLocaleDateString("en", { weekday: "long" });
  return from ? { id: `ev${++eventNo}`, title, start: at(from), end: at(to), all_day: false, when: `${label} ${from}–${to}`, account, guests: [], attendees: [], ...more }
    : { id: `ev${++eventNo}`, title, start: iso(d), end: iso(day(offset + (more.days || 1))), all_day: true, when: `${label}, all day`, account, guests: [], attendees: [] };
};
const events = [];
for (const w of [0, 7]) {
  for (let i = 0; i < 5; i++) events.push(event(weekStart + w + i, "09:30", "09:45", "Standup"));
  events.push(
    event(weekStart + w, "11:00", "12:00", "Roadmap review"), event(weekStart + w, "15:00", "16:00", "1:1 with Priya"),
    event(weekStart + w + 1, "10:30", "12:00", "Design critique"), event(weekStart + w + 1, "18:00", "19:00", "Climbing", ME),
    event(weekStart + w + 2, "13:00", "14:00", "Lunch with Sam", ME), event(weekStart + w + 2, "15:00", "16:30", "Beta feedback"),
    event(weekStart + w + 3, "11:00", "12:00", "Launch rehearsal"), event(weekStart + w + 3, "16:00", "16:30", "Dentist", ME),
    event(weekStart + w + 4, "10:30", "11:30", "Demo day"), event(weekStart + w + 4, "14:00", "15:00", "Retro"),
    event(weekStart + w + 5, null, null, "Lake District walk", ME, { days: 2 }));
}
events.sort((a, b) => new Date(a.start) - new Date(b.start));
const mail = [
  [0.4, "Maya Chen <maya@trailmap.example>", "Launch deck: two small changes", "Slide 2 is great. Could we lead with the offline number, and", true, WORK],
  [1.2, "Priya Nair <priya@trailmap.example>", "Beta numbers for Monday", "98% of maps now open offline. The full table is attached", true, WORK],
  [2.5, "Sam Ortiz <sam@example.com>", "Lunch on Wednesday?", "The new place by the canal finally opened. 1pm?", true, ME],
  [5, "Jonas Weber <jonas@example.org>", "Route sharing feedback", "I sent a route to my walking group and all nine of them", false, WORK],
  [22, "Lakeside Cottages <stay@lakeside.example>", "Your booking is confirmed", "Two nights, check-in from 3pm. The key box code will", false, ME],
  [27, "Maya Chen <maya@trailmap.example>", "Press list", "Here are the six people I would write to first", false, WORK],
  [46, "City Library <no-reply@library.example>", "Two books are due Friday", "The Living Mountain and one other. Renew online", false, ME],
  [51, "Priya Nair <priya@trailmap.example>", "Re: storage rewrite", "Merged. Startup went from 40 seconds to 9 on my old phone", false, WORK],
].map(([hours, from, subject, snippet, unread, account], i) => {
  const at = new Date(Date.now() - hours * 3600e3);
  return { id: `m${i}`, thread_id: `t${i}`, from, to: account, subject, snippet, unread, account, date: at.toUTCString(), ts: at.getTime() };
});
const body = `<p>Hi Alex,</p><p>Slide 2 is great. Two small things before Monday:</p><ol><li>Could we lead with the offline number? 98% is the story.</li>
<li>The last slide needs a date for shared routes, even a rough one.</li></ol><p>I can present the middle part if you take the start and the end.</p><p>Maya</p>`;

const inPage = (data) => {
  const real = window.fetch.bind(window);
  const reply = (x) => new Response(JSON.stringify(x), { status: 200, headers: { "Content-Type": "application/json" } });
  window.fetch = async (url, opts) => {
    const u = String(url);
    if (u === "/api/accounts") return reply({ google: { accounts: [{ email: data.WORK, scopes: [] }, { email: data.ME, scopes: [] }] }, github: {}, generic: [] });
    const [, app, tool] = u.match(/^\/api\/apps\/(gmail|gcal)\/call\/(\w+)/) || [];
    if (!app) return real(url, opts);
    const args = JSON.parse(opts?.body || "{}").args || {};
    const mine = (x) => !args.accounts?.length || args.accounts.includes(x.account);
    if (tool === "week") {
      const from = new Date(`${args.start}T00:00:00`), to = new Date(from); to.setDate(to.getDate() + (args.days || 7));
      return reply({ result: { events: data.events.filter((e) => mine(e) && new Date(e.end) > from && new Date(e.start) < to) } });
    }
    if (tool === "get_event") return reply({ result: data.events.find((e) => e.id === args.id) });
    if (tool === "inbox") return reply({ result: { messages: data.mail.filter((m) => mine(m) && (!/unread/.test(args.query || "") || m.unread)), next_page: null } });
    if (tool === "thread") {
      const m = data.mail.find((x) => x.thread_id === args.id);
      return reply({ result: { id: args.id, messages: [{ ...m, body: m.snippet, body_html: data.body, attachments: [] }] } });
    }
    return reply({ result: {} });
  };
};

// ---- Scripted replies: which tool a request calls, and what is said once it has run
const SCRIPT = [
  ["remind me to send maya", { name: "reminders_add_todo", args: { text: "Send Maya the launch deck", when: "tomorrow at 10am" } },
    "Done. I'll remind you **tomorrow at 10:00** to send Maya the launch deck.\n\nTwo other things are due around then: *Reply to Jonas about route sharing* and *Book the train to Windermere*."],
  ["write the launch steps", { name: "files_write_file", args: { path: "launch-steps.md", text: "# Launch steps\n\n- Beta opens Monday\n- Lead with the offline number: 98%\n- Maya presents the middle part\n- Email the press list at 9:00\n" } }, "Saved."],
  ["draw a system design", { name: "whiteboard_draw_diagram", args: { title: "Route sharing", boxes: [
    { name: "Phone app", shape: "ellipse" }, { name: "API server", color: "blue" }, { name: "Route cache", shape: "cylinder", color: "red" }, { name: "Routes", shape: "cylinder", color: "orange" },
    { name: "Upload queue", color: "yellow" }, { name: "Map worker", color: "green" }, { name: "Map tiles", shape: "cylinder", color: "purple" }],
  arrows: [{ from: "Phone app", to: "API server", label: "HTTPS" }, { from: "API server", to: "Route cache", label: "read" }, { from: "API server", to: "Routes", label: "write" }, { from: "API server", to: "Upload queue", label: "new route" },
    { from: "Upload queue", to: "Map worker" }, { from: "Map worker", to: "Map tiles", label: "render" }] } },
    "Here is the design. Phones talk to one **API server**, which reads shared routes from a cache and writes them to the database.\n\nNew routes go through a **queue**, so drawing the map tiles never slows an upload down. Shall I add where sign-in happens?"],
  ["what does hours()", null, "`Route.hours()` estimates walking time in two parts:\n\n1. **Distance** at 4.5 km/h (`WALKING_KMH`)\n2. **Climb**, adding an hour for every 600 m gained. This is Naismith's rule.\n\nSo a 9 km route with 600 m of climb takes about **3 hours**. Descents are ignored.\n\nThe editor also flags `json` as an unused import on line 4. Shall I remove it?"],
];
const model = http.createServer((req, res) => {
  if (req.method === "GET") { res.writeHead(200, { "Content-Type": "application/json" }); return res.end(JSON.stringify({ data: [{ id: "demo" }] })); }
  let raw = "";
  req.on("data", (d) => (raw += d));
  req.on("end", () => {
    const msgs = JSON.parse(raw || "{}").messages || [];
    const asked = JSON.stringify(msgs.filter((m) => m.role === "user").at(-1)?.content || "").toLowerCase();
    const [, tool, words] = SCRIPT.find(([k]) => asked.includes(k)) || [null, null, "OK."];
    const call = tool && msgs.at(-1).role !== "tool";
    const delta = call ? { tool_calls: [{ index: 0, id: "call_1", function: { name: tool.name, arguments: JSON.stringify(tool.args) } }] } : { content: words };
    res.writeHead(200, { "Content-Type": "text/event-stream" });
    res.end(`data: ${JSON.stringify({ choices: [{ delta, finish_reason: call ? "tool_calls" : "stop" }] })}\n\ndata: [DONE]\n\n`);
  });
});
await new Promise((r) => model.listen(0, "127.0.0.1", r));

// ---- The screenshots
await suite("Screenshots", async (page) => {
  const json = async (method, url, data) => {
    const r = await fetch(`http://127.0.0.1:${PORT}${url}`, { method, headers: { "Content-Type": "application/json" }, body: data && JSON.stringify(data) });
    const out = await r.json();
    assert(r.ok, `${method} ${url}: ${out.error}`);
    return out;
  };
  const call = async (app, tool, args) => (await json("POST", `/api/apps/${app}/call/${tool}`, { args })).result;
  const panel = (app, params) => ({ type: "panel", app, ...(params ? { params } : {}) });
  const split = (dir, ...parts) => ({ type: "split", dir, sizes: parts.map((p) => p[0]), children: parts.map((p) => p[1]) });
  const arrange = (node) => json("PUT", "/api/layout", { layout: { root: node, floating: [] }, label: "Screenshot" });
  const sees = async (sel, words) => assert(await until(() => page.ev(`(document.querySelector(${JSON.stringify(sel)})?.innerText || "").replace(/\\u00a0/g, " ").includes(${JSON.stringify(words)})`)), `${sel} never showed "${words}"`);
  const newChat = async (title) => { const c = await json("POST", "/api/conversations", { title }); await page.ev(`void window.atomic.commands.run("chat.open", { id: ${JSON.stringify(c.id)} }), true`); await wait(400); };
  const say = (text) => page.ev(`(() => { const i = document.querySelector(".chat-input"); i.focus(); i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event("input", { bubbles: true })); document.querySelector(".send-btn").click(); return true; })()`);
  const theme = (mode) => page.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: mode }] });
  const shoot = async (name) => {
    await page.ev("document.activeElement?.blur(), document.querySelectorAll('.toast').forEach((t) => t.remove()), true");
    await wait(1200);
    const r = await page.send("Page.captureScreenshot", { format: "webp", quality: 88 });
    writeFileSync(join(OUT, `${name}.webp`), Buffer.from(r.result.data, "base64"));
    console.log(`ok   ${name}`);
  };
  const shot = async (name, body) => { if (!only.length || only.includes(name)) { await body(); await shoot(name); } };

  await json("PUT", "/api/settings", {
    folders: [docs], notifications: { desktop: false },
    models: { default: "Demo model", saved: { "Demo model": { provider: "openai", model: "demo", endpoint: `http://127.0.0.1:${model.address().port}/v1`, profile: "large" } } },
  });
  for (const [text, when] of [["Send the press list to Maya", "tomorrow at 9am"], ["Reply to Jonas about route sharing", "tomorrow at 11am"], ["Book the train to Windermere", "tomorrow at 6pm"], ["Water the plants", "every sunday at 10am"], ["Pick a date for shared routes"], ["Renew library books"]])
    await call("reminders", "add_todo", when ? { text, when } : { text });
  for (const n of [
    { title: "Book ideas", text: "The Living Mountain\nWanderlust\nThe Old Ways", color: "purple" },
    { title: "Wi-Fi at the cottage", text: "Network: Lakeside\nAsk at the desk for the password", color: "gray" },
    { title: "Shared routes", text: "A link opens the route even without the app. Start with read-only; editing together can wait.", color: "teal" },
    { title: "Retro notes", text: "Keep: weekly demos.\nChange: smaller pull requests.", color: "orange" },
    { title: "Packing", items: ["Waterproof jacket", "Map and compass", "Head torch", "Flask", "First aid kit"], color: "green" },
    { title: "Pasta for six", items: ["Tomatoes", "Basil", "Parmesan", "Good olive oil"], color: "red" },
    { title: "Launch day", items: ["Freeze the build", "Publish the release notes", "Email the press list", "Thank the beta testers"], color: "blue" },
    { title: "One line about Trailmap", text: "Offline maps for people who walk.", color: "yellow" },
  ]) await call("notes", "create_note", n);
  await call("notes", "check_item", { note: "Launch day", item: "Freeze the build" });
  await call("notes", "check_item", { note: "Packing", item: "Map and compass" });
  await call("notes", "pin_note", { note: "Launch day" });
  await call("notes", "pin_note", { note: "One line about Trailmap" });
  await call("automations", "create_automation", { watch: "email", sender: "maya@trailmap.example", ask: "Summarize it in one line and say if it needs an answer today", then: "notify" });
  await call("automations", "create_automation", { task: "Every morning, read my calendar and to-dos and tell me the three things that matter today.", name: "Morning plan", schedule: "every weekday at 8am" });
  await call("automations", "create_automation", { command: "git -C ~/trailmap fetch --all", name: "Fetch Trailmap", schedule: "every day at 7am" });
  for (const title of ["Plan the Lake District walk", "Summarize beta feedback", "Rename the storage module"]) await json("POST", "/api/conversations", { title });

  await page.send("Page.enable");
  await page.send("Page.addScriptToEvaluateOnNewDocument", { source: `(${inPage})(${JSON.stringify({ events, mail, body, ME, WORK })})` });
  await page.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 2, mobile: false });
  await theme("dark");
  await page.send("Page.reload");
  await wait(1500);
  assert(await until(() => page.ev("!!window.atomic?.state.connected && !!document.querySelector('.chat-input')")), "the app did not reload");

  await shot("workspace", async () => {
    await arrange(split("row", [0.62, panel("today")], [0.38, panel("chat")]));
    await newChat("Launch deck reminder");
    await say("Remind me to send Maya the launch deck tomorrow at 10am");
    await sees(".chat-list", "Two other things");
    await sees(".panel-today", "Launch deck: two small changes");
  });
  await shot("approval", async () => {
    await arrange(split("row", [0.55, panel("notes")], [0.45, panel("chat")]));
    await newChat("Launch steps");
    await say("Write the launch steps to the file launch-steps.md in my documents folder");
    assert(await until(() => page.ev("!!document.querySelector('.card.waiting')")), `no approval card: ${await page.ev("document.querySelector('.chat-list').innerText")}`);
  });
  await shot("mail-calendar", async () => {
    await arrange(split("row", [0.5, panel("gmail")], [0.5, panel("gcal")]));
    await sees(".panel-gmail", "Launch deck");
    await sees(".panel-gcal", "Standup");
  });
  await shot("code", async () => {
    await json("POST", "/api/projects", { path: code, name: "trailmap" });
    await arrange(split("row", [0.66, panel("code")], [0.34, panel("chat")]));
    await call("code", "open_project", { project: "trailmap" });
    await call("code", "open_code", { path: join(code, "trailmap", "route.py") });
    await sees(".panel-code .view-lines", "dataclass");
    await newChat("Walking time");
    await say("What does hours() in route.py do?");
    await sees(".chat-list", "Naismith");
  });
  await shot("presentations", async () => {
    await arrange(panel("presentations"));
    await call("presentations", "open_presentation", { presentation: "Trailmap launch", slide: 2 });
    await sees(".panel-presentations", "What the beta told us");
  });
  await shot("whiteboard", async () => {
    await arrange(split("row", [0.62, panel("whiteboard")], [0.38, panel("chat")]));
    await newChat("Route sharing design");
    await say("Draw a system design for sharing routes: phones, an API with a cache and a database, and a queue for map tiles");
    await sees(".chat-list", "never slows");
    await sees(".panel-whiteboard .wb-title", "Route sharing");
  });
  await shot("automations", async () => {
    const [rule] = await call("automations", "list_automations", {});
    await arrange(panel("automations", { automation: rule.id }));
    await sees(".panel-automations", "Morning plan");
  });
  await theme("light");
  await shot("notes-light", async () => {
    await arrange(split("row", [0.64, panel("notes")], [0.36, panel("reminders")]));
    await sees(".panel-notes", "Packing");
  });
  model.close();
});
