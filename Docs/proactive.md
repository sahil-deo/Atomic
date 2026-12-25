# Suggestions (proactiveness)

Atomic can notice what needs you without being asked. Turn it on in the **Suggestions** panel; until then it does nothing.

- **When it looks:** every 5 minutes it checks for new mail, GitHub review requests and issues assigned to you, and meetings
  starting within 45 minutes. It calls a model only when something is new. It also looks over the day each morning
  (08:00 by default), and when you press **Look now**.
- **What it does:** a model reads what is new (it can open mail, pull requests and events with read-only tools) and
  makes suggestions: a title, what you need to know, and often a request Atomic could carry out. It cannot send,
  change or delete anything: core refuses any effect other than reading during a check (`Run.read_only`).
- **Acting on one:** **Do it** starts a normal chat with that request. Content it came from stays untrusted, so
  anything that sends or changes something still shows an approval card. **Snooze**, **Done** and **Not useful** (with an
  optional reason) are remembered and given back to the model next time, with its own notes about you, which you
  can edit in Settings.
- **Interruptions:** low suggestions appear only in Today and the panel; normal ones also go to the bell list. Only urgent
  ones pop up, and plain code limits that by quiet hours, a cap per hour, and never while a chat is running.
- **Cost:** choose the model (a capable cloud model is intended), an optional cheaper model that sorts out what is new
  first, and a cap on model calls a day. The **Looks** tab lists each check with its status and model calls.

This feature is meant for a capable model; it is the one exception to the 4B rule in requirements.md.

The engine is `atomic/proactive.py`; the panel and tools are `atomic/apps/suggestions/`, and the For you card is in
the Today panel.
