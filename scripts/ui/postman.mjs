import { writeFileSync } from "node:fs";
import http from "node:http";
import { PORT, assert, until, suite, wait } from "./harness.mjs";

// A small API to test against: echoes what it was sent.
const api = http.createServer((req, res) => {
  let body = "";
  req.on("data", (d) => (body += d));
  req.on("end", () => {
    res.writeHead(req.url === "/missing" ? 404 : 200, { "Content-Type": "application/json", "X-Echo": req.headers["x-test"] || "" });
    res.end(`{"id":12345678901234567890,"method":"${req.method}","empty":[],"got":${body || "null"}}`);
  });
});
await new Promise((r) => api.listen(0, "127.0.0.1", r));
const base = `127.0.0.1:${api.address().port}`;

try {
  await suite("postman", async (page) => {
    const P = ".panel-postman";
    const shot = async (name) => {
      if (!process.env.SHOTS) return;
      await wait(500);
      writeFileSync(`${process.env.SHOTS}/postman-${name}.png`, Buffer.from((await page.send("Page.captureScreenshot", {})).result.data, "base64"));
    };
    const has = (sel, text) => until(() => page.ev(`[...document.querySelectorAll(${JSON.stringify(`${P} ${sel}`)})].some((e) => e.textContent.includes(${JSON.stringify(text)}))`), 5000);
    const fill = (label, value) => page.ev(`(() => { const e = document.querySelector('${P} [aria-label^="${label}"]'); e.value = ${JSON.stringify(value)}; e.dispatchEvent(new Event("input")); return true; })()`);
    const press = (text, scope = "") => page.ev(`(() => { [...document.querySelectorAll('${P} ${scope} button')].find((b) => b.textContent.trim() === ${JSON.stringify(text)}).click(); return true; })()`);
    const value = (label) => page.ev(`document.querySelector('${P} [aria-label^="${label}"]').value`);

    await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "postman", where: "right" } }) });
    assert(await until(() => page.ev(`!!document.querySelector('${P} .pm-form')`)), "the panel did not open");
    await shot("empty");

    await page.ev(`(() => { document.querySelector('${P} [aria-label="Method"]').click(); return true; })()`);
    assert(await until(() => page.ev("!!document.querySelector('.ui-menu [data-value=POST]')"), 3000), "the method menu did not open");
    await page.ev("(() => { document.querySelector('.ui-menu [data-value=POST]').click(); return true; })()");
    await fill("URL", `${base}/users`);
    await fill("Headers", "X-Test: hello");
    await fill("Body", '{"name": "Sam, {x}"}');
    await press("Send");
    assert(await has(".pm-status", "200 OK"), "no status shown");
    const out = await page.ev(`document.querySelector('${P} .pm-out').textContent`);
    assert(out.includes('\n  "id": 12345678901234567890,\n  "method": "POST",\n  "empty": [],\n  "got": {\n    "name": "Sam, {x}"\n  }\n}'), `the response is not laid out as sent: ${out}`);
    await press("Headers", ".pm-response");
    assert(await has(".pm-out", "x-echo: hello"), "the header was not sent, or response headers are not shown");
    await press("Body", ".pm-response");

    await fill("Request name", "Add user");
    await press("Save");
    assert(await has(".pm-item.sel", "Add user"), "the request was not saved");
    assert(await has(".pm-status", "200"), "saving lost the response");
    await shot("saved");

    // A new request starts empty; unsaved edits to each are kept.
    await fill("URL", `${base}/missing`);
    await press("New request");
    assert(await value("URL") === "" && await value("Headers") === "", "a new request is not empty");
    await fill("Headers", "nonsense");
    await fill("URL", base);
    await press("Send");
    assert(await has(".pm-error", "Name: value"), "a bad header line was not explained");
    await page.ev(`(() => { document.querySelector('${P} .pm-item').click(); return true; })()`);
    assert((await value("URL")).endsWith("/missing") && await value("Headers") === "X-Test: hello", "unsaved edits were lost");
    await press("Send");
    assert(await has(".pm-status.bad", "404"), "an error status is not shown as one");

    if (process.env.SHOTS) {
      await page.ev("window.atomic.commands.run('panel.maximize', { panel: 'postman' }).catch(() => {}), true");
      await shot("wide");
      await page.ev("document.documentElement.dataset.theme = 'dark'; true");
      await shot("dark");
    }
    console.log("ok   Postman send, response, headers, save, drafts, errors");
  });
} finally {
  api.close();
  api.closeAllConnections();
}
