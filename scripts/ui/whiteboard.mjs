import { writeFileSync } from "node:fs";
import { PORT, assert, drag, suite, until, wait } from "./harness.mjs";

await suite("whiteboard", async (page) => {
  const P = ".panel-whiteboard";
  const post = async (path, body) => {
    const r = await fetch(`http://127.0.0.1:${PORT}${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const out = await r.json();
    assert(r.ok, `${path}: ${out.error}`);
    return out.result;
  };
  const call = (tool, args = {}) => post(`/api/apps/whiteboard/call/${tool}`, { args });
  const shot = async (name) => {
    if (!process.env.SHOTS) return;
    await wait(400);
    writeFileSync(`${process.env.SHOTS}/whiteboard-${name}.png`, Buffer.from((await page.send("Page.captureScreenshot", {})).result.data, "base64"));
  };
  const see = async (js, what, ms = 5000) => assert(await until(() => page.ev(js), ms), `${what} ${await page.ev("document.querySelector('.panel-error')?.textContent || ''")}`);
  const press = (label) => page.ev(`(() => { document.querySelector('${P} [aria-label=${JSON.stringify(label)}]').click(); return true; })()`);
  const CODES = { Enter: 13, Escape: 27, Delete: 46, z: 90, d: 68, a: 65, r: 82 };
  const key = async (k, modifiers = 0) => {
    for (const type of ["keyDown", "keyUp"]) await page.send("Input.dispatchKeyEvent", { type, key: k, code: k.length === 1 ? `Key${k.toUpperCase()}` : k, windowsVirtualKeyCode: CODES[k], modifiers });
    await wait(80);
  };
  const type = (text) => page.send("Input.insertText", { text });
  const count = (n) => see(`document.querySelectorAll('${P} .wb-el').length === ${n}`, `not ${n} elements on the canvas`);
  const saved = async (test, what) => {
    let d;
    assert(await until(async () => { const [first] = await call("list_drawings"); d = first && await call("load", { drawing_id: first.id }); return d && test(d.elements); }, 5000), `${what}: ${JSON.stringify(d?.elements)}`);
    return d;
  };
  const outside = () => page.ev(`(() => { const s = document.querySelector('${P} .wb-stage').getBoundingClientRect(); return [...document.querySelectorAll('${P} .wb-el')].filter((e) => { const r = e.getBoundingClientRect(); return r.width && (r.left < s.left || r.right > s.right || r.top < s.top || r.bottom > s.bottom); }).length; })()`);
  const META = 4, SHIFT = 8;

  await post("/api/layout/op", { op: "open", args: { app: "whiteboard", where: "right" } });
  await see(`!!document.querySelector('${P} .wb-stage')`, "no canvas");
  await page.ev("window.atomic.commands.run('panel.maximize', { panel: 'whiteboard' }).catch(() => {}), true");
  await see(`!document.querySelector('${P} .wb-hint').hidden`, "no hint on a blank canvas");
  await wait(500);
  const box = await page.ev(`(() => { const r = document.querySelector('${P} .wb-stage').getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; })()`);
  const at = (x, y) => [box.x + x, box.y + y];
  await shot("blank");

  // By hand: two shapes, words on one, an arrow that holds on to both, a pen stroke and a text.
  await press("Rectangle (R)");
  await drag(page, ...at(120, 160), ...at(300, 250));
  await count(1);
  await key("Enter");
  await see(`document.activeElement?.className === 'wb-edit'`, "Enter does not write on the shape");
  await type("Web app");
  await key("Escape");
  await press("Ellipse (O)");
  await drag(page, ...at(500, 330), ...at(660, 430));
  await press("Arrow (A)");
  await drag(page, ...at(210, 205), ...at(580, 380));
  await press("Pen (P)");
  await drag(page, ...at(420, 140), ...at(560, 200));
  await press("Text (T)");
  await drag(page, ...at(150, 420), ...at(150, 420), 1);
  await type("A note");
  await key("Escape");
  await count(5);
  const mine = await saved((e) => e.length === 5 && e.some((x) => x.text === "A note"), "the drawing was not saved");
  const web = mine.elements.find((e) => e.text === "Web app"), arrow = mine.elements.find((e) => e.type === "arrow");
  assert(web?.type === "rect" && Math.abs(web.w - 180) < 3, `the rectangle is wrong: ${JSON.stringify(web)}`);
  assert(arrow.from === web.id && arrow.to === mine.elements.find((e) => e.type === "ellipse").id, "the arrow did not attach");
  await shot("by-hand");

  // Moving a shape takes the arrow with it; undo and redo; delete takes the arrow away.
  const line = `document.querySelector('${P} [data-id="${arrow.id}"] path').getAttribute('d')`;
  const was = await page.ev(line);
  await press("Select (V)");
  await drag(page, ...at(210, 180), ...at(210, 280));
  await see(`${line} !== ${JSON.stringify(was)}`, "the arrow did not follow its shape");
  await saved((e) => Math.abs(e.find((x) => x.id === web.id).y - web.y - 100) < 3, "the move was not saved");
  await key("z", META);
  await see(`${line} === ${JSON.stringify(was)}`, "undo did not put the shape back");
  await key("z", META | SHIFT);
  await see(`${line} !== ${JSON.stringify(was)}`, "redo did nothing");
  await key("z", META);
  await key("Delete");
  await count(3);
  await key("z", META);
  await count(5);
  await saved((e) => e.length === 5 && e.find((x) => x.id === arrow.id)?.from === web.id, "undo of a delete was not saved");

  // Style and duplicate.
  await drag(page, ...at(210, 180), ...at(210, 180), 1);
  await press("Blue");
  await press("Light fill");
  await saved((e) => { const x = e.find((y) => y.id === web.id); return x.color === "blue" && x.fill === "soft"; }, "the style was not saved");
  await key("d", META);
  await count(6);
  await key("Delete");
  await count(5);

  // The assistant's change to the same drawing appears, and the owner's stay.
  await call("edit_drawing", { drawing: mine.title, boxes: [{ name: "Database", shape: "cylinder" }], arrows: [{ from: "Web app", to: "Database", label: "SQL" }] });
  await see(`[...document.querySelectorAll('${P} .wb-el text')].some((t) => t.textContent === 'Database')`, "the assistant's box does not show");
  await count(7);
  await shot("edited");

  // A diagram it draws opens by itself.
  await call("draw_diagram", { title: "URL shortener", boxes: [{ name: "User", shape: "ellipse" }, { name: "Load balancer", color: "purple" }, { name: "API server", color: "blue" }, { name: "Analytics worker", color: "green" },
    { name: "Redis cache", shape: "cylinder", color: "red" }, { name: "Postgres", shape: "cylinder", color: "orange" }, { name: "Queue", color: "yellow" }, { name: "Cache hit?", shape: "diamond" }],
  arrows: [{ from: "User", to: "Load balancer", label: "HTTPS" }, { from: "Load balancer", to: "API server" }, { from: "API server", to: "Cache hit?" }, { from: "Cache hit?", to: "Redis cache", label: "yes" },
    { from: "Cache hit?", to: "Postgres", label: "no" }, { from: "API server", to: "Queue", label: "click events" }, { from: "Queue", to: "Analytics worker" }, { from: "Analytics worker", to: "Postgres", label: "write" },
    { from: "Postgres", to: "Redis cache", label: "fill" }, { from: "Queue", to: "Queue", label: "retry" }] });
  await see(`document.querySelector('${P} .wb-title').textContent.includes('URL shortener')`, "the diagram did not open");
  await count(18);
  assert(await outside() === 0, "part of the diagram is out of view");
  await shot("diagram");
  await call("tidy_drawing", { drawing: "URL shortener", direction: "right" });
  await wait(600);
  await shot("diagram-right");

  // Freehand: strokes the assistant writes as SVG paths.
  await call("draw_picture", { title: "Cat", shapes: [
    { type: "pen", name: "tail", d: "M520 470 C640 480 680 380 630 320 C600 285 570 320 600 345", color: "orange", width: 10 },
    { type: "pen", name: "body", d: "M330 330 C270 400 260 500 300 530 C360 550 470 550 520 530 C560 480 530 390 470 330 Z", color: "orange", fill: "soft", width: 3 },
    { type: "pen", name: "head", d: "M300 230 C295 190 295 150 305 120 C325 135 345 155 360 170 C385 163 415 163 440 170 C455 155 475 135 495 120 C505 150 505 190 500 230 C510 300 460 345 400 345 C340 345 290 300 300 230 Z", color: "orange", fill: "soft", width: 3 },
    { type: "pen", name: "left eye", d: "M345 235 a12 16 0 1 0 24 0 a12 16 0 1 0 -24 0 Z", fill: "solid" }, { type: "pen", name: "right eye", d: "M431 235 a12 16 0 1 0 24 0 a12 16 0 1 0 -24 0 Z", fill: "solid" },
    { type: "pen", name: "nose", d: "M390 272 L410 272 L400 284 Z", color: "pink", fill: "solid" }, { type: "pen", name: "mouth", d: "M400 284 C400 305 375 308 368 295 M400 284 C400 305 425 308 432 295", width: 3 },
    { type: "pen", name: "whiskers", d: "M330 280 Q290 270 250 272 M330 292 Q290 294 254 306 M470 280 Q510 270 550 272 M470 292 Q510 294 546 306" },
    { type: "pen", name: "paws", d: "M345 540 C345 500 390 500 392 540 M410 540 C410 500 455 500 457 540", color: "orange", width: 3 }] });
  await count(14);
  assert(await outside() === 0, "part of the sketch is out of view");
  await shot("cat");

  await call("draw_picture", { title: "House", shapes: [
    { type: "rect", x: 0, y: 470, w: 800, h: 90, color: "green", fill: "soft" }, { type: "ellipse", x: 640, y: 40, w: 90, h: 90, color: "yellow", fill: "solid" },
    { type: "rect", x: 200, y: 280, w: 280, h: 200, color: "orange", fill: "soft" }, { type: "triangle", x: 170, y: 150, w: 340, h: 130, color: "red", fill: "solid" },
    { type: "rect", x: 310, y: 380, w: 60, h: 100, color: "purple", fill: "solid" }, { type: "rect", x: 590, y: 370, w: 26, h: 110, color: "orange", fill: "solid" },
    { type: "curve", points: [[540, 370], [530, 270], [600, 220], [680, 270], [665, 370]], color: "green", fill: "solid" }, { type: "text", x: 330, y: 500, text: "Home", size: 32 }] });
  await count(8);
  await shot("house");

  // The files: a real picture, with nothing left for the page to resolve.
  await page.ev(`(() => { window.__files = []; const make = URL.createObjectURL; URL.createObjectURL = (b) => { window.__files.push(b); return make.call(URL, b); }; HTMLAnchorElement.prototype.click = function () {}; return true; })()`);
  for (const what of ["Download SVG", "Download PNG"]) {
    await press("Drawing actions");
    await see("!!document.querySelector('.ui-menu')", "no actions menu");
    await page.ev(`(() => { [...document.querySelectorAll('.ui-menu-item')].find((b) => b.textContent.trim() === '${what}').click(); return true; })()`);
  }
  await see("window.__files.length >= 3 && window.__files.at(-1).type === 'image/png' && window.__files.at(-1).size > 5000", "no PNG was made");
  const code = await page.ev("window.__files[0].text()");
  assert(code.startsWith("<svg") && code.includes("Home") && !code.includes("var("), "the SVG still depends on the page");

  // Narrow, and dark.
  await page.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "dark" }] });
  await call("open_drawing", { drawing: "URL shortener" });
  await count(18);
  await shot("dark");
  await page.ev("window.atomic.commands.run('panel.maximize', { panel: 'whiteboard' }).catch(() => {}), true");
  await wait(700);
  assert(await outside() === 0, "the drawing does not follow the panel's size");
  await shot("beside-chat");
  console.log("ok   whiteboard");
});
