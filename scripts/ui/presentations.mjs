import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { PORT, assert, until, suite, wait } from "./harness.mjs";

const PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";
const dir = mkdtempSync(join(tmpdir(), "atomic-decks-"));
const file = join(dir, "talk.md");
writeFileSync(join(dir, "red dot.svg"), '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="320"><rect width="640" height="320" rx="24" fill="#b85c38"/><circle cx="320" cy="160" r="90" fill="#faf9f6"/></svg>');
writeFileSync(join(dir, "other.md"), "# Other deck\n\n## Second\n");
writeFileSync(file, `# Solar power
A short talk, with **bold** claims

<!-- Say hello first -->

---

## Costs

| Year | Price | Note |
|:-----|------:|:----:|
| 2015 | 1.20  | ~~high~~ |
| 2025 | 0.24  | \`low\` |

See [the site](https://example.com), [another deck](other.md) or [the picture](#a-picture).

- [x] measured
- [ ] checked
  - nested

---

## A picture

![A red dot](red%20dot.svg)

---

## Missing

![Gone](nope.png)

---

## Too much

${Array.from({ length: 24 }, (_, i) => `- Point ${i + 1} with some words after it`).join("\n")}
`);

try {
  await suite("presentations", async (page) => {
    const P = ".panel-presentations";
    const json = (path, method, body) => fetch(`http://127.0.0.1:${PORT}${path}`, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const shot = async (name) => {
      if (!process.env.SHOTS) return;
      await wait(600);
      writeFileSync(`${process.env.SHOTS}/presentations-${name}.png`, Buffer.from((await page.send("Page.captureScreenshot", {})).result.data, "base64"));
    };
    const see = (js, what, ms = 5000) => until(() => page.ev(js), ms).then((ok) => assert(ok, what));
    const on = (sel, act) => page.ev(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); ${act}; return true; })()`);
    const press = (text) => page.ev(`(() => { [...document.querySelectorAll('${P} button, .ui-dialog button, .ui-menu button')].find((b) => b.textContent.trim() === ${JSON.stringify(text)}).click(); return true; })()`);
    const at = (n) => see(`document.querySelector('${P} .deck-where')?.textContent === '${n}'`, `not on slide ${n}`);
    const S = `${P} .deck-stage .deck-body`;

    assert((await json("/api/settings", "PUT", { folders: [dir] })).ok, "could not share the throwaway folder");
    await json("/api/layout/op", "POST", { op: "open", args: { app: "presentations", where: "right" } });
    await see(`document.querySelector('${P} .app-empty')?.textContent.includes('No presentations')`, "no empty message");
    await shot("empty");

    // A markdown file from outside the Presentations folder.
    await page.ev("window.atomic.commands.run('panel.maximize', { panel: 'presentations' }).catch(() => {}), true");
    await press("Open file");
    await see("!!document.querySelector('.ui-dialog-input')", "no dialog");
    await on(".ui-dialog-input", "e.value = 'talk.md'");
    await press("Open");
    await at("1 / 5");
    await see(`document.querySelector('${P} .deck-notes').textContent.includes('Say hello first') && !document.querySelector('${S}').textContent.includes('Say hello')`, "speaker notes are not kept apart");
    await shot("title");

    await on(`${P} [aria-label="Next slide"]`, "e.click()");
    await at("2 / 5");
    await see(`document.querySelectorAll('${S} td').length === 6 && getComputedStyle(document.querySelector('${S} td:nth-child(2)')).textAlign === 'right'`, "the table is wrong");
    assert(await page.ev(`document.querySelector('${S} a[target=_blank]').href === 'https://example.com/'`), "the web link is wrong");
    await shot("table");
    await on(`${S} [data-link^="#"]`, "e.click()");
    await at("3 / 5");
    await see(`document.querySelector('${S} img')?.naturalWidth === 640`, "the local picture did not load");
    await shot("picture");
    await on(`${P} .deck-stage`, "e.focus()");
    await page.key("ArrowRight");
    await at("4 / 5");
    await see(`document.querySelector('${S} .deck-missing')?.textContent.includes('Gone')`, "a missing picture is not explained");
    await page.key("End");
    await at("5 / 5");
    await see(`(() => { const b = document.querySelector('${S}'); return b.scrollHeight <= b.clientHeight + 1 && parseFloat(b.style.getPropertyValue('--fit')) < 1; })()`, "a full slide was not made to fit");
    await shot("full");

    // Presenting.
    await on(`${P} .deck-thumb`, "e.click()");
    await at("1 / 5");
    await press("Present");
    await see("!!document.querySelector('.deck-show .deck-body')", "presenting did not start");
    await page.key("ArrowRight");
    await see("document.querySelector('.deck-num')?.textContent === '2 / 5'", "the arrow key did not turn the page");
    await shot("present");
    await page.key("Escape");
    await see("!document.querySelector('.deck-show')", "Escape did not end it");
    await at("2 / 5");

    // Editing: live slide, autosave, and a picture.
    await press("Edit");
    await on(`${P} .deck-text`, "const at = e.value.indexOf('## Costs') + 8; e.setRangeText(' today', at, at, 'end'); e.dispatchEvent(new Event('input'))");
    await see(`document.querySelector('${S} h2').textContent === 'Costs today'`, "the slide did not follow the text");
    await until(() => readFileSync(file, "utf8").includes("## Costs today"), 4000);
    assert(readFileSync(file, "utf8").includes("## Costs today\n"), "the text was not saved");
    await at("2 / 5");
    await shot("edit");
    await page.ev(`(() => { const d = new DataTransfer(); d.items.add(new File([Uint8Array.from(atob('${PNG}'), (c) => c.charCodeAt(0))], 'my dot.png', { type: 'image/png' }));
      document.querySelector('${P} .deck-text').dispatchEvent(new DragEvent('drop', { dataTransfer: d, bubbles: true, cancelable: true })); return true; })()`);
    await see(`document.querySelector('${S} img')?.naturalWidth === 1`, "the dropped picture is not on the slide");
    assert(await until(() => readFileSync(file, "utf8").includes("  - nested\n\n![my dot](images/my-dot.png)\n\n---"), 4000), `the picture is in the wrong place:\n${readFileSync(file, "utf8")}`);

    // A theme is kept in the file and shown on every slide.
    await press("Slides");
    await on(`${P} [aria-label="Presentation actions"]`, "e.click()");
    await on('.ui-menu [data-value="theme"]', "e.click()");
    await see(`document.querySelector('.ui-menu .selected')?.textContent === 'Match app'`, "the theme menu did not open");
    await shot("theme-menu");
    await on('.ui-menu [data-value="paper"]', "e.click()");
    await see(`document.querySelectorAll('${P} .deck-slide[data-deck="paper"]').length === 6`, "the slide theme was not applied");
    assert(readFileSync(file, "utf8").startsWith("---\ntheme: paper\n---\n"), "the theme is not in the file");
    await at("2 / 5");
    await shot("paper");

    // PDF: made here and downloaded, with a page the shape of a slide for each.
    await page.ev(`(() => {
      const make = URL.createObjectURL.bind(URL), click = HTMLAnchorElement.prototype.click;
      URL.createObjectURL = (b) => { if (b.type === "application/pdf") { const f = new FileReader(); f.onload = () => { window.madePdf = f.result.split(",")[1]; }; f.readAsDataURL(b); } return make(b); };
      HTMLAnchorElement.prototype.click = function () { if (this.download) window.savedAs = this.download; else click.call(this); };
    })(), true`);
    await on(`${P} [aria-label="Presentation actions"]`, "e.click()");
    await on('.ui-menu [data-value="pdf"]', "e.click()");
    await see("window.savedAs === 'Solar power.pdf' && !!window.madePdf", "no PDF was downloaded", 20000);
    const pdf = Buffer.from(await page.ev("window.madePdf"), "base64");
    if (process.env.SHOTS) writeFileSync(`${process.env.SHOTS}/presentations.pdf`, pdf);
    const code = pdf.toString("latin1");
    const count = (re) => code.match(re)?.length || 0;
    assert(count(/\/Type \/Page /g) === 5 && count(/\/MediaBox \[0 0 960 540\]/g) === 5, "the PDF does not have a page for each slide");
    assert(code.includes("/URI (https://example.com/)") && count(/\/Dest \[/g) === 1, "the PDF lost its links");
    assert(code.includes([..."Solar"].map((c) => c.charCodeAt(0).toString(16).padStart(4, "0")).join("")), "the PDF's text cannot be searched");
    assert(await page.ev("!document.querySelector('.deck-print')"), "the slides for the PDF were left behind");

    // Something else changes the file.
    await json("/api/apps/presentations/call/edit_slide", "POST", { args: { presentation: "talk.md", slide: 2, text: "## Changed outside" } });
    await see(`document.querySelector('${S} h2')?.textContent === 'Changed outside'`, "a change from outside was not shown");
    await at("2 / 5");

    // A link to another deck, then a new one.
    await json("/api/apps/presentations/call/edit_slide", "POST", { args: { presentation: "talk.md", slide: 2, text: "[another](other.md)" } });
    await see(`!!document.querySelector('${S} [data-link="other.md"]')`, "no link");
    await on(`${S} [data-link="other.md"]`, "e.click()");
    await see(`document.querySelector('${P} .files-preview-head .deck-name').textContent === 'Other deck'`, "the link did not open the other deck");
    await press("New presentation");
    await see("!!document.querySelector('.ui-dialog-input')", "no dialog");
    await on(".ui-dialog-input", "e.value = 'My plan'");
    await press("Create");
    await see(`document.querySelector('${P} .app-list li.sel')?.textContent.includes('My plan')`, "the new deck is not in the list");
    await see(`document.querySelector('${P} .deck-text').value.startsWith('# My plan')`, "the new deck is not open");
    if (process.env.SHOTS) {
      await page.ev("document.documentElement.dataset.theme = 'light'; true");
      await shot("light");
      await press("Slides");
      await shot("light-slides");
    }
    // The missing picture is asked for and refused; that is not a page error.
    page.errors.splice(0, page.errors.length, ...page.errors.filter((e) => !/status of 400 .*presentations\/call\/picture/.test(e)));
    console.log("ok   Presentations: markdown, pictures, links, fit, presenting, editing, live changes");
  });
} finally {
  rmSync(dir, { recursive: true, force: true });
}
