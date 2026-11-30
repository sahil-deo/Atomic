// Everything the interface can do is a command with a group.verb id. Keys, the command bar, pins and the agent run them by id.

const COMMANDS = new Map();

/** register({id, title, run, when?, icon?}) */
export function register(cmd) {
  COMMANDS.set(cmd.id, cmd);
}

export function list() {
  return [...COMMANDS.values()].filter((c) => !c.hidden);
}

export function get(id) {
  return COMMANDS.get(id);
}

export async function run(id, args) {
  const c = COMMANDS.get(id);
  if (!c) throw new Error(`There is no command ${id}.`);
  return c.run(args);
}

export function ids() {
  return [...COMMANDS.keys()];
}
