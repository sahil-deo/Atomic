"""Colours. The background is the terminal's own, so Atomic sits in it instead of painting over it; everything else is
mixed from that, the text colour and the owner's accent (the same accent as the web interface)."""
from __future__ import annotations

import colorsys
import os
import re
import select
import sys
from dataclasses import dataclass

from textual.theme import Theme

ACCENTS = {"atomic": "#b85c38", "blue": "#3b668c", "teal": "#2b7a73", "green": "#3d7a4f", "amber": "#a67028", "orange": "#b85c38",
           "red": "#b04646", "pink": "#a64d73", "purple": "#6d598a", "graphite": "#585b63"}   # as in web/js/theme.js
DARK, LIGHT = ("#131211", "#ebe6dd"), ("#fbf9f6", "#24211d")


def _rgb(c: str) -> tuple[int, int, int]:
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def mix(a: str, b: str, t: float) -> str:
    """a, moved t of the way to b."""
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(_rgb(a), _rgb(b)))


def is_dark(c: str) -> bool:
    r, g, b = _rgb(c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 128


def _vivid(pick: str, dark: bool) -> str:
    h, l, s = colorsys.rgb_to_hls(*(x / 255 for x in _rgb(pick)))
    r, g, b = colorsys.hls_to_rgb(h, 0.66 if dark else 0.42, min(s * 1.45, 0.8 if dark else 0.74))
    return "#" + "".join(f"{round(x * 255):02x}" for x in (r, g, b))


@dataclass(frozen=True)
class Ink:
    """The colours widgets draw with."""
    dark: bool
    bg: str
    fg: str
    muted: str
    faint: str
    line: str
    lift: str
    lift2: str
    accent: str
    ok: str
    warn: str
    err: str
    info: str

    @classmethod
    def make(cls, prefs: dict | None = None, terminal: tuple[str, str] | None = None) -> "Ink":
        t = (prefs or {}).get("theme") or {}
        own_dark = is_dark(terminal[0]) if terminal else True
        dark = own_dark if t.get("mode", "auto") == "auto" else t["mode"] == "dark"
        bg, fg = terminal if terminal and dark == own_dark else (DARK if dark else LIGHT)
        if abs(sum(_rgb(bg)) - sum(_rgb(fg))) < 240:      # an answer nobody could read
            bg, fg = DARK if dark else LIGHT
        pick = str(t.get("accent") or "atomic")
        pick = pick if re.fullmatch(r"#[0-9a-f]{6}", pick) else ACCENTS.get(pick, ACCENTS["atomic"])
        accent = fg if t.get("accent_level") == "none" else _vivid(pick, dark)
        ok, warn, err, info = (("#7dbb8c", "#d9ab5f", "#e57f73", "#7fa9d6") if dark else ("#2f7a45", "#96620f", "#b5382c", "#2f649c"))
        return cls(dark, bg, fg, mix(fg, bg, 0.38), mix(fg, bg, 0.62), mix(fg, bg, 0.84), mix(bg, fg, 0.045), mix(bg, fg, 0.12), accent,
                   ok, warn, err, info)

    def theme(self) -> Theme:
        return Theme(name=f"atomic-{abs(hash(self)):x}", primary=self.accent, secondary=self.info, accent=self.accent, foreground=self.fg,
                     background=self.bg, surface=self.lift, panel=self.lift2, success=self.ok, warning=self.warn, error=self.err,
                     dark=self.dark, variables={
                         "muted": self.muted, "faint": self.faint, "line": self.line, "lift": self.lift, "lift2": self.lift2,
                         "scrollbar": self.line, "scrollbar-hover": self.faint, "scrollbar-active": self.accent,
                         "scrollbar-background": self.bg, "scrollbar-background-hover": self.bg, "scrollbar-background-active": self.bg,
                         "scrollbar-corner-color": self.bg, "input-selection-background": mix(self.bg, self.accent, 0.4),
                         "block-cursor-background": self.accent, "block-cursor-foreground": self.bg, "link-color": self.info,
                         "footer-background": self.bg})


def ask_terminal(wait: float = 0.25) -> tuple[str, str] | None:
    """The terminal's own background and text colour, or None if it does not say. Asks with OSC 11 and 10, then for the
    device's attributes, which every terminal answers, so one that ignores the first two is not waited for."""
    if os.name != "posix":
        return None
    import termios
    import tty
    fd = sys.stdin.fileno()
    try:
        before = termios.tcgetattr(fd)
    except termios.error:
        return None
    got = b""
    try:
        tty.setcbreak(fd)
        os.write(sys.stdout.fileno(), b"\x1b]11;?\x1b\\\x1b]10;?\x1b\\\x1b[c")
        while select.select([fd], [], [], wait)[0]:
            got += os.read(fd, 1024)
            if re.search(rb"\x1b\[\?[\d;]*c", got):
                break
    except OSError:
        return None
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, before)
    return parse_colours(got.decode("ascii", "replace"))


def parse_colours(answer: str) -> tuple[str, str] | None:
    found = {}
    for which, *parts in re.findall(r"\](1[01]);rgba?:([0-9a-fA-F]+)/([0-9a-fA-F]+)/([0-9a-fA-F]+)", answer):
        found[which] = "#" + "".join(f"{round(int(p, 16) * 255 / (16 ** len(p) - 1)):02x}" for p in parts)
    return (found["11"], found["10"]) if len(found) == 2 else None
