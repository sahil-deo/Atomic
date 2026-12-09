import { PORT, assert, until, suite } from "./harness.mjs";
import { stubAccounts } from "./stubs.mjs";

await suite("GitHub", async (page) => {
  await stubAccounts(page);
  // GitHub panel: list of every repo; open one for README, Issues and PRs; back to the list.
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "github", where: "right" } }),
  });
  const text = (sel) => `(document.querySelector('.panel-github ${sel}')?.textContent || '')`;
  assert(await until(() => page.ev(`${text('.gh-list')}.includes('vercel/next.js') && ${text('.gh-list')}.includes('owner/atomic')`), 5000), "GitHub did not list every repository");
  assert(await page.ev("!document.querySelector('.panel-github .gh-side')"), "GitHub still has a repository sidebar");
  await page.ev("[...document.querySelectorAll('.panel-github .gh-repo-item')].find((li) => li.textContent.includes('vercel/next.js')).click(); true");
  assert(await until(() => page.ev(`${text('.gh-readme')}.includes('vercel/next.js') && document.querySelector('.panel-github .mail-main').classList.contains('has-detail')`), 4000), "Opening a repository did not show its README");
  assert(await until(() => page.ev("(() => { const t = document.querySelector('.panel-github .gh-view .gh-repo-title-wrap')?.getBoundingClientRect(); const a = document.querySelector('.panel-github .gh-view .gh-repo-actions')?.getBoundingClientRect(); return !!t && !!a && (t.right <= a.left + 1 || t.bottom <= a.top + 1); })()"), 4000), "GitHub repo card overlapped title and actions");
  const saveLabel = () => page.ev("document.querySelector('.panel-github .gh-repo-actions button').textContent");
  await page.ev("document.querySelector('.panel-github .gh-repo-actions button').click(); true");
  assert(await until(async () => (await saveLabel()) === '★ Saved', 4000), "Save did not mark the repository saved");
  await page.ev("document.querySelector('.panel-github .gh-repo-actions button').click(); true");
  assert(await until(async () => (await saveLabel()) === '☆ Save', 4000), "Save did not toggle back");
  await page.ev("document.querySelector('.panel-github .gh-tabs [data-kind=\"issues\"]').click(); true");
  assert(await until(() => page.ev(`${text('.gh-content')}.includes('Improve README support')`), 4000), "GitHub Issues did not load");
  await page.ev("document.querySelector('.panel-github .gh-row').click(); true");
  assert(await until(() => page.ev(`${text('.gh-content')}.includes('←')`), 4000), "Opening an issue did not show its detail");
  await page.ev("[...document.querySelectorAll('.panel-github .gh-content button')].find((b) => b.textContent === '←').click(); true");
  assert(await until(() => page.ev(`${text('.gh-content')}.includes('Improve README support')`), 4000), "Back from an issue did not return to the issue list");
  await page.ev("document.querySelector('.panel-github .gh-repo-head .pane-back-btn').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-github .mail-main').classList.contains('has-detail') && !!document.querySelector('.panel-github .gh-repo-item')"), 4000), "Back did not return to the repository list");
  console.log("ok   GitHub repository list, README, Issues, back");
});
