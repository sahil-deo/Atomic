import { PORT, assert, until, suite } from "./harness.mjs";
import { stubAccounts } from "./stubs.mjs";

await suite("GitHub", async (page) => {
  await stubAccounts(page);
  // GitHub panel: repo README, Starred repos, Save repos for quick access, Issues & PRs.
  await fetch(`http://127.0.0.1:${PORT}/api/layout/op`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "open", args: { app: "github", where: "right" } }),
  });
  assert(await until(() => page.ev("(document.querySelector('.panel-github')?.textContent || '').includes('No repository selected')"), 5000), "GitHub panel did not start with no repository selected");
  await page.ev("document.querySelector('.panel-github .gh-tabs [data-kind=\"starred\"]').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-github .gh-list')?.textContent || '').includes('vercel/next.js') && (document.querySelector('.panel-github .gh-readme')?.textContent || '').includes('vercel/next.js')"), 4000), "GitHub Starred tab did not render starred repo list and README preview");
  await page.ev("document.querySelector('.panel-github .gh-repo-item').click(); true");
  assert(await until(() => page.ev("(() => { const t = document.querySelector('.panel-github .gh-view .gh-repo-title-wrap')?.getBoundingClientRect(); const a = document.querySelector('.panel-github .gh-view .gh-repo-actions')?.getBoundingClientRect(); return !!t && !!a && (t.right <= a.left + 1 || t.bottom <= a.top + 1); })()"), 4000), "GitHub starred repo preview card overlapped title and actions");
  await page.ev("document.querySelector('.panel-github .gh-view .gh-repo-actions button:nth-child(2)').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-github .gh-tabs [data-kind=\"saved\"]')?.textContent || '') === 'Saved (1)' && !document.querySelector('.panel-github .gh-saved-bar')"), 4000), "Saving starred repo did not update Saved tab without inline quick-access bar");
  // With something already saved, the same button (which passes the repo object) removes it and saves it again.
  for (const n of ["Saved", "Saved (1)"]) {
    await page.ev("document.querySelector('.panel-github .gh-view .gh-repo-actions button:nth-child(2)').click(); true");
    assert(await until(() => page.ev(`document.querySelector('.panel-github .gh-tabs [data-kind="saved"]')?.textContent === '${n}'`), 4000), `Save button did not toggle to ${n}`);
  }
  // Issues are per repository, so open one first.
  await page.ev("document.querySelector('.panel-github .gh-view .gh-repo-actions .primary').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-github .gh-readme')?.textContent || '').includes('vercel/next.js')"), 4000), "Opening a starred repo did not show its README");
  await page.ev("document.querySelector('.panel-github .gh-tabs [data-kind=\"issues\"]').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-github .gh-list')?.textContent || '').includes('Improve README support')"), 4000), "GitHub Issues tab did not load");
  await page.ev("document.querySelector('.panel-github .gh-tabs [data-kind=\"saved\"]').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-github .gh-list')?.textContent || '').includes('vercel/next.js')"), 4000), "Saved tab did not list saved repo");
  await page.ev("document.querySelector('.panel-github .gh-repo-item').click(); true");
  await page.ev("document.querySelector('.panel-github .gh-view .gh-repo-actions .primary').click(); true");
  assert(await until(() => page.ev("(document.querySelector('.panel-github .gh-readme')?.textContent || '').includes('vercel/next.js')"), 4000), "Opening saved repo from Saved tab did not switch to vercel/next.js README");
  // The repository sidebar opens a repository, and steps aside on the tabs that are repository lists.
  assert(await page.ev("(() => { const b = document.querySelector('.panel-github .gh-side-item'); return b?.textContent === 'vercel/next.js' && b.classList.contains('sel') && b.offsetParent !== null; })()"), "repository sidebar did not show the open repository");
  await page.ev("document.querySelector('.panel-github .gh-tabs [data-kind=\"saved\"]').click(); true");
  assert(await page.ev("document.querySelector('.panel-github .gh-side').offsetParent === null"), "repository sidebar stayed on the Saved tab");
  console.log("ok   GitHub README, Starred repos, Saved repos tab, Issues");
});
