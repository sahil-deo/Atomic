// The steps of an agent that follows them: what starts it, then each step in order. The engine is atomic/flows.py, which
// checks everything on save; the lists here only offer the choices.

const WHEN = [["github_pr", "A new pull request"], ["github_issue", "A new GitHub issue"], ["email", "A new email"], ["slack_message", "A new Slack message"],
  ["telegram_message", "A new Telegram message"], ["file", "A new file in a folder"]];
const STEP = [["notify", "Notify me"], ["script", "Run a script"], ["wait_file", "Wait for a file"], ["slack", "Post to Slack"], ["telegram", "Send on Telegram"], ["note", "Add to a note"]];
const VARS = {
  github_pr: ["number", "title", "author", "branch", "repo", "url"],
  github_issue: ["number", "title", "author", "state", "labels", "repo", "url"],
  email: ["subject", "from", "date", "id", "account"],
  slack_message: ["from", "text", "ts", "channel"],
  telegram_message: ["from", "text", "id", "channel"],
  file: ["file", "name", "folder", "content"],
};
const NEW = {
  notify: { text: "" }, script: { command: "", timeout: 10, as: "" }, wait_file: { folder: "", match: "*", hours: 24, as: "" },
  slack: { channel: "", text: "" }, telegram: { channel: "", text: "" }, note: { page: "", text: "" },
};
const SENDS = [["slack", "slack_send_message", "Post to Slack without asking each time"], ["telegram", "telegram_send_message", "Send on Telegram without asking each time"]];

export const newFlow = () => ({ when: { type: "github_pr", repo: "" }, steps: [{ type: "notify", ...NEW.notify }] });

/** The steps as lines, for reading what an agent will do. */
export function describeSteps(flow) {
  const line = (s) => ({
    notify: `Notify me: ${s.text}`, script: `Run: ${s.command}`,
    wait_file: `Wait up to ${s.hours} h for ${s.match} in ${s.folder}, as {${s.as}}`,
    slack: `Post to Slack ${s.channel}: ${s.text}`, telegram: `Send to ${s.channel} on Telegram: ${s.text}`, note: `Add to ${s.page}: ${s.text}`,
  })[s.type];
  return flow.steps.map((s, i) => `${i + 1}. ${line(s)}`).join("\n");
}

/** The form for edit.flow. `fields` is made once with pickers(); redraw() draws the form again. */
export function flowEditor(base, fields, edit, redraw) {
  const { h } = base;
  const { input, row, dropdown, pick, accountRow } = fields;
  const { flow } = edit;
  const { when } = flow;
  const button = (label, title, onclick) => h("button", { type: "button", class: "flow-icon", title, "aria-label": title, onclick }, label);

  // What {name} can be at step i: the item, and what the steps before it produced.
  const made = (s) => (s.type === "script" ? [s.as || "output"] : s.type === "wait_file" ? [s.as || "report", `${s.as || "report"}_file`] : []);
  const names = (i) => [...VARS[when.type], ...flow.steps.slice(0, i).flatMap(made)].map((n) => `{${n}}`).join(" ");

  const message = (s, i) => row("Text", h("div", {},
    h("textarea", { rows: 4, "aria-label": "Text", oninput: (e) => { s.text = e.target.value; } }, s.text),
    h("div", { class: "meta" }, `You can use ${names(i)}`)));

  function stepFields(s, i) {
    if (s.type === "script") {
      return [
        row("Command", h("textarea", { rows: 2, "aria-label": "Command", placeholder: "./review.sh", oninput: (e) => { s.command = e.target.value; } }, s.command)),
        h("div", { class: "meta" }, `It runs in your shell, and gets ${names(i)} as environment variables, such as $ATOMIC_NUMBER. Nothing is pasted into the command.`),
        row("Stops after (minutes)", input(s, "timeout", { type: "number", min: "0.5", step: "any", "aria-label": "Minutes" })),
        row("Its output is called", input(s, "as", { placeholder: "output", "aria-label": "Output name" })),
      ];
    }
    if (s.type === "wait_file") {
      return [
        row("Folder", input(s, "folder", { placeholder: "~/reports", "aria-label": "Folder" })),
        row("File name", h("div", {}, input(s, "match", { placeholder: "pr-{number}.md", "aria-label": "File name" }),
          h("div", { class: "meta" }, `Only a file written after this run began counts. You can use ${names(i)}`))),
        row("Waits up to (hours)", input(s, "hours", { type: "number", min: "0.1", step: "any", "aria-label": "Hours" })),
        row("Its contents are called", input(s, "as", { placeholder: "report", "aria-label": "Contents name" })),
      ];
    }
    const where = { slack: pick("Post to", "channel", s, "channel", "Choose a channel"), telegram: pick("Send to", "tgsend", s, "channel", "Choose a chat"),
      note: pick("Note", "page", s, "page", "Choose a note") }[s.type];
    return [where, message(s, i)];
  }

  const move = (i, by) => {
    const to = i + by;
    if (to < 0 || to >= flow.steps.length) return;
    [flow.steps[i], flow.steps[to]] = [flow.steps[to], flow.steps[i]];
    redraw();
  };

  const stepEl = (s, i) => h("div", { class: "flow-step" },
    h("div", { class: "row flow-step-head" },
      h("span", { class: "meta" }, `${i + 1}.`),
      dropdown("Step", STEP, s.type, (v) => { flow.steps[i] = { type: v, ...NEW[v] }; redraw(); }),
      h("span", { class: "grow" }),
      button("↑", "Move up", () => move(i, -1)), button("↓", "Move down", () => move(i, 1)),
      button("×", "Remove this step", () => { flow.steps.splice(i, 1); redraw(); })),
    ...(s.type === "notify" ? [message(s, i)] : stepFields(s, i)));

  const sends = SENDS.filter(([type]) => flow.steps.some((s) => s.type === type));
  return h("div", { class: "flow-form" },
    row("When", dropdown("When", WHEN, when.type, (v) => { flow.when = { type: v }; redraw(); })),
    when.type.startsWith("github") ? pick("Repository", "repo", when, "repo", "Choose a repository") : null,
    when.type === "email" ? accountRow(when) : null,
    when.type === "email" ? row("From (optional)", input(when, "from", { placeholder: "anyone" })) : null,
    when.type === "slack_message" ? pick("Channel", "channel", when, "channel", "Choose a channel") : null,
    when.type === "telegram_message" ? pick("Chat", "tgchat", when, "channel", "Choose a chat") : null,
    when.type === "file" ? row("Folder", input(when, "folder", { placeholder: "~/inbox", "aria-label": "Folder" })) : null,
    when.type === "file" ? row("File name", input(when, "match", { placeholder: "*.md", "aria-label": "File name" })) : null,
    h("h4", {}, "Then, in order"),
    ...flow.steps.map(stepEl),
    dropdown("Add a step", [["", "Add a step…"], ...STEP], "", (v) => { if (v) { flow.steps.push({ type: v, ...NEW[v] }); redraw(); } }),
    sends.length ? h("div", { class: "agent-checks" },
      ...sends.map(([, tool, label]) => h("label", { class: "agent-check" },
        h("input", { type: "checkbox", checked: edit.allow.includes(tool), onchange: (e) => {
          edit.allow = e.target.checked ? [...edit.allow, tool] : edit.allow.filter((x) => x !== tool);
        } }), label)),
      h("div", { class: "meta" }, "Otherwise each message waits for your approval card.")) : null);
}
