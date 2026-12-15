import { assert, until, suite, PORT } from "./harness.mjs";

const call = (tool, args = {}) => fetch(`http://127.0.0.1:${PORT}/api/apps/reminders/call/${tool}`, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ args }),
}).then((r) => r.json());
const idle = (page) => until(() => page.ev("!document.querySelector('.composer.busy')"), 8000);

await suite("Views, forms and reply choices", async (page) => {
  await call("add_todo", { text: "buy milk" });

  // A list from an app's render= has buttons that run the app's tool without the model.
  await page.ev("window.atomic.emit('ask', 'list my to-dos'); true");
  assert(await until(() => page.ev("[...document.querySelectorAll('.msg.assistant .view-item')].some((li) => li.textContent.includes('buy milk'))"), 8000), "to-do list view did not appear");
  assert(await idle(page), "run did not finish");
  await page.ev("[...document.querySelectorAll('.msg.assistant .view-item')].find((li) => li.textContent.includes('buy milk')).querySelector('.view-action').click(); true");
  assert(await page.ev("document.querySelectorAll('.view-item').length === 1"), "the list showed twice");
  assert(await until(() => page.ev("!!document.querySelector('.view-item.acted')"), 5000), "Done button did not mark the item");
  assert((await call("list_todos")).result.length === 0, "the to-do was not completed");
  await page.ev("window.atomic.emit('conversation-changed', window.atomic.state.conversation); true");
  assert(await until(() => page.ev("!!document.querySelector('.view-item.acted .view-done')"), 5000), "a pressed button showed again after reloading");
  assert(await page.ev("!document.querySelector('.view-item').textContent.includes('null')"), "an empty detail showed as null");
  console.log("ok   View buttons run the app tool");

  // A call missing a required argument ends in a form; sending it runs the tool.
  await page.ev("window.atomic.emit('ask', 'remind me at 5pm'); true");
  assert(await until(() => page.ev("!!document.querySelector('.view-form:not(.acted)')"), 8000), "form did not appear");
  assert(await idle(page), "run did not finish");
  await page.ev(`(() => { const f = document.querySelector('.view-form:not(.acted)');
    const text = [...f.querySelectorAll('.form-field')].find((x) => x.textContent.startsWith('Text')).querySelector('input');
    text.value = 'call the dentist'; f.requestSubmit(); return true; })()`);
  assert(await until(() => page.ev("!!document.querySelector('.view-form.acted')"), 5000), "form did not finish");
  const open = (await call("list_todos")).result;
  assert(open.length === 1 && open[0].text === "call the dentist" && open[0].when, "the form did not add the to-do with its time");
  console.log("ok   Forms fill in missing details");

  // A question ending in a short list offers the items as replies.
  await page.ev("window.atomic.emit('ask', 'text sam'); true");
  assert(await until(() => page.ev("document.querySelectorAll('.choices .choice').length === 2"), 8000), "reply choices did not appear");
  assert(await page.ev("document.querySelectorAll('.choices .choice')[1].textContent === 'Sam Ortiz'"), "markdown was not stripped from a choice");
  await page.ev("document.querySelector('.choices .choice').click(); true");
  assert(await until(() => page.ev("[...document.querySelectorAll('.msg.user .bubble')].some((b) => b.textContent === 'Sam Lee')"), 5000), "choice was not sent");
  console.log("ok   Reply choices");
});
