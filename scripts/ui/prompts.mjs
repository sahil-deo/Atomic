import { assert, until, suite } from "./harness.mjs";

await suite("Saved prompts", async (page) => {
  // Saved prompts bar above chat send message box: save, load into input, edit, persist, and delete.
  assert(await until(() => page.ev("(() => { const pb = document.querySelector('.panel-chat .prompt-bar'); const comp = document.querySelector('.panel-chat .composer'); return !!pb && !!comp && pb.getBoundingClientRect().bottom <= comp.getBoundingClientRect().top + 1; })()"), 4000), "Saved prompt bar is not positioned above composer");
  await page.ev(`(() => {
    const inp = document.querySelector('.panel-chat .chat-input');
    inp.value = 'Check my inbox today and summarize';
    document.querySelector('.panel-chat .prompt-add').click();
  })(); true`);
  assert(await until(() => page.ev("document.querySelector('.prompt-modal-text')?.value === 'Check my inbox today and summarize'"), 4000), "Save prompt modal did not prefill typed message");
  await page.ev(`(() => {
    document.querySelector('.prompt-modal-title').value = 'Inbox Summary';
    document.querySelector('.prompt-modal button[type="submit"]').click();
  })(); true`);
  assert(await until(() => page.ev("(document.querySelector('.panel-chat .prompt-load')?.textContent || '') === 'Inbox Summary'"), 4000), "Saved prompt button did not appear");
  await page.ev("document.querySelector('.panel-chat .chat-input').value = ''; document.querySelector('.panel-chat .prompt-load').click(); true");
  assert(await until(() => page.ev("document.querySelector('.panel-chat .chat-input')?.value === 'Check my inbox today and summarize'"), 4000), "Clicking saved prompt button did not load prompt into message box");
  await page.ev("document.querySelector('.panel-chat .prompt-edit').click(); true");
  assert(await until(() => page.ev("!!document.querySelector('.prompt-modal')"), 4000), "Edit prompt modal did not open");
  await page.ev(`(() => {
    document.querySelector('.prompt-modal-title').value = 'Daily Mail';
    document.querySelector('.prompt-modal-text').value = 'Check mails received today';
    document.querySelector('.prompt-modal button[type="submit"]').click();
  })(); true`);
  assert(await until(() => page.ev("(document.querySelector('.panel-chat .prompt-load')?.textContent || '') === 'Daily Mail'"), 4000), "Edited prompt button label did not update");
  await page.ev("document.querySelector('.panel-chat .prompt-load').click(); true");
  assert(await until(() => page.ev("document.querySelector('.panel-chat .chat-input')?.value === 'Check mails received today'"), 4000), "Updated saved prompt did not load");
  await page.ev("document.querySelector('.panel-chat .prompt-del').click(); true");
  assert(await until(() => page.ev("!document.querySelector('.panel-chat .prompt-chip')"), 4000), "Deleting saved prompt did not remove button");
  await page.ev("document.querySelector('.panel-chat .chat-input').value = ''; true");
  console.log("ok   Chat saved prompts bar (save, load, edit, delete)");
});
