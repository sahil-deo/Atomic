# Automations

![The automations list with a rule for new email open](images/automations.webp)

The Automations panel lists everything Atomic does by itself, in three kinds:

- **Rule:** when something new arrives, do one thing (below).
- **[Agent](agents.md):** a task in plain words that it stays on.
- **Script:** a shell command on a schedule. Creating or changing one asks you to approve the exact command.

All three have **Turn on** / **Turn off**, **Run now** (only while on), **Edit** and **Delete**. Filter the list by
kind, or press **History** for the recent runs of everything.

In chat, one tool (`automations_create_automation`) adds any of the three, from what you ask for.

## Rules

A rule answers these questions.

- **When:** a new GitHub issue or pull request, email, Slack or Telegram message. For anything on a schedule, use an
  agent or a script.
- **Only if** (optional): a condition such as "it is assigned to me". The model answers yes or no; the run history
  shows why. It is judged once, when the item first appears.
- **Ask the model** (optional): plain words, such as "summarize it and rate its importance". The model gets the whole
  item and has no tools.
- **Then:** notify you, post to Slack, send on Telegram, or add to a note. A Slack or
  Telegram message shows an approval card in the panel every time.

What is delivered is the item in one line, followed by the model's answer.

Email watches your main (first) Google account, one you pick, or all of them.

For Telegram, messages you wrote yourself are ignored, except in Saved Messages.

New items are checked every 5 minutes while Atomic runs; ones already there are ignored. **Run now** checks straight
away. **Test** tries the latest item and delivers nothing. A rule is off until you turn it on.

The engine is `atomic/automations.py`; the panel and tools are `atomic/apps/automations/`, the
three views `atomic/web/js/auto/`.
