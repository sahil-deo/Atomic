// Themes: picked in Settings > General. Glass has lenses; the others have none, and keep the sliding pill.
import { assert, suite, until, wait, PORT } from "./harness.mjs";

await suite("themes", async (page) => {
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "reminders", where: "right" } }) });
  const css = (sel, prop) => page.ev(`getComputedStyle(document.querySelector('${sel}'))['${prop}']`);
  const lensed = (sel) => page.ev(`/lens-\\d+/.test(getComputedStyle(document.querySelector('${sel}')).backdropFilter)`);
  const filters = () => page.ev("document.querySelectorAll('filter[id^=lens-]').length");
  const strip = ".panel-reminders .segmented";
  const pillOn = () => page.ev(`(() => { const g = document.querySelector('${strip} .glide').getBoundingClientRect(), b = document.querySelector('${strip} button.active').getBoundingClientRect(); return Math.abs(g.left - b.left) < 1 && Math.abs(g.width - b.width) < 1 && Math.abs(g.top - b.top) < 1; })()`);
  const background = () => page.ev("(() => { const f = document.querySelector('.settings-modal [aria-label=\"Background\"]'); return !!f && !!f.offsetWidth; })()");
  const pick = async (id) => {
    await page.ev(`document.querySelector('.style-opt[data-look="${id}"]').click(); true`);
    assert(await until(() => page.ev(`document.documentElement.dataset.style === '${id}'`), 4000), `${id} was not applied`);
    await wait(700);
  };
  assert(await until(() => page.ev(`!!document.querySelector('${strip} .glide')`), 5000), "no strip");
  assert(await page.ev("document.documentElement.dataset.style") === "glass" && await until(() => lensed(".sidebar"), 4000), "glass is not the theme to start with");
  const look = async () => [await css(".sidebar", "background"), await css(".sidebar", "boxShadow"), await css(".panel", "borderRadius"), await css(".chat-composer", "boxShadow"), await css(`${strip} .glide`, "borderRadius"), await css(".statusbar", "border")].join("\n");
  const before = await look();
  await page.ev("void window.atomic.commands.run('settings.open'), true");
  assert(await until(() => page.ev("document.querySelectorAll('.style-opt').length === 5"), 4000), "no theme picker in Appearance");
  assert(await background(), "glass has no Background choice");

  for (const id of ["matte", "terminal", "paper", "brutal"]) {
    await pick(id);
    assert(await filters() === 0 && !(await lensed(".sidebar")), `${id} still has lenses`);
    assert(await page.ev("[...document.querySelectorAll('body *')].every((e) => getComputedStyle(e).backdropFilter === 'none')"), `${id} still blurs what is behind something`);
    assert(await pillOn(), `${id}: the pill is not on the chosen button`);
    assert(!(await background()), `${id} offers a Background, which it does not have`);
  }
  // Reverse video must reverse everything in the row.
  await pick("terminal");
  assert((await css("body", "fontFamily")).includes("monospace"), "terminal is not monospaced");
  await page.ev("void window.atomic.commands.run('bar.open'), true");
  assert(await until(() => page.ev("!!document.querySelector('.bar-list li.sel .icon')"), 4000), "no command bar");
  assert(await page.ev("(() => { const li = document.querySelector('.bar-list li.sel'), c = getComputedStyle(li).color; return [...li.querySelectorAll('.icon, kbd')].every((e) => getComputedStyle(e).color === c); })()"), "terminal: the chosen command is unreadable");
  await page.key("Escape");
  await wait(300);
  await pick("brutal");
  assert(await css(".panel", "borderTopWidth") === "2px", "neo-brutalism has no thick outlines");
  await page.send("Page.reload");
  assert(await until(() => page.ev("document.documentElement.dataset.style === 'brutal' && !!window.atomic?.state.connected"), 8000), "the theme was forgotten on reload");
  assert(await filters() === 0, "lenses were built under neo-brutalism on load");

  // Back to glass, it is exactly what it was.
  await page.ev("void window.atomic.commands.run('settings.open'), true");
  assert(await until(() => page.ev("!!document.querySelector('.style-opt')"), 4000), "Settings did not reopen");
  assert(await until(() => page.ev(`!!document.querySelector('${strip} .glide')`), 5000), "no strip after reloading");
  await pick("glass");
  assert(await until(() => lensed(".sidebar"), 4000) && await until(() => lensed(`${strip} .glide`), 4000), "glass came back without its lenses");
  assert(await look() === before, `glass came back different:\n${await look()}\nwas\n${before}`);
  console.log("ok   Themes: picker, matte, terminal, paper, neo-brutalism, and glass as it was");
});
