"""The presenter character: an original, hand-drawn (code-drawn) young teacher.

It stands in the lower-left corner, breathes, blinks, moves its mouth with the real voice
and changes pose and face with the lesson (wave, point, think, cheer, explain, warn).
Pure functions only, so every render worker draws identical frames.
"""
from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw

from .fonts import get_font

W, H = 260, 320            # sprite size in video pixels
SS = 3                     # supersampling for smooth edges

SKIN, SKIN_D = "#F2C29B", "#DDA37C"
HAIR = "#2E2420"
LINE = "#1F2433"
PANTS, SHOE = "#2F3B57", "#1B2033"

# pose -> ((left elbow, left hand), (right elbow, right hand))
POSES = {
    "idle":    (((62, 224), (60, 252)), ((198, 224), (200, 252))),
    "wave":    (((62, 224), (60, 252)), ((220, 178), (226, 120))),
    "point":   (((62, 224), (66, 250)), ((212, 182), (244, 142))),
    "think":   (((70, 222), (132, 232)), ((202, 214), (156, 164))),
    "cheer":   (((36, 160), (30, 104)), ((224, 160), (230, 104))),
    "explain": (((44, 212), (24, 182)), ((216, 212), (236, 182))),
    "warn":    (((62, 224), (60, 252)), ((214, 190), (210, 132))),
}
FACE = {"idle": "happy", "wave": "happy", "point": "happy", "think": "hmm",
        "cheer": "wow", "explain": "happy", "warn": "alert"}


def _s(*v):
    return [int(x * SS) for x in v]


def _limb(d, pts, colour, width):
    flat = [(x * SS, y * SS) for x, y in pts]
    d.line(flat, fill=colour, width=width * SS, joint="curve")
    r = width / 2
    for x, y in (pts[0], pts[-1]):
        d.ellipse(_s(x - r, y - r, x + r, y + r), fill=colour)


@lru_cache(maxsize=160)
def sprite(shirt: str, pose: str, mouth: int, blink: bool, wave_step: int = 0) -> Image.Image:
    """mouth: 0 closed, 1 half open, 2 open. Returns an RGBA sprite (do not modify it)."""
    im = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    face = FACE.get(pose, "happy")
    (le, lh), (re_, rh) = POSES.get(pose, POSES["idle"])
    if pose == "wave":
        rh = (rh[0] + (-14, 0, 14, 0)[wave_step % 4], rh[1])
    # ground shadow, legs, shoes
    d.ellipse(_s(62, 298, 198, 316), fill=(0, 0, 0, 38))
    for x in (108, 152):
        _limb(d, [(x, 250), (x, 296)], PANTS, 26)
        d.rounded_rectangle(_s(x - 20, 290, x + 20, 309), 9 * SS, fill=SHOE)
    # arms behind the body
    for elbow, hand, sx in ((le, lh, 90), (re_, rh, 170)):
        _limb(d, [(sx, 188), elbow, hand], shirt, 24)
        d.ellipse(_s(hand[0] - 14, hand[1] - 14, hand[0] + 14, hand[1] + 14), fill=SKIN, outline=SKIN_D, width=2 * SS)
    if pose in ("point", "warn"):
        _limb(d, [rh, (rh[0] + (8 if pose == "point" else 0), rh[1] - 24)], SKIN, 11)
    # body
    d.rounded_rectangle(_s(80, 162, 180, 262), 36 * SS, fill=shirt)
    d.polygon(_s(110, 163, 130, 190, 150, 163), fill="#FFFFFF")
    d.ellipse(_s(125, 205, 135, 215), fill="#FFFFFF")
    d.ellipse(_s(125, 228, 135, 238), fill="#FFFFFF")
    # neck, ears, head
    d.rectangle(_s(118, 145, 142, 170), fill=SKIN_D)
    for x in (66, 194):
        d.ellipse(_s(x - 11, 88, x + 11, 116), fill=SKIN)
    d.ellipse(_s(66, 36, 194, 162), fill=SKIN)
    # hair
    d.chord(_s(62, 26, 198, 150), 180, 360, fill=HAIR)
    d.polygon(_s(63, 88, 70, 62, 128, 54, 92, 86, 72, 108), fill=HAIR)
    d.polygon(_s(197, 88, 190, 60, 118, 52, 170, 80, 190, 106), fill=HAIR)
    d.ellipse(_s(118, 14, 168, 52), fill=HAIR)
    # eyes
    ey = 100
    for x in (105, 155):
        if blink:
            d.arc(_s(x - 10, ey - 6, x + 10, ey + 8), 10, 170, fill=LINE, width=4 * SS)
        elif face == "wow":
            d.arc(_s(x - 11, ey - 6, x + 11, ey + 12), 190, 350, fill=LINE, width=5 * SS)
        else:
            dx, dy = (4, -4) if face == "hmm" else (0, 0)
            d.ellipse(_s(x - 8 + dx, ey - 10 + dy, x + 8 + dx, ey + 10 + dy), fill=LINE)
            d.ellipse(_s(x - 2 + dx, ey - 7 + dy, x + 4 + dx, ey - 1 + dy), fill="#FFFFFF")
    # glasses
    for x in (105, 155):
        d.ellipse(_s(x - 21, ey - 20, x + 21, ey + 20), outline=LINE, width=3 * SS)
    d.line(_s(126, ey - 3, 134, ey - 3), fill=LINE, width=3 * SS)
    # eyebrows
    lift = {"wow": -5, "alert": -3, "hmm": 0}.get(face, 0)
    tilt = 6 if face == "alert" else 0
    d.line(_s(91, 74 + lift + tilt, 117, 74 + lift), fill=HAIR, width=5 * SS)
    d.line(_s(143, 74 + lift - (6 if face == "hmm" else 0), 169, 74 + lift + tilt), fill=HAIR, width=5 * SS)
    # nose, cheeks, mouth
    d.arc(_s(124, 104, 138, 124), 20, 120, fill=SKIN_D, width=3 * SS)
    for x in (88, 172):
        d.ellipse(_s(x - 11, 120, x + 11, 133), fill=(240, 128, 128, 90))
    if mouth >= 1:
        h = 9 if mouth == 1 else 19
        d.ellipse(_s(116, 134 - h * 0.3, 144, 134 + h * 0.9), fill="#7A2E2E")
        if mouth == 2:
            d.chord(_s(120, 139, 140, 151), 0, 180, fill="#E8737A")
    elif face == "wow":
        d.chord(_s(112, 118, 148, 150), 0, 180, fill="#7A2E2E")
    elif face == "hmm":
        d.line(_s(120, 138, 142, 133), fill=LINE, width=4 * SS)
    else:
        d.arc(_s(112, 112, 148, 142), 35, 145, fill=LINE, width=5 * SS)
    return im.resize((W, H), Image.LANCZOS)


@lru_cache(maxsize=32)
def badge(kind: str, size: int = 92) -> Image.Image:
    """Drawn reaction icon (no emoji font needed): idea, question, check, warn, star, chat, book."""
    colours = {"idea": "#F6B100", "question": "#6C4CF1", "check": "#1B7F45",
               "warn": "#E4572E", "star": "#F6B100", "chat": "#1457C0", "book": "#0E8C86"}
    c = size * SS
    im = Image.new("RGBA", (c, c), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((0, 0, c - 1, c - 1), fill="#FFFFFF")
    d.ellipse((c * .07, c * .07, c * .93, c * .93), fill=colours.get(kind, "#1457C0"))

    def p(*v):
        return [x * c for x in v]
    white, w = "#FFFFFF", max(1, int(c * .08))
    if kind == "idea":
        d.ellipse(p(.32, .22, .68, .58), fill=white)
        d.rectangle(p(.41, .54, .59, .66), fill=white)
        d.line(p(.41, .73, .59, .73), fill=white, width=w // 2)
    elif kind in ("question", "warn"):
        d.text((c / 2, c / 2), "?" if kind == "question" else "!", font=get_font("bold", int(c * .56)),
               fill=white, anchor="mm")
    elif kind == "check":
        d.line(p(.28, .52, .44, .68, .74, .34), fill=white, width=w, joint="curve")
    elif kind == "star":
        pts = []
        for i in range(10):
            r = .32 if i % 2 == 0 else .14
            a = math.pi * i / 5 - math.pi / 2
            pts.append((c * (.5 + r * math.cos(a)), c * (.52 + r * math.sin(a))))
        d.polygon(pts, fill=white)
    elif kind == "chat":
        d.rounded_rectangle(p(.24, .28, .76, .64), c * .1, fill=white)
        d.polygon(p(.34, .62, .34, .78, .5, .62), fill=white)
    else:                                       # book
        d.polygon(p(.22, .30, .48, .38, .48, .72, .22, .64), fill=white)
        d.polygon(p(.78, .30, .52, .38, .52, .72, .78, .64), fill=white)
    return im.resize((size, size), Image.LANCZOS)


def blinking(t: float) -> bool:
    return (t % 3.4) < 0.13 or 1.7 < (t % 7.9) < 1.82


def mouth_level(envelope, fps: int, t: float) -> int:
    """envelope: per-frame voice loudness 0..1."""
    if not envelope:
        return 0
    v = envelope[min(len(envelope) - 1, max(0, int(t * fps)))]
    return 2 if v > 0.45 else 1 if v > 0.12 else 0
