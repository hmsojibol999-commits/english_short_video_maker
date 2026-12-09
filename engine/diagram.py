"""Animated position / movement pictures for prepositions (no photo needed).

A ball moves relative to a box (or two boxes, a tunnel, a line ...) so the learner SEES the
meaning. `supports(word)` says which words have a picture.
"""
from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw

BALL, BALL_D = "#E4572E", "#A83616"
BOX, BOX_D, FLOOR = "#C98B4E", "#8A5A2B", "#8D96A8"

# box spans x 40..60, y 50..78 on a 100x100 stage. Each entry: (start, end, ball behind the box?)
_STATIC = {
    "in": ((50, 14), (50, 66), False), "inside": ((50, 14), (50, 66), False),
    "on": ((50, 8), (50, 42), False), "under": ((16, 71), (50, 87), False),
    "below": ((50, 70), (50, 90), False), "above": ((50, 40), (50, 20), False),
    "behind": ((90, 62), (60, 48), True), "in front of": ((14, 62), (45, 74), False),
    "next to": ((94, 71), (69, 71), False), "beside": ((6, 71), (31, 71), False),
    "near": ((96, 71), (76, 71), False), "by": ((96, 71), (72, 71), False),
    "at": ((50, 8), (50, 42), False), "outside": ((50, 64), (86, 71), False),
    "between": ((50, 12), (50, 66), False),
}
_MOVING = ("into", "out of", "onto", "off", "over", "through", "across", "to", "towards",
           "from", "past", "around", "up", "down", "along")


def supports(word: str) -> bool:
    w = (word or "").strip().lower()
    return w in _STATIC or w in _MOVING


def _lerp(a, b, q):
    return a[0] + (b[0] - a[0]) * q, a[1] + (b[1] - a[1]) * q


def _path(word: str, q: float):
    """Ball position for a movement preposition at progress q (0..1)."""
    if word == "into":
        return (_lerp((8, 30), (50, 32), q * 2) if q < .5 else _lerp((50, 32), (50, 66), q * 2 - 1))
    if word == "out of":
        return (_lerp((50, 66), (50, 32), q * 2) if q < .5 else _lerp((50, 32), (92, 40), q * 2 - 1))
    if word == "onto":
        x, y = _lerp((8, 70), (50, 42), q)
        return x, y - 26 * math.sin(math.pi * q)
    if word == "off":
        x, y = _lerp((50, 42), (90, 72), q)
        return x, y - 22 * math.sin(math.pi * q)
    if word == "over":
        return 8 + 84 * q, 62 - 46 * math.sin(math.pi * q)
    if word in ("through", "across", "along", "past"):
        y = {"through": 64, "across": 44, "along": 72, "past": 38}[word]
        return 6 + 88 * q, y
    if word in ("to", "towards"):
        return _lerp((6, 71), (31 if word == "to" else 22, 71), q)
    if word == "from":
        return _lerp((69, 71), (95, 71), q)
    if word == "around":
        a = math.pi * 2 * q - math.pi / 2
        return 50 + 30 * math.cos(a), 62 + 24 * math.sin(a)
    if word == "up":
        return _lerp((24, 76), (24, 14), q)
    return _lerp((76, 14), (76, 76), q)          # down


def _ease(q: float) -> float:
    q = min(1.0, max(0.0, q))
    return q * q * (3 - 2 * q)


@lru_cache(maxsize=16)
def _stage(w: int, h: int, bg: str) -> Image.Image:
    return Image.new("RGBA", (w, h), bg)


def draw(word: str, t: float, w: int, h: int, bg: str = "#F4F7FF") -> Image.Image:
    """One frame of the picture, `t` seconds after the lesson item started."""
    word = word.strip().lower()
    ss = 2
    im = _stage(w * ss, h * ss, bg).copy()
    d = ImageDraw.Draw(im)
    u = min(w, h) * ss / 100.0
    ox, oy = (w * ss - 100 * u) / 2, (h * ss - 100 * u) / 2

    def p(x, y):
        return ox + x * u, oy + y * u

    def rect(x0, y0, x1, y1, fill, outline=BOX_D):
        d.rounded_rectangle((*p(x0, y0), *p(x1, y1)), int(2 * u), fill=fill, outline=outline, width=max(2, int(u)))

    d.line([p(-40, 79), p(140, 79)], fill=FLOOR, width=max(3, int(1.4 * u)))
    if word in _STATIC:
        start, end, behind = _STATIC[word]
        q = _ease((t - 0.35) / 0.9)
        x, y = _lerp(start, end, q)
        if q >= 1:
            y += 0.8 * math.sin(t * 3.0)
    else:
        q = ((t - 0.2) % 2.4) / 1.8
        x, y = _path(word, _ease(q))
        behind = word in ("past",)
        for k in range(1, 9):                       # dotted trail
            tx, ty = _path(word, _ease(q) * k / 9)
            r = 1.0 * u
            cx, cy = p(tx, ty)
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill="#9AA6BF")

    def ball():
        r = 8.5 * u
        cx, cy = p(x, y)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=BALL, outline=BALL_D, width=max(2, int(u)))
        d.ellipse((cx - r * .5, cy - r * .55, cx - r * .1, cy - r * .15), fill="#FFD9CC")

    if behind:
        ball()
    hollow = word in ("in", "inside", "into", "out of", "outside")
    if word == "between":
        rect(18, 52, 36, 79, BOX)
        rect(64, 52, 82, 79, BOX)
    elif word == "through":
        d.rounded_rectangle((*p(34, 48), *p(66, 79)), int(14 * u), outline=BOX_D, width=max(4, int(4 * u)))
    elif word == "across":
        rect(22, 53, 78, 79, "#7FB6F5", "#3C78C8")
    elif word == "at":
        d.line([p(50, 52), p(50, 79)], fill=BOX_D, width=int(3 * u))
        rect(38, 50, 62, 56, BOX)
    elif hollow:
        d.rectangle((*p(37, 52), *p(63, 79)), fill="#E8C9A5")
    elif word != "along":
        rect(38, 51, 62, 79, BOX)
    if not behind:
        ball()
    if hollow:                                       # front wall drawn over the ball
        front = Image.new("RGBA", im.size, (0, 0, 0, 0))
        fd = ImageDraw.Draw(front)
        fd.rectangle((*p(37, 62), *p(63, 79)), fill=(201, 139, 78, 205), outline=BOX_D, width=max(2, int(u)))
        fd.line([p(37, 52), p(37, 79)], fill=BOX_D, width=int(2 * u))
        fd.line([p(63, 52), p(63, 79)], fill=BOX_D, width=int(2 * u))
        im.alpha_composite(front)
    return im.resize((w, h), Image.LANCZOS)
