"""Drawing effects for the short learning modes: moving background, subtitle pills,
confetti, drawn keyword card and word-by-word text. Everything is a pure function of its
arguments, so frames are identical whichever worker renders them."""
from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw, ImageFilter

from . import config as C
from . import draw as D
from .fonts import get_font

VERB_COLOUR, PARTICLE_COLOUR = "#1457C0", "#C2410C"
HL_COLOURS = {"verb": VERB_COLOUR, "particle": PARTICLE_COLOUR}
SUB_BOTTOM = 1532                 # above the platform captions / buttons (safe zone ends at 1540)
SUB_MAX_W = 800
SUB_TOP_LIMIT = 1400              # lesson content stays above this when a video has subtitles
SUB_FADE = 0.12


def ease_out(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1.0 - (1.0 - x) ** 3


def ease_back(x: float) -> float:
    """Overshoots slightly, then settles: the 'pop' feel of professional motion graphics."""
    x = min(1.0, max(0.0, x))
    c1 = 1.9
    return 1 + (c1 + 1) * (x - 1) ** 3 + c1 * (x - 1) ** 2


def faded(patch: Image.Image, alpha: float) -> Image.Image:
    if alpha >= 0.999:
        return patch
    out = patch.copy()
    out.putalpha(patch.getchannel("A").point(lambda v: int(v * max(0.0, alpha))))
    return out


# ------------------------------------------------------------------ text
def draw_words(d, x: float, y: float, line: str, font, fill, budget: float,
               hl: dict | None = None, sweep: float = 1.0) -> float:
    """Draw the first `budget` words of a line (the last one fading in is skipped for
    speed). Highlighted words are coloured and underlined by a sweep. Returns the budget
    left for the next line."""
    pos = 0
    for word in line.split(" "):
        if budget <= 0:
            break
        start = line.index(word, pos)
        pos = start + len(word)
        wx = x + font.getlength(line[:start])
        kind = (hl or {}).get(word.strip(".,!?'\"").lower())
        d.text((wx, y), word, font=font, fill=HL_COLOURS.get(kind, fill), anchor="la")
        if kind and sweep > 0:
            yy = y + font.size * 1.12
            d.line([(wx, yy), (wx + font.getlength(word.rstrip(".,!?")) * ease_out(sweep), yy)],
                   fill=HL_COLOURS[kind], width=max(3, font.size // 12))
        budget -= 1
    return budget


def cross_mark(d, cx: float, cy: float, r: float, colour: str, p: float) -> None:
    if p <= 0:
        return
    r *= ease_out(p)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=colour)
    u, w = r * 0.42, max(3, int(r * 0.22))
    d.line([(cx - u, cy - u), (cx + u, cy + u)], fill="#FFFFFF", width=w)
    d.line([(cx - u, cy + u), (cx + u, cy - u)], fill="#FFFFFF", width=w)


def check_mark(d, cx: float, cy: float, r: float, colour: str, p: float) -> None:
    if p <= 0:
        return
    r *= ease_out(p)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=colour)
    d.line([(cx - r * .5, cy), (cx - r * .12, cy + r * .38), (cx + r * .52, cy - r * .36)],
           fill="#FFFFFF", width=max(3, int(r * 0.24)), joint="curve")


# ------------------------------------------------------------------ background
class Background:
    """Soft drifting circles over the theme gradient."""

    def __init__(self, theme: dict, base: Image.Image):
        self.base = base
        self.shapes = []
        rng = random.Random(theme["name"])
        colours = [theme["accent"], theme["ring_a"], theme["ring_b"], theme["title_fill"]]
        for k in range(6):
            r = rng.randint(110, 230)
            sp = Image.new("RGBA", (r * 2 + 60, r * 2 + 60), (0, 0, 0, 0))
            ImageDraw.Draw(sp).ellipse((30, 30, 30 + 2 * r, 30 + 2 * r), fill=D.rgba(colours[k % 4], 34))
            self.shapes.append((sp.filter(ImageFilter.GaussianBlur(14)),
                                rng.randint(-120, C.W - 120), 120 + k * 300,
                                rng.uniform(0, 6.28), rng.uniform(0.25, 0.55)))

    def frame(self, t: float) -> Image.Image:
        f = self.base.copy()
        for sp, x, y, phase, speed in self.shapes:
            fx = x + 60 * math.sin(phase + t * speed)
            fy = y + 45 * math.cos(phase + t * speed * 0.8)
            xx, yy = math.floor(fx), math.floor(fy)
            a, b = fx - xx, fy - yy          # sub-pixel shift: slow drifts glide instead of stepping
            moved = sp.transform(sp.size, Image.AFFINE, (1, 0, -a, 0, 1, -b), Image.BILINEAR)
            f.paste(moved, (xx, yy), moved)
        return f


# ------------------------------------------------------------------ subtitles
def _wrap_sub(text: str, font) -> list:
    return D._wrap_pixels(text, font, SUB_MAX_W - 56)


def subtitle_pages(text: str) -> list:
    """Auto-fit: at most 2 lines per page; very long text continues on a further page.
    Returns [(font size, [lines]), ...]."""
    text = " ".join(text.split())
    for size in (44, 40, 36, 32):
        lines = _wrap_sub(text, get_font("bold", size))
        if len(lines) <= 2:
            return [(size, lines)]
    lines = _wrap_sub(text, get_font("bold", 36))
    return [(36, lines[i:i + 2]) for i in range(0, len(lines), 2)]


def subtitle_pill(size: int, lines: list) -> Image.Image:
    font = get_font("bold", size)
    lh = int(size * 1.28)
    w = min(SUB_MAX_W, int(max(font.getlength(ln) for ln in lines)) + 56)
    h = lh * len(lines) + 24
    ss = 2
    bg = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    ImageDraw.Draw(bg).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), 28 * ss, fill=(12, 14, 22, 178))
    pill = bg.resize((w, h), Image.LANCZOS)
    d = ImageDraw.Draw(pill)
    for k, ln in enumerate(lines):
        d.text((w / 2, 12 + k * lh + lh / 2), ln, font=font, fill="#FFFFFF", anchor="mm")
    return pill


def subtitle_track(clips: list) -> list:
    """[(start, end, pill)] from the timeline clips that carry a subtitle."""
    track = []
    for i, c in enumerate(clips):
        if not c.sub:
            continue
        limit = clips[i + 1].start - 0.02 if i + 1 < len(clips) else c.end + 0.15
        end = min(c.end + 0.15, limit)
        pages = subtitle_pages(c.sub)
        total = sum(len(" ".join(p[1])) for p in pages)
        t = c.start
        for size, lines in pages:
            d = (end - c.start) * len(" ".join(lines)) / total
            track.append((t, t + d, subtitle_pill(size, lines)))
            t += d
    return track


def paint_subtitle(frame: Image.Image, track: list, t: float) -> None:
    for a, b, pill in track:
        if a <= t < b:
            alpha = min(1.0, (t - a + 0.02) / SUB_FADE, (b - t) / SUB_FADE)
            p = faded(pill, alpha)
            frame.paste(p, (C.CENTER_X - p.width // 2, SUB_BOTTOM - p.height), p)
            return


# ------------------------------------------------------------------ celebration + card
def confetti(frame: Image.Image, theme: dict, local: float, seed: int, dur: float = 1.1) -> None:
    if not 0 <= local < dur:
        return
    rng = random.Random(seed)
    d = ImageDraw.Draw(frame)
    colours = [theme["accent"], theme["ring_a"], theme["ring_b"], "#1B7F45", "#FFD23F"]
    for _ in range(46):
        x0, vx, vy = rng.uniform(300, 700), rng.uniform(-420, 420), rng.uniform(-900, -260)
        size, col = rng.uniform(9, 20), rng.choice(colours)
        x = x0 + vx * local
        y = 880 + vy * local + 1100 * local * local
        s = size * (1.0 - local / dur)
        if C.SAFE_X0 < x < C.SAFE_X1 - s and C.SAFE_Y0 < y < C.SAFE_Y1 - s:
            d.rectangle((x, y, x + s, y + s * 0.6), fill=col)


def keyword_card(w: int, h: int, keyword: str, theme: dict) -> Image.Image:
    """Drawn visual for an item without a photo (same slot, same frame as photos)."""
    card = Image.new("RGBA", (w, h), D.rgba(theme["title_fill"]))
    d = ImageDraw.Draw(card)
    d.ellipse((-h * .35, -h * .45, h * .6, h * .5), fill=D.rgba(theme["ring_a"]))
    d.ellipse((w - h * .5, h * .55, w + h * .35, h * 1.4), fill=D.rgba(theme["ring_b"]))
    d.rounded_rectangle((w * .08, h * .2, w * .92, h * .8), 36, fill=D.rgba("#FFFFFF"))
    size = int(h * 0.3)
    font = get_font("bold", size)
    while font.getlength(keyword) > w * 0.76 and size > 30:
        size -= 4
        font = get_font("bold", size)
    d.text((w / 2, h / 2), keyword, font=font, fill=D.rgba(theme["ink"]), anchor="mm")
    return card
