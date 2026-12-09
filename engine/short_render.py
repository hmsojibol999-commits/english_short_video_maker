"""Renderer for the short learning modes.

Pure function of the frame index (like engine.render): a `Scene` turns a ShortTimeline
into frames, `render_short_video` pipes them into ffmpeg with the SAME encoder settings
as the photo modes (engine.render.encode_cmd), so one quality gate fits both.

What is drawn comes from declarative blocks (engine.short_lesson): panels, answer
options, term cards, chat bubbles, photos, hero text. Text is auto-fitted: fonts shrink
until the stack fits the body area; if it cannot fit, a clear error is raised instead of
drawing outside the safe zone.
"""
from __future__ import annotations

import math
import multiprocessing as mp
import os
import subprocess
import threading
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from . import config as C
from . import draw as D
from . import errors as E
from . import mascot as M
from . import diagram
from . import short_fx as FX
from .fonts import get_font
from .short_lesson import MODE_TITLES
from .short_timeline import TRANSITION, ShortTimeline

W, H = C.W, C.H

BODY_X0, BODY_X1 = 100, 940                 # inside the platform safe zone (60..940)
BODY_W = BODY_X1 - BODY_X0
AREA_TOP = 392                              # just below the mode title
AREA_BOTTOM_QUIZ = 1340                     # leaves room for the "your turn" countdown
AREA_BOTTOM = 1500
GAP = 28
IMG_MIN, IMG_MAX = 300, 520
MIN_SCALE = 0.55
SAFE = (C.SAFE_X0, C.SAFE_Y0, C.SAFE_X1, C.SAFE_Y1)
SAFE_W = 2 * C.SAFE_HALF_W                  # widest centred element, also while scaling in

GOOD, BAD = "#1B7F45", "#B3261E"
GOOD_BG, BAD_BG = "#E6F6EC", "#FCE9E7"
QUIZ_MODES = {"grammar_quiz", "fix_mistake"}


class DoesNotFit(Exception):
    pass


# ------------------------------------------------------------------ small helpers
def _font(kind: str, size: float):
    return get_font(kind, max(14, int(round(size))))


def _wrap(text: str, font, max_w: int) -> list:
    lines = D._wrap_pixels(text, font, max_w)
    for ln in lines:
        if font.getlength(ln) > max_w + 1:
            raise DoesNotFit(f"word too wide for {max_w}px: {ln!r}")
    return lines


def _rrect(w: int, h: int, radius: int, fill, outline=None, width: int = 0, ss: int = 3) -> Image.Image:
    return _rrect_cached(w, h, radius, fill, outline, width, ss).copy()     # callers draw on it


@lru_cache(maxsize=96)
def _rrect_cached(w, h, radius, fill, outline, width, ss) -> Image.Image:
    im = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), radius * ss, fill=fill,
                                         outline=outline, width=width * ss)
    return im.resize((w, h), Image.LANCZOS)


def _dim(patch: Image.Image, factor: float) -> Image.Image:
    r, g, b, a = patch.split()
    return Image.merge("RGBA", (r, g, b, a.point(lambda v: int(v * factor))))


def _tone(theme: dict, tone: str) -> tuple:
    """(accent colour, panel fill, text colour, label text colour)"""
    if tone == "good":
        return GOOD, GOOD_BG, "#0E3B21", "#FFFFFF"
    if tone == "bad":
        return BAD, BAD_BG, "#5C1410", "#FFFFFF"
    if tone == "accent":
        return theme["label_bg"], "#FFFFFF", theme["ink"], theme["label_fg"]
    return theme["accent2"], "#FFFFFF", theme["ink"], "#FFFFFF"


class _Item:
    """A measured block: height now, painting later (so the scale search stays cheap).
    paint(layer, x, y, words, sweep): words = how many words are revealed, sweep = 0..1
    progress of underlines / strike-through / check marks."""
    def __init__(self, h: int, paint, flexible: bool = False, words: int = 0):
        self.h, self.paint, self.flexible, self.words = h, paint, flexible, words


ALL = 10 ** 6


# ------------------------------------------------------------------ block measuring
def _m_panel(b: dict, s: float, theme: dict) -> _Item:
    compact = b.get("compact") or b.get("dim")
    pad = int((26 if compact else 38) * s)
    fs = (46 if compact else 66) * s
    tf, lf = _font("bold", fs), _font("bold", 30 * s)
    inner = BODY_W - 2 * pad
    paras = ([b["text"]] if b.get("text") else []) + list(b.get("lines") or [])
    lines = [ln for p in paras for ln in _wrap(p, tf, inner)]
    line_h = int(fs * 1.28)
    chip_h = int(30 * s * 1.7)
    h = pad + chip_h + int(16 * s) + len(lines) * line_h + pad
    accent, fill, ink, chip_fg = _tone(theme, b.get("tone", "neutral"))

    def paint(layer, x, y, words=ALL, sweep=1.0):
        p = _rrect(BODY_W, h, int(34 * s), D.rgba(fill), D.rgba(accent), 4)
        d = ImageDraw.Draw(p)
        cw = int(lf.getlength(b["label"])) + int(36 * s)
        p.alpha_composite(_rrect(cw, chip_h, chip_h // 2, D.rgba(accent)), (pad, int(pad * 0.75)))
        d.text((pad + cw / 2, int(pad * 0.75) + chip_h / 2), b["label"], font=lf,
               fill=chip_fg, anchor="mm")
        ty = int(pad * 0.75) + chip_h + int(16 * s)
        left = words
        for k, ln in enumerate(lines):
            left = FX.draw_words(d, pad, ty, ln, tf, ink, left, b.get("hl"), sweep)
            if b.get("strike"):
                part = min(1.0, max(0.0, sweep * len(lines) - k))
                yy = ty + fs * 0.62
                if part > 0:
                    d.line([(pad, yy), (pad + tf.getlength(ln) * part, yy)], fill=BAD,
                           width=max(4, int(7 * s)))
            ty += line_h
        mx, my, mr = BODY_W - pad - chip_h / 2, int(pad * 0.75) + chip_h / 2, chip_h * 0.55
        if b.get("tone") == "bad":
            FX.cross_mark(d, mx, my, mr, BAD, sweep)
        elif b.get("tone") == "good":
            FX.check_mark(d, mx, my, mr, GOOD, sweep)
        if b.get("dim"):
            p = _dim(p, 0.62)
        layer.alpha_composite(p, (x, y))
    return _Item(h, paint, words=sum(len(ln.split(" ")) for ln in lines))


def _m_options(b: dict, s: float, theme: dict, focus) -> _Item:
    fs = 56 * s
    f = _font("bold", fs)
    badge = int(78 * s)
    pad = int(22 * s)
    gap = int(18 * s)
    text_w = BODY_W - 2 * pad - badge - int(24 * s) - (int(70 * s) if b.get("correct") is not None else 0)
    rows = []
    for k, it in enumerate(b["items"]):
        lines = _wrap(it, f, text_w)
        rows.append((lines, max(int(112 * s), int(len(lines) * fs * 1.25 + 2 * pad))))
    h = sum(r[1] for r in rows) + gap * (len(rows) - 1)
    correct = b.get("correct")

    def paint(layer, x, y, words=ALL, sweep=1.0):
        yy = y
        for k, (lines, rh) in enumerate(rows):
            is_ok = correct is not None and k == correct
            lit = b.get("follow_focus") and focus == k
            if is_ok:
                fill, edge, ink = GOOD, GOOD, "#FFFFFF"
            elif lit:
                fill, edge, ink = theme["title_fill"], theme["accent"], theme["ink"]
            else:
                fill, edge, ink = "#FFFFFF", theme["accent2"], theme["ink"]
            p = _rrect(BODY_W, rh, int(30 * s), D.rgba(fill), D.rgba(edge), 4 if (lit or is_ok) else 2)
            d = ImageDraw.Draw(p)
            bx, by = pad, (rh - badge) // 2
            if is_ok:
                p.alpha_composite(_rrect(badge, badge, badge // 2, D.rgba("#FFFFFF")), (bx, by))
                bcol = GOOD
            else:
                p.alpha_composite(_rrect(badge, badge, badge // 2, D.rgba(theme["label_bg"])), (bx, by))
                bcol = theme["label_fg"]
            d.text((bx + badge / 2, by + badge / 2), b["letters"][k], font=_font("bold", 42 * s),
                   fill=bcol, anchor="mm")
            ty = (rh - len(lines) * fs * 1.25) / 2
            for ln in lines:
                d.text((bx + badge + int(24 * s), ty), ln, font=f, fill=ink, anchor="la")
                ty += fs * 1.25
            if is_ok:                                   # drawn check mark (no text glyph needed)
                cx, cy, u = BODY_W - pad - int(34 * s), rh / 2, 20 * s
                pts = [(cx - u, cy), (cx - u * 0.3, cy + u * 0.75), (cx + u, cy - u * 0.8)]
                q = min(1.0, sweep * 1.4)
                mid = min(1.0, q / 0.4)
                path = [pts[0], tuple(a + (b2 - a) * mid for a, b2 in zip(pts[0], pts[1]))]
                if q > 0.4:
                    path.append(tuple(a + (b2 - a) * (q - 0.4) / 0.6 for a, b2 in zip(pts[1], pts[2])))
                d.line(path, fill="#FFFFFF", width=max(5, int(9 * s)), joint="curve")
            if correct is not None and not is_ok:
                p = _dim(p, 0.5)
            layer.alpha_composite(p, (x, yy))
            yy += rh + gap
    return _Item(h, paint)


def _two_tone(d, cx: float, cy: float, b: dict, font, theme: dict) -> None:
    """Centred term; for a phrasal verb the verb and the particle get different colours."""
    text, particle = b["text"], b.get("particle") or ""
    if not particle or not text.endswith(particle):
        d.text((cx, cy), text, font=font, fill=theme["ink"], anchor="mm")
        return
    head = text[:-len(particle)]
    x = cx - font.getlength(text) / 2
    d.text((x, cy), head, font=font, fill=FX.VERB_COLOUR, anchor="lm")
    d.text((x + font.getlength(head), cy), particle, font=font, fill=FX.PARTICLE_COLOUR, anchor="lm")


def _m_term(b: dict, s: float, theme: dict) -> _Item:
    if b.get("small"):
        f = _font("bold", 52 * s)
        h = int(100 * s)
        w = min(BODY_W, int(f.getlength(b["text"])) + int(90 * s))

        def paint_small(layer, x, y, words=ALL, sweep=1.0):
            if b.get("particle"):
                p = _rrect(w, h, h // 2, D.rgba("#FFFFFF"), D.rgba(theme["label_bg"]), 4)
                _two_tone(ImageDraw.Draw(p), w / 2, h / 2, b, f, theme)
            else:
                p = _rrect(w, h, h // 2, D.rgba(theme["label_bg"]))
                ImageDraw.Draw(p).text((w / 2, h / 2), b["text"], font=f, fill=theme["label_fg"], anchor="mm")
            layer.alpha_composite(p, (BODY_X0 + (BODY_W - w) // 2, y))
        return _Item(h, paint_small)
    size = 170 * s
    f = _font("bold", size)
    while f.getlength(b["text"]) > BODY_W - 20:
        size *= 0.92
        if size < 40:
            raise DoesNotFit("term too wide")
        f = _font("bold", size)
    lf = _font("bold", 32 * s)
    chip_h = int(32 * s * 1.7)
    h = chip_h + int(18 * s) + int(size * 1.25)

    def paint(layer, x, y, words=ALL, sweep=1.0):
        cw = int(lf.getlength(b["chip"])) + int(44 * s)
        patch = _rrect(cw, chip_h, chip_h // 2, D.rgba(theme["label_bg"]))
        ImageDraw.Draw(patch).text((cw / 2, chip_h / 2), b["chip"], font=lf, fill=theme["label_fg"], anchor="mm")
        layer.alpha_composite(patch, (BODY_X0 + (BODY_W - cw) // 2, y))
        t = Image.new("RGBA", (BODY_W, int(size * 1.25)), (0, 0, 0, 0))
        d = ImageDraw.Draw(t)
        _two_tone(d, BODY_W / 2, int(size * 0.62), b, f, theme)
        half = f.getlength(b["text"]) / 2 * FX.ease_out(sweep)
        if half > 4:
            uy = int(size * 1.17)
            d.line([(BODY_W / 2 - half, uy), (BODY_W / 2 + half, uy)], fill=theme["accent"],
                   width=max(5, int(10 * s)))
        layer.alpha_composite(t, (BODY_X0, y + chip_h + int(18 * s)))
    return _Item(h, paint)


def _m_bubble(b: dict, s: float, theme: dict) -> _Item:
    fs = 46 * s
    f, sf = _font("bold", fs), _font("bold", 30 * s)
    pad = int(26 * s)
    max_inner = int(720 * s) - 2 * pad
    lines = _wrap(b["text"], f, max_inner)
    tw = max(int(f.getlength(ln)) for ln in lines)
    bw = max(tw + 2 * pad, int(sf.getlength(b["speaker"])) + 2 * pad)
    label_h = int(40 * s)
    bh = int(len(lines) * fs * 1.28) + 2 * pad
    h = label_h + bh
    left = b["side"] == "left"
    fill = "#FFFFFF" if left else theme["label_bg"]
    ink = theme["ink"] if left else theme["label_fg"]

    def paint(layer, x, y, words=ALL, sweep=1.0):
        p = Image.new("RGBA", (bw, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(p)
        d.text((pad if left else bw - pad, label_h / 2), b["speaker"], font=sf, fill=theme["ink"],
               anchor="lm" if left else "rm")
        edge = theme["accent"] if b["active"] else theme["accent2"]
        p.alpha_composite(_rrect(bw, bh, int(34 * s), D.rgba(fill), D.rgba(edge), 6 if b["active"] else 2),
                          (0, label_h))
        ty = label_h + pad
        left_words = words
        for ln in lines:
            left_words = FX.draw_words(d, pad, ty, ln, f, ink, left_words)
            ty += fs * 1.28
        if not b["active"]:
            p = _dim(p, 0.6)
        layer.alpha_composite(p, (BODY_X0 if left else BODY_X1 - bw, y))
    return _Item(h, paint, words=sum(len(ln.split(" ")) for ln in lines))


def _m_hero(b: dict, s: float, theme: dict) -> _Item:
    parts = []
    for k, text in enumerate(b["lines"]):
        size = (118 if k == 0 else 86) * s
        f = _font("bold", size)
        while True:
            try:
                lines = _wrap(text, f, BODY_W - 20)
                break
            except DoesNotFit:
                size *= 0.9
                if size < 36:
                    raise
                f = _font("bold", size)
        parts.append((lines, f, size, theme["ink"] if k == 0 else theme["accent2"]))
    gap = int(34 * s)
    h = sum(int(len(l) * sz * 1.25) for l, _, sz, _ in parts) + gap * (len(parts) - 1)

    def paint(layer, x, y, words=ALL, sweep=1.0):
        t = Image.new("RGBA", (BODY_W, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(t)
        yy, left = 0, words
        for k, (lines, f, sz, col) in enumerate(parts):
            for ln in lines:
                left = FX.draw_words(d, (BODY_W - f.getlength(ln)) / 2, yy, ln, f, col, left)
                yy += int(sz * 1.25)
            if k == 0 and sweep > 0:
                half = min(BODY_W - 40, f.getlength(lines[-1])) / 2 * FX.ease_out(sweep)
                d.line([(BODY_W / 2 - half, yy + 6), (BODY_W / 2 + half, yy + 6)], fill=theme["accent"],
                       width=max(6, int(12 * s)))
            yy += gap
        layer.alpha_composite(t, (BODY_X0, y))
    return _Item(h, paint, words=sum(len(ln.split(" ")) for p in parts for ln in p[0]))


def _m_follow(b: dict, s: float, theme: dict) -> _Item:
    btn = D.build_follow_button(theme)
    f = _font("bold", 44 * s)
    handle = (b.get("handle") or "").strip()
    ph = int(84 * s) if handle else 0
    h = ph + (int(30 * s) if handle else 0) + btn.height

    def paint(layer, x, y, words=ALL, sweep=1.0):
        yy = y
        if handle:
            w = min(BODY_W, int(f.getlength(handle)) + int(70 * s))
            p = _rrect(w, ph, ph // 2, D.rgba(theme["label_bg"]))
            ImageDraw.Draw(p).text((w / 2, ph / 2), handle, font=f, fill=theme["label_fg"], anchor="mm")
            layer.alpha_composite(p, (BODY_X0 + (BODY_W - w) // 2, yy))
            yy += ph + int(30 * s)
        layer.alpha_composite(btn, (BODY_X0 + (BODY_W - btn.width) // 2, yy))
    return _Item(h, paint)


def _m_connector(b: dict, s: float, theme: dict) -> _Item:
    """Downward arrow linking the preposition to its meaning."""
    h = int(64 * s)

    def paint(layer, x, y, words=ALL, sweep=1.0):
        d = ImageDraw.Draw(layer)
        cx, q = BODY_X0 + BODY_W / 2, FX.ease_out(sweep)
        tip = y + h * q
        d.line([(cx, y), (cx, max(y, tip - h * 0.3))], fill=theme["accent2"], width=max(6, int(11 * s)))
        if q > 0.35:
            d.polygon([(cx - h * 0.32, tip - h * 0.38), (cx + h * 0.32, tip - h * 0.38), (cx, tip)],
                      fill=theme["accent2"])
        d.ellipse((cx - 9, y - 3, cx + 9, y + 15), fill=theme["accent"])
    return _Item(h, paint)


def _block_key(b: dict) -> tuple:
    """Identity of a block across steps (state such as active/dim/strike is ignored)."""
    t = b["type"]
    if t == "panel":
        return t, b.get("text")
    if t == "options":
        return t, tuple(b["items"])
    if t == "term":
        return t, b["text"], b.get("small")
    if t == "bubble":
        return t, b["speaker"], b["text"]
    if t == "image":
        return t, b["path"], b.get("card")
    return (t, tuple(b.get("lines") or ()))


# ------------------------------------------------------------------ scene
class Scene:
    def __init__(self, tl: ShortTimeline, theme: dict, handle: str = "", title: str | None = None):
        self.tl, self.theme, self.handle = tl, theme, handle
        self.title = D.build_title(theme, title or MODE_TITLES.get(tl.mode, tl.mode.upper()))
        self.bg = D.build_background(theme)
        self.backdrop = FX.Background(theme, self.bg)
        self.subs = FX.subtitle_track(tl.clips())
        n_items = max([e.item for e in tl.events if e.item is not None] + [-1]) + 1
        self.pills = [D.build_pills(theme, i, n_items) for i in range(n_items)]
        self._cache: OrderedDict = OrderedDict()
        self._images: dict = {}
        self._fitted: dict = {}
        self._patches: OrderedDict = OrderedDict()
        self._masks: dict = {}
        self.mascot = bool(getattr(tl, "mascot", True)) and tl.mode != "dialogue"   # bubbles are the characters there
        self.area_bottom = AREA_BOTTOM_QUIZ if tl.mode in QUIZ_MODES else AREA_BOTTOM - (190 if self.mascot else 0)
        self._sprites: dict = {}
        self.item_span = tl.item_ranges()
        self.img_h = self._image_heights()

    # -- images
    def _image(self, path: str) -> Image.Image:
        if path not in self._images:
            try:
                self._images[path] = Image.open(path).convert("RGB")
            except Exception as ex:                                  # noqa: BLE001
                raise E.WCError(E.IMAGE_MISSING, f"cannot open prepared image {path}: {ex}", "render")
        return self._images[path]

    def _measure(self, ev, focus, scale: float) -> list:
        items = []
        for b in ev.blocks:
            t = b["type"]
            if t == "panel":
                items.append(_m_panel(b, scale, self.theme))
            elif t == "options":
                items.append(_m_options(b, scale, self.theme, focus))
            elif t == "term":
                items.append(_m_term(b, scale, self.theme))
            elif t == "bubble":
                items.append(_m_bubble(b, scale, self.theme))
            elif t == "hero":
                items.append(_m_hero(b, scale, self.theme))
            elif t == "follow":
                items.append(_m_follow(b, scale, self.theme))
            elif t == "connector":
                items.append(_m_connector(b, scale, self.theme))
            elif t == "image":
                items.append(_Item(0, None, flexible=True))
            else:
                raise E.WCError(E.RENDER_FAILED, f"unknown block type: {t}", "render")
        return items

    def _area(self, ev) -> tuple:
        if ev.kind in ("intro", "outro"):
            return AREA_TOP - 120, AREA_BOTTOM - 120 - (50 if self.mascot else 0)
        if any(c.sub for c in ev.clips):                      # keep clear of the subtitle pill
            return AREA_TOP, min(self.area_bottom, FX.SUB_TOP_LIMIT)
        return AREA_TOP, self.area_bottom

    def _image_heights(self) -> dict:
        """One photo height per item (the smallest that every step of the item allows), so
        the photo does not jump between steps."""
        out: dict = {}
        for ev in self.tl.events:
            if not any(b["type"] == "image" for b in ev.blocks):
                continue
            top, bottom = self._area(ev)
            items = self._measure(ev, None, 1.0)
            fixed = sum(i.h for i in items if not i.flexible) + GAP * (len(items) - 1)
            room = bottom - top - fixed
            out[ev.item] = min(out.get(ev.item, IMG_MAX), max(IMG_MIN, min(IMG_MAX, room)))
        return out

    # -- layout
    def placed(self, idx: int, focus=None) -> list:
        """[(block, item, y, height)] of one step, auto-fitted into its area."""
        key = (idx, focus)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        ev = self.tl.events[idx]
        top, bottom = self._area(ev)
        avail = bottom - top
        s = 1.0
        while True:
            try:
                items = self._measure(ev, focus, s)
                img_h = self.img_h.get(ev.item, IMG_MAX) if any(i.flexible for i in items) else 0
                total = sum(i.h for i in items if not i.flexible) + img_h + GAP * s * (len(items) - 1)
                if total <= avail:
                    break
            except DoesNotFit:
                pass
            s -= 0.05
            if s < MIN_SCALE:
                raise E.WCError(E.RENDER_FAILED,
                                f"content of step {ev.uid} does not fit the safe area", "render")
        has_img = any(i.flexible for i in items)
        y = int(top if has_img else top + (avail - total) / 2)   # photo steps are top-anchored: no jumping
        out = []
        for blk, it in zip(ev.blocks, items):
            h = img_h if it.flexible else it.h
            out.append((blk, it, y, h))
            y += h + int(GAP * s)
        self._cache[key] = out
        while len(self._cache) > 12:
            self._cache.popitem(last=False)
        return out

    def _patch(self, blk, it, h: int, words: int, sweep: float) -> tuple:
        """(cropped RGBA patch, x, y offset relative to the block top)."""
        pad = 30
        layer = Image.new("RGBA", (W, h + 2 * pad), (0, 0, 0, 0))
        it.paint(layer, BODY_X0, pad, words, sweep)
        box = layer.getchannel("A").getbbox()
        if box is None:
            return None, 0, 0
        return layer.crop(box), box[0], box[1] - pad

    def _cached_patch(self, blk, it, h: int, words: int, sweep: float) -> tuple:
        """Settled blocks are painted once, then reused for every following frame."""
        words = ALL if words >= it.words else words
        key = (id(it), words, round(sweep, 2))
        hit = self._patches.get(key)
        if hit is None or hit[0] is not it:
            hit = self._patches[key] = (it, self._patch(blk, it, h, words, sweep))
            while len(self._patches) > 48:
                self._patches.popitem(last=False)
        return hit[1]

    def content_layer(self, idx: int, focus=None) -> Image.Image:
        """Transparent RGBA layer with only the settled lesson content of one step."""
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        for blk, it, y, h in self.placed(idx, focus):
            if it.flexible:
                self._paint_image(layer, blk, y, h, 1.0)
            else:
                patch, x, dy = self._patch(blk, it, h, ALL, 1.0)
                if patch is not None:
                    layer.alpha_composite(patch, (x, y + dy))
        return layer

    def _paint_image(self, layer, blk: dict, y: int, h: int, zoom: float, x: int = BODY_X0,
                     tt: float = 0.0) -> None:
        """Photo card: white frame exactly as wide as the text panels (stays in the safe zone).
        zoom 1.0..1.08 is the slow Ken Burns push-in."""
        iw, ih = BODY_W - 12, h - 12
        demo = blk.get("demo")
        if demo and not blk["path"]:
            im = diagram.draw(demo, tt, iw, ih).convert("RGB")
        elif blk["path"]:
            key = (blk["path"], ih)
            if key not in self._fitted:
                self._fitted[key] = ImageOps.fit(self._image(blk["path"]), (int(iw * 1.08), int(ih * 1.08)),
                                                 method=Image.LANCZOS, centering=(0.5, 0.4))
            base = self._fitted[key]
            bw, bh = base.width / zoom, base.height / zoom
            x0, y0 = (base.width - bw) / 2, (base.height - bh) / 2
            im = base.resize((iw, ih), Image.BILINEAR, box=(x0, y0, x0 + bw, y0 + bh))
        else:
            key = ("card", blk["card"], ih)
            if key not in self._fitted:
                self._fitted[key] = FX.keyword_card(iw, ih, blk["card"], self.theme).convert("RGB")
            im = self._fitted[key]
        for size in ((BODY_W, h), (iw, ih)):
            if size not in self._masks:
                self._masks[size] = D.rounded_mask(size, 40 if size[0] == BODY_W else 34)
        layer.paste((255, 255, 255, 255), (x, y), self._masks[(BODY_W, h)])
        layer.paste(im, (x + 6, y + 6), self._masks[(iw, ih)])
        if demo and blk["path"]:                         # photo + animated inset
            sw, sh = int(iw * 0.36), int(ih * 0.46)
            inset = diagram.draw(demo, tt, sw, sh)
            m = D.rounded_mask((sw, sh), 22)
            layer.paste(inset.convert("RGB"), (x + 6 + iw - sw - 10, y + 6 + ih - sh - 10), m)

    def _header(self, f: Image.Image, ev) -> None:
        if ev.kind in ("intro", "outro"):
            return
        f.paste(self.title, (int(C.CENTER_X - self.title.width / 2), C.TITLE_TEXT_BOX[1] - 4), self.title)
        if ev.item is not None and ev.item < len(self.pills):
            pill = self.pills[ev.item]
            f.paste(pill, (int(C.CENTER_X - pill.width / 2), C.PILL_BOX[1]), pill)

    def preflight(self) -> None:
        """Draw every distinct step state once and make sure nothing leaves the safe zone."""
        x0, y0, x1, y1 = SAFE
        for idx, ev in enumerate(self.tl.events):
            focuses = {None} | {c.focus for c in ev.clips} | {ev.end_focus}
            for fc in focuses:
                box = self.content_layer(idx, fc).getchannel("A").getbbox()
                if box is None:
                    raise E.WCError(E.RENDER_FAILED, f"step {ev.uid} draws nothing", "render")
                if box[0] < x0 or box[1] < y0 or box[2] > x1 or box[3] > y1:
                    raise E.WCError(E.RENDER_FAILED,
                                    f"step {ev.uid} draws outside the safe area: {box}", "render")

    # -- frames
    def frame(self, i: int) -> Image.Image:
        t = min(i, self.tl.frames() - 1) / self.tl.fps
        idx = self.tl.step_index_at(t)
        ev = self.tl.events[idx]
        local = t - ev.start
        f = self.backdrop.frame(t)
        self._header(f, ev)
        prev = self.tl.events[idx - 1] if idx > 0 else None
        old = {}
        if prev is not None:
            old = {_block_key(p[0]): p for p in self.placed(idx - 1, prev.end_focus)}
        now = self.placed(idx, self.tl.focus_at(ev, t))
        keys = {_block_key(p[0]) for p in now}
        if prev is not None and local < TRANSITION:            # leaving blocks fade out
            for k, (blk, it, y, h) in old.items():
                if k not in keys and not it.flexible:
                    patch, x, dy = self._cached_patch(blk, it, h, ALL, 1.0)
                    if patch is not None:
                        a = FX.faded(patch, 1.0 - FX.ease_out(local / TRANSITION))
                        f.paste(a, (x, y + dy), a)
        # a newly struck sentence is crossed out first, then its replacement arrives
        replace = any(b.get("strike") and not old.get(_block_key(b), ({},))[0].get("strike")
                      for b, *_ in now)
        new_count = 0
        for blk, it, y, h in now:
            before = old.get(_block_key(blk))
            words, sweep, alpha, rise, scale = ALL, 1.0, 1.0, 0, 1.0
            changed = before is not None and (
                (blk.get("strike") and not before[0].get("strike")) or
                (blk.get("correct") is not None and before[0].get("correct") is None))
            if before is None:
                wait = 0.08 * new_count + (0.45 if replace and not blk.get("strike") else 0.0)
                new_count += 1
                age = local - wait
                if ev.kind == "intro":                         # hook: visible from frame 0
                    scale = 1.12 - 0.12 * FX.ease_out(age / 0.5)
                    words = 1 + int(max(0.0, age) * 11)
                    sweep = (age - 0.7) / 0.5
                else:
                    if age <= 0:
                        continue
                    q = FX.ease_out(age / 0.35)
                    alpha, rise = q, int(54 * (1 - q))
                    scale = 0.86 + 0.14 * FX.ease_back(age / 0.45)
                    words = self._words_now(ev, it, t, age)
                    sweep = (age - 0.25) / 0.45
            else:
                if changed:
                    sweep = local / 0.45
                q = FX.ease_out(local / TRANSITION)
                y = int(before[2] + (y - before[2]) * q)       # glide to the new position
            if it.flexible:
                a0, a1 = self.item_span.get(ev.item, (ev.start, ev.end))
                zoom = 1.0 + 0.08 * min(1.0, max(0.0, (t - a0) / max(0.1, a1 - a0)))
                layer = Image.new("RGBA", (BODY_W, h), (0, 0, 0, 0))
                self._paint_image(layer, blk, 0, h, zoom if blk["path"] else 1.0, x=0, tt=t - a0)
                layer = FX.faded(layer, alpha)
                f.paste(layer, (BODY_X0, y + rise), layer)
                continue
            patch, x, dy = self._cached_patch(blk, it, h, words, min(1.0, max(0.0, sweep)))
            if patch is None:
                continue
            yy = y + dy + rise
            if abs(scale - 1.0) > 0.002:
                nw, nh = int(patch.width * min(scale, SAFE_W / patch.width)), int(patch.height * scale)
                x -= (nw - patch.width) // 2
                yy -= (nh - patch.height) // 2
                patch = patch.resize((nw, nh), Image.BILINEAR)
            patch = FX.faded(patch, alpha)
            f.paste(patch, (x, yy), patch)
        if ev.kind == "think" and ev.think > 0:
            self._countdown(f, local, ev.think)
        if self.tl.mode in QUIZ_MODES and ev.key in ("answer", "correct"):
            FX.confetti(f, self.theme, local - (0.5 if ev.key == "correct" else 0.1), idx)
        if self.mascot:
            self._presenter(f, ev, local, t)
        FX.paint_subtitle(f, self.subs, t)
        return f

    def _words_now(self, ev, it, t: float, age: float) -> int:
        """Words revealed so far. Long text is revealed while the voice reads it."""
        if it.words < 5 or not ev.clips:
            return 1 + int(age * max(9.0, it.words))
        cl = ev.clips
        first = cl[1] if len(cl) == 2 and cl[1].key.endswith(".1") else cl[0]
        span = max(0.8, (cl[-1].end - first.start) * 0.9)
        return 1 + int(max(0.0, t - first.start + 0.05) / span * it.words)

    # -- presenter
    _POSE = (("intro", "wave"), ("outro", "cheer"), ("think", "think"), ("answer", "cheer"),
             ("correct", "cheer"), ("x_common", "warn"), ("x_tip", "point"), ("rule", "explain"),
             ("reason", "explain"), ("meaning", "explain"), ("x_", "explain"), ("key", "point"),
             ("example", "point"), ("turn", "idle"))
    _BADGE = (("think", "question"), ("question", "question"), ("wrong", "question"),
              ("term", "question"), ("scenario", "chat"), ("turn", "chat"), ("answer", "check"),
              ("correct", "check"), ("key", "star"), ("x_common", "warn"), ("x_tip", "star"),
              ("example", "book"), ("rule", "idea"), ("reason", "idea"), ("meaning", "idea"),
              ("x_", "idea"), ("outro", "star"))

    @staticmethod
    def _pick(table, key: str, default):
        for prefix, val in table:
            if key.startswith(prefix):
                return val
        return default

    def _presenter(self, f: Image.Image, ev, local: float, t: float) -> None:
        pose = self._pick(self._POSE, ev.key, "explain" if ev.kind == "content" else "idle")
        talking = any(c.start <= t < c.end for c in ev.clips)
        mouth = M.mouth_level(self.tl.envelope, self.tl.fps, t) if talking else 0
        key = (pose, mouth, M.blinking(t), int(t * 6) % 4)
        spr = self._sprites.get(key)
        if spr is None:
            base = M.sprite(self.theme["label_bg"], pose, mouth, key[2], key[3])
            spr = self._sprites[key] = base.resize((int(M.W * 0.72), int(M.H * 0.72)), Image.LANCZOS)
        hop = 16 * math.exp(-local * 5.5) * abs(math.sin(local * 13)) if local < 0.8 else 0.0
        bob = 4 * math.sin(t * 2.4)
        x = SAFE[2] - spr.width + 6
        y = int(SAFE[3] - spr.height - hop - bob)
        f.paste(spr, (x, y), spr)
        kind = self._pick(self._BADGE, ev.key, "")
        q = FX.ease_back((local - 0.15) / 0.4)
        if kind and q > 0.02:
            size = max(8, int(84 * q))
            b = M.badge(kind, 84).resize((size, size), Image.LANCZOS)
            f.paste(b, (x - size + 36, y - size // 2 + 20), b)

    def _countdown(self, f: Image.Image, local: float, total: float) -> None:
        number = max(1, int(math.ceil(total - local)))
        frac = min(1.0, max(0.0, local / total))
        ss, r = 3, 66
        size = (2 * r + 20) * ss
        sp = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(sp)
        c = size / 2
        box = (c - r * ss, c - r * ss, c + r * ss, c + r * ss)
        d.ellipse(box, fill=D.rgba("#FFFFFF"), outline=D.rgba(self.theme["ring_b"]), width=10 * ss)
        d.arc(box, -90, -90 + 360 * (1 - frac), fill=D.rgba(self.theme["ring_a"]), width=10 * ss)
        d.text((c, c), str(number), font=get_font("bold", 72 * ss), fill=D.rgba(self.theme["ink"]), anchor="mm")
        sp = sp.resize((size // ss, size // ss), Image.LANCZOS)
        f.paste(sp, (int(C.CENTER_X - sp.width / 2), 1380 - sp.height // 2), sp)


# ------------------------------------------------------------------ pipeline
_SCENE: Scene | None = None


def _init_worker(tl, theme, handle, title):
    global _SCENE
    _SCENE = Scene(tl, theme, handle, title)


def _render_index(i: int) -> bytes:
    return _SCENE.frame(i).tobytes()          # type: ignore[union-attr]


def render_short_video(tl: ShortTimeline, theme: dict, handle: str, audio_wav: str, out_path: str,
                       workers: int | None = None, preset: str | None = None, crf: int | None = None,
                       progress=None, title: str | None = None) -> None:
    """Render the frames and encode them with the shared encoder settings. Every failure
    (layout, frame generation, ffmpeg) is raised as a WCError carrying ffmpeg's own message."""
    from .render import encode_cmd
    if not Path(audio_wav).exists():
        raise E.WCError(E.RENDER_FAILED, f"audio track missing: {audio_wav}", "render")
    workers = workers or max(1, min(4, os.cpu_count() or 1))
    preset = preset or os.environ.get("WORDCLIP_PRESET", C.PRESET)
    crf = crf or int(os.environ.get("WORDCLIP_CRF", C.CRF))
    n = tl.frames()
    scene = Scene(tl, theme, handle, title)
    scene.preflight()                                   # layout errors surface before any encoding
    proc = subprocess.Popen(encode_cmd(audio_wav, str(out_path), preset, crf, tl.fps),
                            stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    err_buf: list = []
    reader = threading.Thread(target=lambda: err_buf.append(proc.stderr.read()), daemon=True)
    reader.start()
    failure = None
    try:
        if workers == 1:
            for i in range(n):
                proc.stdin.write(scene.frame(i).tobytes())
                if progress and i % 60 == 0:
                    progress(i, n)
        else:
            ctx = mp.get_context("fork")
            with ctx.Pool(workers, initializer=_init_worker, initargs=(tl, theme, handle, title)) as pool:
                for i, raw in enumerate(pool.imap(_render_index, range(n), chunksize=4)):
                    proc.stdin.write(raw)
                    if progress and i % 60 == 0:
                        progress(i, n)
    except BrokenPipeError:
        failure = "ffmpeg closed its input early"
    except E.WCError:
        proc.kill()
        raise
    except Exception as ex:                              # noqa: BLE001
        failure = f"frame rendering failed: {ex}"
    finally:
        try:
            proc.stdin.close()
        except Exception:                                # noqa: BLE001
            pass
        if failure:
            proc.kill()
        rc = proc.wait()
        reader.join(timeout=10)
        try:
            proc.stderr.close()
        except Exception:                                # noqa: BLE001
            pass
    err = (err_buf[0].decode(errors="ignore") if err_buf else "")[-600:]
    if failure or rc != 0:
        raise E.WCError(E.RENDER_FAILED, f"{failure or 'ffmpeg failed'} (exit {rc}): {err}", "render")
    out = Path(out_path)
    if not out.exists() or out.stat().st_size < 1000:
        raise E.WCError(E.RENDER_FAILED, f"ffmpeg produced no usable file: {err}", "render")


def save_step_frames(tl: ShortTimeline, theme: dict, handle: str, times: list, out_dir: str) -> list:
    """Render chosen timestamps to PNG (fast visual review)."""
    scene = Scene(tl, theme, handle)
    paths = []
    for t in times:
        i = min(tl.frames() - 1, max(0, int(round(t * tl.fps))))
        p = str(Path(out_dir) / f"frame_{t:06.2f}.png")
        scene.frame(i).save(p)
        paths.append(p)
    return paths
