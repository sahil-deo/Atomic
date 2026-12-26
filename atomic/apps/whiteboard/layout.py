"""Where the boxes of a diagram go. Pure functions: sizes and arrows in, positions out."""
from __future__ import annotations

import math

GAP = 48          # between boxes side by side
LAYER = 84        # between one row of boxes and the next
CHAR = 8.4        # about how wide a letter is at the size used in boxes
LINE = 21


def box_size(text: str, kind: str = "rect") -> tuple[int, int]:
    """Room for the words, wrapped at about 22 letters."""
    lines, longest = 0, 0
    for para in (text or " ").split("\n"):
        row = 0
        lines += 1
        for word in para.split() or [""]:
            if row and row + 1 + len(word) > 22:
                lines, row = lines + 1, 0
            row += len(word) + (1 if row else 0)
            longest = max(longest, row)
    w, h = max(120, longest * CHAR + 36), max(60, lines * LINE + 32)
    if kind in ("diamond", "triangle"):      # only their middle holds text
        w, h = w * 1.5, h * 1.6
    elif kind == "ellipse":
        w, h = w * 1.2, h * 1.2
    elif kind == "cylinder":
        h += 22
    return round(w), round(h)


def _layers(ids: list[str], edges: list[tuple[str, str]]) -> tuple[dict[str, int], list[tuple[str, str]]]:
    """The row of each box, and the arrows with loops turned round so all of them go down."""
    out: dict[str, list[str]] = {i: [] for i in ids}
    for a, b in edges:
        out[a].append(b)
    state: dict[str, int] = {}
    back = set()
    for root in ids:
        if root in state:
            continue
        state[root] = 1
        stack = [(root, iter(out[root]))]
        while stack:
            node, nexts = stack[-1]
            for n in nexts:
                if state.get(n) == 1:
                    back.add((node, n))
                elif n not in state:
                    state[n] = 1
                    stack.append((n, iter(out[n])))
                    break
            else:
                state[node] = 2
                stack.pop()
    down = list(dict.fromkeys((b, a) if (a, b) in back else (a, b) for a, b in edges))
    into = {i: 0 for i in ids}
    nexts = {i: [] for i in ids}
    for a, b in down:
        into[b] += 1
        nexts[a].append(b)
    layer = {i: 0 for i in ids}
    ready = [i for i in ids if not into[i]]
    while ready:
        a = ready.pop(0)
        for b in nexts[a]:
            layer[b] = max(layer[b], layer[a] + 1)
            into[b] -= 1
            if not into[b]:
                ready.append(b)
    return layer, down


def _spread(want: list[float], sizes: list[float]) -> list[float]:
    """Centres as near as possible to the wanted ones, in this order, without touching."""
    n = len(want)
    left, right = list(want), list(want)
    for i in range(1, n):
        left[i] = max(want[i], left[i - 1] + (sizes[i - 1] + sizes[i]) / 2 + GAP)
    for i in range(n - 2, -1, -1):
        right[i] = min(want[i], right[i + 1] - (sizes[i + 1] + sizes[i]) / 2 - GAP)
    return [(a + b) / 2 for a, b in zip(left, right)]


def arrange(sizes: dict[str, tuple[float, float]], arrows: list[tuple[str, str, str]], direction: str = "down") -> dict[str, tuple[float, float]]:
    """The top left corner of every box. arrows are (from, to, label); direction is "down" or "right"."""
    across = 0 if direction == "down" else 1       # which of (w, h) lies along a row
    edges = list(dict.fromkeys((a, b) for a, b, _ in arrows if a != b and a in sizes and b in sizes))
    linked = {i for e in edges for i in e}
    ids = [i for i in sizes if i in linked]
    pos: dict[str, tuple[float, float]] = {}
    depth = 0.0
    if ids:
        layer, down = _layers(ids, edges)
        rows: list[list] = [[] for _ in range(max(layer.values()) + 1)]
        for i in ids:
            rows[layer[i]].append(i)
        # An arrow that skips rows gets a narrow stand-in on each, so boxes leave room for it.
        up: dict = {i: [] for i in ids}
        dn: dict = {i: [] for i in ids}
        width = {i: sizes[i][across] for i in ids}
        for a, b in down:
            last = a
            for r in range(layer[a] + 1, layer[b]):
                stand = (a, b, r)
                rows[r].append(stand)
                width[stand], up[stand], dn[stand] = 12, [last], []
                dn[last].append(stand)
                last = stand
            dn[last].append(b)
            up[b].append(last)
        # Order each row by where its neighbours are, down and up a few times, to uncross arrows.
        for turn in range(8):
            seq = range(1, len(rows)) if turn % 2 == 0 else range(len(rows) - 2, -1, -1)
            for r in seq:
                near = up if turn % 2 == 0 else dn
                at = {n: k for k, n in enumerate(rows[r - 1 if turn % 2 == 0 else r + 1])}
                old = {n: k for k, n in enumerate(rows[r])}
                rows[r].sort(key=lambda n: sum(at[x] for x in near[n]) / len(near[n]) if near[n] else old[n])
        centre = {}
        for row in rows:
            for n, x in zip(row, _spread([0.0] * len(row), [width[n] for n in row])):
                centre[n] = x
        for turn in range(12):
            for row in rows if turn % 2 == 0 else reversed(rows):
                want = []
                for n in row:
                    near = (up if turn % 2 == 0 else dn)[n] or up[n] + dn[n]
                    want.append(sum(centre[x] for x in near) / len(near))
                for n, x in zip(row, _spread(want, [width[n] for n in row])):
                    centre[n] = x
        # Between rows: enough for the longest label when the arrows run sideways.
        label = max((len(t) for *_, t in arrows), default=0)
        gap = LAYER if direction == "down" else max(LAYER, min(label, 26) * 7.5 + 50)
        for row in rows:
            deep = max((sizes[n][1 - across] for n in row if n in sizes), default=0)
            for n in row:
                if n in sizes:
                    a, d = centre[n] - sizes[n][across] / 2, depth + (deep - sizes[n][1 - across]) / 2
                    pos[n] = (a, d) if across == 0 else (d, a)
            depth += deep + gap
    # Boxes without arrows: a grid after the rest.
    alone = [i for i in sizes if i not in linked]
    if alone:
        cols = max(1, math.ceil(math.sqrt(len(alone))))
        w, h = max(sizes[i][0] for i in alone) + GAP, max(sizes[i][1] for i in alone) + GAP
        start = min((p[across] for p in pos.values()), default=0)
        for k, i in enumerate(alone):
            c, r = k % cols, k // cols
            x, y = c * w, r * h
            pos[i] = (start + x, depth + y) if across == 0 else (depth + x, start + y)
    left, top = min((p[0] for p in pos.values()), default=0), min((p[1] for p in pos.values()), default=0)
    return {i: (round(x - left), round(y - top)) for i, (x, y) in pos.items()}


def free_spot(size: tuple[float, float], near: tuple[float, float], taken: list[tuple[float, float, float, float]]) -> tuple[int, int]:
    """The top left corner of a free place, as close to the point `near` as there is, rather below or beside it than above.
    taken are (x, y, w, h)."""
    w, h = size
    spots = sorted(((dx * 30, dy * 30) for dx in range(-50, 51) for dy in range(-50, 51)), key=lambda d: d[0] ** 2 + d[1] ** 2 * (1 if d[1] >= 0 else 3))
    for dx, dy in spots:
        x, y = near[0] + dx - w / 2, near[1] + dy - h / 2
        if all(x + w + GAP <= a or a + c + GAP <= x or y + h + GAP <= b or b + d + GAP <= y for a, b, c, d in taken):
            return round(x), round(y)
    return round(near[0] - w / 2), round(max(b + d for _, b, _, d in taken) + GAP)
