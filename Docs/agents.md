# Agents

An agent has one standing task, in your own words, and stays on it. In the [Automations](automations.md) panel press **+ New**, pick
**Agent**, write the task, optionally say when it starts ("every weekday at 10am"), pick the apps it may use, save and turn it on.

Example task:

> Ask me "Schedule today's standup?" If I say yes with a time, schedule a Google Meet then with sam@example.com and
> priya@example.com, post the time in the Slack channel standup, and watch for replies. Tell me if someone cannot make
> it. If everyone cannot, cancel the meet and tell me.

An agent wakes when its schedule fires, you answer or message it, or something new arrives on what it watches. Between
wakes it keeps its notes and a log of what it did, so it survives restarts.

It can ask you a question, notify you, keep notes, and watch a Slack channel or message, a Telegram chat, email, or GitHub issues and
pull requests (checked every 2 minutes, for 12 hours unless it asks for longer).

**Off** means off: nothing starts it, and **Run now** and messages (from chat too) are refused until you turn it on.
Turning it off, or pressing **Stop**, drops what it watches and asks. Its notes and log are kept.

## Steps

Instead of describing a task, press **Build steps** for an agent that does exactly what you list, with no model deciding.
It has a trigger, then steps in order.

- **When:** a new pull request, GitHub issue, email, Slack or Telegram message (as in a [rule](automations.md)), or a new
  file in a folder.
- **Steps:** notify you, run a script, wait for a file, post to Slack, send on Telegram, add to a note.

Every new item at the trigger starts its own run, so three new pull requests are three runs, each at its own step.
The **Runs** tab lists them; a run waiting for a file says so and carries on by itself, also after Atomic restarts.

Example: when a pull request arrives in `me/app`, notify me, run `./review.sh`, wait for `pr-{number}.md` in
`~/reports`, then post to Slack:

```
PR Title:
{title}

PR Report:
{report}
```

- **`{name}` in text** is a field of the item (`{title}`, `{number}`, `{url}`; the editor lists them for each trigger) or
  what an earlier step produced: `{output}` for a script, `{report}` and `{report_file}` for a file. Both names can be
  changed in the step. A name that is not available there is refused when you save.
- **A script** runs in your shell with the same values as environment variables (`$ATOMIC_NUMBER`, `$ATOMIC_TITLE`).
  Nothing is pasted into the command, so what others write in a pull request cannot become code. A non-zero exit ends
  the run as failed. You approve the command by writing it here; it then runs without asking.
- **Waiting for a file** looks in the folder every minute. Only a file written after the run began counts, and only
  once it has stopped changing. Put the item in the name (`pr-{number}.md`) so each run gets its own report. It gives up
  after the hours you set (24 by default), and the run fails.
- **Posting** shows an approval card each time unless you tick *without asking*, as for any agent.

GitHub, mail and chats are checked every 5 minutes, a folder every minute. What is already there when you turn it on is
ignored. **Run now** looks straight away. **Off** ends every run in progress. A flow takes no messages and uses no model.
Steps are written in the panel; the chat can add only the free-form kind.

## On a schedule

A prompt that should run on a schedule is an agent too. With **Notify me with the result when it runs** ticked, you
get its answer after each scheduled run. Scheduled tasks and scheduled automations from earlier versions are converted
to agents when Atomic starts, with their past results.

## Chat and runs

Each agent has its own chat: what you told it, what it asked and said, the tools it used (open one to see what it sent
and got back) and approval cards. **Runs** lists each time it woke, why, how it ended and its output; the last 100 are
kept. The task, notes, editing, turning off and deleting are in the **⋯** menu.

## Approvals

Sending, deleting and other changes show an approval card in the agent's chat. Under **Allow without asking** you can
let one agent use chosen tools without a card. That also applies after it has read messages written by others, so a
message could talk the model into misusing an allowed tool: allow only what you would accept it doing on its own.

## Limits

- A task can be up to 16,000 characters. A very long one can crowd out tools on a model with a small context.
- Atomic must be running. A question left unanswered is dropped at the next scheduled start.
- The model decides the steps. A multi-step task needs a capable model; choose one per agent.

The engine is `atomic/agents.py`, and `atomic/flows.py` for steps; its tools are `atomic/apps/agents/`, its views
`atomic/web/js/auto/agents.js` and `flow-editor.js`.
