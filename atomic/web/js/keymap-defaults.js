// Default key bindings. "leader" starts a short sequence: leader then the listed keys.

export const LEADER = "ctrl+space";

export const KEYS = {
  "mod+k": "bar.open",
  "shift+?": "help.shortcuts",
  "mod+shift+p": "bar.open",
  "mod+enter": "approval.approve",
  "mod+backspace": "approval.deny",
  "mod+z": "edit.undo",
  "escape": "chat.stop",
  "mod+shift+o": "chat.new",
  "mod+\\": "panel.maximize",
  "mod+b": "sidebar.toggle",
  "mod+j": "voice.toggle",
};

export const LEADER_KEYS = {
  "n": "chat.new",
  "c": "chat.focus",
  "v": "voice.toggle",
  "p": "project.switch",
  "l s": "layout.save",
  "l o": "layout.open",
  "w c": "panel.close",
  "w r": "panel.reopen",
  "w m": "panel.maximize",
  "t": "theme.toggle",
  "s": "settings.open",
  "o": "panel.open",
};
