"""Pen strokes for the model: an SVG path, or a few points to pass through, becomes the dense points a hand would leave."""
from __future__ import annotations

import math
import re

STEP = 6            # how far apart the points are; close enough that corners stay corners
MAX_STEPS = 300     # for one piece of a stroke
NUMBER = re.compile(r"[\s,]*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")
FLAG = re.compile(r"[\s,]*([01])")          # an arc's flags may be written without a space after them
TAKES = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}

Point = tuple[float, float]


def _groups(cmd: str, text: str) -> list[list[float]]:
    """The numbers after a command letter, in the groups it takes."""
    size, out, at = TAKES[cmd], [], 0
    while text[at:].strip(" ,\t\r\n"):
        group = []
        for i in range(size):
            m = (FLAG if cmd == "A" and i in (3, 4) else NUMBER).match(text, at)
            if not m:
                raise ValueError(f"{cmd} takes {size} numbers")
            group.append(float(m[1]))
            at = m.end()
        if not group:
            raise ValueError(f"{cmd} takes no numbers")
        out.append(group)
    if not out and size:
        raise ValueError(f"{cmd} takes {size} numbers")
    return out or [[]]


def _bezier(p: list[Point]) -> list[Point]:
    """Points along a line, a quadratic or a cubic, without the first."""
    n = max(1, min(MAX_STEPS, math.ceil(sum(math.dist(a, b) for a, b in zip(p, p[1:])) / STEP)))
    last = len(p) - 1
    return [tuple(sum(math.comb(last, k) * (1 - t) ** (last - k) * t ** k * q[axis] for k, q in enumerate(p)) for axis in (0, 1))
            for t in (i / n for i in range(1, n + 1))]


def _arc(a: Point, rx: float, ry: float, turn: float, large: float, sweep: float, b: Point) -> list[Point]:
    """Points along an SVG arc, without the first. The centre comes from the SVG specification, appendix B.2.4."""
    rx, ry = abs(rx), abs(ry)
    if a == b:
        return []
    if not rx or not ry:
        return _bezier([a, b])
    cos, sin = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    dx, dy = (a[0] - b[0]) / 2, (a[1] - b[1]) / 2
    x, y = cos * dx + sin * dy, cos * dy - sin * dx
    grow = math.sqrt(max(1, (x / rx) ** 2 + (y / ry) ** 2))
    rx, ry = rx * grow, ry * grow
    under = (rx * y) ** 2 + (ry * x) ** 2
    k = math.sqrt(max(0, (rx * ry) ** 2 - under) / under) * (-1 if bool(large) == bool(sweep) else 1)
    cx, cy = k * rx * y / ry, -k * ry * x / rx
    start = math.atan2((y - cy) / ry, (x - cx) / rx)
    sweep_by = (math.atan2((-y - cy) / ry, (-x - cx) / rx) - start) % math.tau
    if not sweep:
        sweep_by -= math.tau
    mx, my = cos * cx - sin * cy + (a[0] + b[0]) / 2, sin * cx + cos * cy + (a[1] + b[1]) / 2
    n = max(4, min(MAX_STEPS, math.ceil(abs(sweep_by) * max(rx, ry) / STEP)))
    at = [(rx * math.cos(start + sweep_by * i / n), ry * math.sin(start + sweep_by * i / n)) for i in range(1, n)]
    return [*((mx + cos * u - sin * v, my + sin * u + cos * v) for u, v in at), b]


def trace(path: str) -> list[list[Point]]:
    """The strokes of an SVG path, one for each time the pen is put down. ValueError says what is wrong with it."""
    parts = re.split(r"([MmLlHhVvCcSsQqTtAaZz])", path)
    if parts[0].strip(" ,\t\r\n") or len(parts) < 3 or parts[1] not in "Mm":
        raise ValueError("it must start with M")
    strokes: list[list[Point]] = []
    at: Point = (0, 0)
    ctrl, before = at, ""                       # the last control point, which S and T mirror
    for letter, text in zip(parts[1::2], parts[2::2]):
        cmd = letter.upper()
        for i, n in enumerate(_groups(cmd, text)):
            ox, oy = at if letter.islower() else (0, 0)
            if cmd == "Z":
                strokes[-1] += _bezier([at, strokes[-1][0]])
                at = strokes[-1][0]
            elif cmd == "M" and i == 0:
                at = (n[0] + ox, n[1] + oy)
                strokes.append([at])
            else:
                if before == "Z":               # drawing on after a close starts a new stroke there
                    strokes.append([at])
                if cmd == "A":
                    end = (n[5] + ox, n[6] + oy)
                    strokes[-1] += _arc(at, *n[:5], end)
                else:
                    if cmd == "H":
                        p = [(n[0] + ox, at[1])]
                    elif cmd == "V":
                        p = [(at[0], n[0] + oy)]
                    else:
                        p = [(n[j] + ox, n[j + 1] + oy) for j in range(0, len(n), 2)]
                    if cmd in "ST":
                        p.insert(0, (2 * at[0] - ctrl[0], 2 * at[1] - ctrl[1]) if before in (("C", "S") if cmd == "S" else ("Q", "T")) else at)
                    strokes[-1] += _bezier([at, *p])
                    end = p[-1]
                    ctrl = p[-2] if len(p) > 1 else at
                at = end
            before = cmd
    return [s for s in strokes if len(s) > 1]


def through(points: list) -> list[Point]:
    """A smooth stroke that passes through every point (Catmull-Rom)."""
    if len(points) < 3:
        return [tuple(p) for p in points]
    shut = tuple(points[0]) == tuple(points[-1])
    p = [points[-2] if shut else points[0], *points, points[1] if shut else points[-1]]
    out = [tuple(points[0])]
    for a, b, c, d in zip(p, p[1:], p[2:], p[3:]):
        out += _bezier([tuple(b), (b[0] + (c[0] - a[0]) / 6, b[1] + (c[1] - a[1]) / 6), (c[0] - (d[0] - b[0]) / 6, c[1] - (d[1] - b[1]) / 6), tuple(c)])
    return out
