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
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from . import config as C
from . import draw as D
from . import errors as E
from .fonts import get_font
from .short_lesson import MODE_TITLES
from .short_timeline import LEAD_IN, TRANSITION, ShortTimeline
from .timeline import ease_out_cubic

W, H, FPS = C.W, C.H, C.FPS

BODY_X0, BODY_X1 = 100, 940                 # inside the platform safe zone (60..940)
BODY_W = BODY_X1 - BODY_X0
AREA_TOP = 392                              # just below the mode title
AREA_BOTTOM_QUIZ = 1340                     # leaves room for the "your turn" countdown
AREA_BOTTOM = 1500
AREA_BOTTOM_SUBTITLE = 1335
SUBTITLE_BOX = (140, 1390, 940, 1520)
GAP = 28
IMG_MIN, IMG_MAX = 300, 520
MIN_SCALE = 0.55
SAFE = (C.SAFE_X0, C.SAFE_Y0, C.SAFE_X1, C.SAFE_Y1)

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
    """A measured block: height now, painting later (so the scale search stays cheap)."""
    def __init__(self, h: int, paint, flexible: bool = False):
        self.h, self.paint, self.flexible = h, paint, flexible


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

    def paint(layer, x, y):
        p = _rrect(BODY_W, h, int(34 * s), D.rgba(fill), D.rgba(accent), 4)
        d = ImageDraw.Draw(p)
        cw = int(lf.getlength(b["label"])) + int(36 * s)
        p.alpha_composite(_rrect(cw, chip_h, chip_h // 2, D.rgba(accent)), (pad, int(pad * 0.75)))
        d.text((pad + cw / 2, int(pad * 0.75) + chip_h / 2), b["label"], font=lf,
               fill=chip_fg, anchor="mm")
        ty = int(pad * 0.75) + chip_h + int(16 * s)
        for ln in lines:
            d.text((pad, ty), ln, font=tf, fill=ink, anchor="la")
            if b.get("strike"):
                yy = ty + fs * 0.62
                d.line([(pad, yy), (pad + tf.getlength(ln), yy)], fill=BAD, width=max(3, int(5 * s)))
            ty += line_h
        if b.get("tone") in ("bad", "good"):
            cx, cy, u = BODY_W - pad - int(28 * s), int(pad * 0.85) + chip_h // 2, 14 * s
            if b.get("tone") == "bad":
                d.line((cx - u, cy - u, cx + u, cy + u), fill=BAD, width=max(4, int(7 * s)))
                d.line((cx + u, cy - u, cx - u, cy + u), fill=BAD, width=max(4, int(7 * s)))
            else:
                d.line([(cx - u, cy), (cx - u * 0.25, cy + u * 0.7), (cx + u, cy - u * 0.8)],
                       fill=GOOD, width=max(4, int(7 * s)), joint="curve")
        if b.get("dim"):
            p = _dim(p, 0.62)
        layer.alpha_composite(p, (x, y))
    return _Item(h, paint)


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

    def paint(layer, x, y):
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
                d.line([(cx - u, cy), (cx - u * 0.3, cy + u * 0.75), (cx + u, cy - u * 0.8)],
                       fill="#FFFFFF", width=max(5, int(9 * s)), joint="curve")
            if correct is not None and not is_ok:
                p = _dim(p, 0.5)
            layer.alpha_composite(p, (x, yy))
            yy += rh + gap
    return _Item(h, paint)


def _m_term(b: dict, s: float, theme: dict) -> _Item:
    if b.get("small"):
        f = _font("bold", 52 * s)
        h = int(100 * s)
        w = min(BODY_W, int(f.getlength(b["text"])) + int(90 * s))

        def paint_small(layer, x, y):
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

    def paint(layer, x, y):
        cw = int(lf.getlength(b["chip"])) + int(44 * s)
        patch = _rrect(cw, chip_h, chip_h // 2, D.rgba(theme["label_bg"]))
        ImageDraw.Draw(patch).text((cw / 2, chip_h / 2), b["chip"], font=lf, fill=theme["label_fg"], anchor="mm")
        layer.alpha_composite(patch, (BODY_X0 + (BODY_W - cw) // 2, y))
        t = Image.new("RGBA", (BODY_W, int(size * 1.25)), (0, 0, 0, 0))
        d = ImageDraw.Draw(t)
        if b.get("verb") and b.get("particle"):
            verb, particle = b["verb"], b["particle"]
            gap_w = f.getlength(" ")
            total_w = f.getlength(verb) + gap_w + f.getlength(particle)
            left = (BODY_W - total_w) / 2
            d.text((left, int(size * 0.62)), verb, font=f, fill=theme["accent2"], anchor="lm")
            d.text((left + f.getlength(verb) + gap_w, int(size * 0.62)), particle,
                   font=f, fill=theme["accent"], anchor="lm")
        else:
            d.text((BODY_W / 2, int(size * 0.62)), b["text"], font=f, fill=theme["ink"], anchor="mm")
        layer.alpha_composite(t, (BODY_X0, y + chip_h + int(18 * s)))
    return _Item(h, paint)


def _m_preposition_diagram(b: dict, s: float, theme: dict) -> _Item:
    """Draw a compact, simple spatial diagram with directional connectors."""
    h = int(190 * s)
    def paint(layer, x, y):
        p = Image.new("RGBA", (BODY_W, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(p)
        ink = theme["ink"]
        accent = theme["accent"]
        cx = BODY_W // 2
        word = str(b.get("word", "")).lower()
        if word == "between":
            d.rounded_rectangle((cx - int(270*s), int(74*s), cx - int(170*s), int(158*s)),
                                radius=int(14*s), fill=D.rgba("#DCE8F8"), outline=D.rgba(accent), width=max(2, int(4*s)))
            d.rounded_rectangle((cx + int(170*s), int(74*s), cx + int(270*s), int(158*s)),
                                radius=int(14*s), fill=D.rgba("#DCE8F8"), outline=D.rgba(accent), width=max(2, int(4*s)))
            d.ellipse((cx - int(48*s), int(82*s), cx + int(48*s), int(178*s)),
                      fill=D.rgba(theme["label_bg"]), outline=D.rgba(accent), width=max(2, int(4*s)))
            d.line((cx - int(165*s), int(118*s), cx - int(58*s), int(118*s)), fill=D.rgba(ink), width=max(3, int(5*s)))
            d.line((cx + int(58*s), int(118*s), cx + int(165*s), int(118*s)), fill=D.rgba(ink), width=max(3, int(5*s)))
            d.polygon([(cx - int(58*s), int(118*s)), (cx - int(76*s), int(108*s)), (cx - int(76*s), int(128*s))], fill=D.rgba(ink))
            d.polygon([(cx + int(58*s), int(118*s)), (cx + int(76*s), int(108*s)), (cx + int(76*s), int(128*s))], fill=D.rgba(ink))
        else:
            bar_y = int((76 if word == "under" else 126) * s)
            circle_y = int((106 if word == "under" else 12) * s)
            d.rounded_rectangle((cx - int(250*s), bar_y, cx + int(250*s), bar_y + int(30*s)),
                                radius=int(10*s), fill=D.rgba("#DCE8F8"), outline=D.rgba(accent), width=max(2, int(4*s)))
            d.ellipse((cx - int(48*s), circle_y, cx + int(48*s), circle_y + int(96*s)),
                      fill=D.rgba(theme["label_bg"]), outline=D.rgba(accent), width=max(2, int(4*s)))
            if word == "under":
                d.line((cx, int(166*s), cx, int(179*s)), fill=D.rgba(ink), width=max(3, int(5*s)))
                d.polygon([(cx, int(180*s)), (cx - int(10*s), int(164*s)), (cx + int(10*s), int(164*s))], fill=D.rgba(ink))
            else:
                d.line((cx, int(106*s), cx, int(128*s)), fill=D.rgba(ink), width=max(3, int(5*s)))
                d.polygon([(cx, int(130*s)), (cx - int(10*s), int(114*s)), (cx + int(10*s), int(114*s))], fill=D.rgba(ink))
        layer.alpha_composite(p, (BODY_X0, y))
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

    def paint(layer, x, y):
        p = Image.new("RGBA", (bw, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(p)
        d.text((pad if left else bw - pad, label_h / 2), b["speaker"], font=sf, fill=theme["ink"],
               anchor="lm" if left else "rm")
        edge = theme["accent"] if b["active"] else theme["accent2"]
        p.alpha_composite(_rrect(bw, bh, int(34 * s), D.rgba(fill), D.rgba(edge), 6 if b["active"] else 2),
                          (0, label_h))
        ty = label_h + pad
        for ln in lines:
            d.text((pad, ty), ln, font=f, fill=ink, anchor="la")
            ty += fs * 1.28
        if not b["active"]:
            p = _dim(p, 0.6)
        layer.alpha_composite(p, (BODY_X0 if left else BODY_X1 - bw, y))
    return _Item(h, paint)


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

    def paint(layer, x, y):
        t = Image.new("RGBA", (BODY_W, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(t)
        yy = 0
        for lines, f, sz, col in parts:
            for ln in lines:
                d.text((BODY_W / 2, yy), ln, font=f, fill=col, anchor="ma")
                yy += int(sz * 1.25)
            yy += gap
        layer.alpha_composite(t, (BODY_X0, y))
    return _Item(h, paint)


def _m_follow(b: dict, s: float, theme: dict) -> _Item:
    btn = D.build_follow_button(theme)
    f = _font("bold", 44 * s)
    handle = (b.get("handle") or "").strip()
    ph = int(84 * s) if handle else 0
    h = ph + (int(30 * s) if handle else 0) + btn.height

    def paint(layer, x, y):
        yy = y
        if handle:
            w = min(BODY_W, int(f.getlength(handle)) + int(70 * s))
            p = _rrect(w, ph, ph // 2, D.rgba(theme["label_bg"]))
            ImageDraw.Draw(p).text((w / 2, ph / 2), handle, font=f, fill=theme["label_fg"], anchor="mm")
            layer.alpha_composite(p, (BODY_X0 + (BODY_W - w) // 2, yy))
            yy += ph + int(30 * s)
        layer.alpha_composite(btn, (BODY_X0 + (BODY_W - btn.width) // 2, yy))
    return _Item(h, paint)


# ------------------------------------------------------------------ scene
class Scene:
    def __init__(self, tl: ShortTimeline, theme: dict, handle: str = "", title: str | None = None):
        self.tl, self.theme, self.handle = tl, theme, handle
        self.title = D.build_title(theme, title or MODE_TITLES.get(tl.mode, tl.mode.upper()))
        self.bg = D.build_background(theme)
        n_items = max([e.item for e in tl.events if e.item is not None] + [-1]) + 1
        self.pills = [D.build_pills(theme, i, n_items) for i in range(n_items)]
        self._cache: OrderedDict = OrderedDict()
        self._content_cache: OrderedDict = OrderedDict()
        self._images: dict = {}
        self._image_meta: dict = {}
        self._layout_meta: dict = {}
        self.area_bottom = AREA_BOTTOM_QUIZ if tl.mode in QUIZ_MODES else AREA_BOTTOM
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
            elif t == "image":
                items.append(_Item(0, None, flexible=True))
            elif t == "preposition_diagram":
                items.append(_m_preposition_diagram(b, scale, self.theme))
            else:
                raise E.WCError(E.RENDER_FAILED, f"unknown block type: {t}", "render")
        return items

    def _area(self, ev) -> tuple:
        has_subtitle = any(getattr(c, "show_subtitle", False) for c in ev.clips)
        bottom = AREA_BOTTOM_SUBTITLE if has_subtitle else self.area_bottom
        if ev.kind in ("intro", "outro"):
            return AREA_TOP - 120, bottom - 120
        return AREA_TOP, bottom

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
    def content_layer(self, idx: int, focus=None) -> Image.Image:
        """Transparent RGBA layer with only the lesson content of one step."""
        cache_key = (idx, focus)
        if cache_key in self._content_cache:
            self._content_cache.move_to_end(cache_key)
            return self._content_cache[cache_key]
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
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        has_img = any(i.flexible for i in items)
        y = int(top if has_img else top + (avail - total) / 2)   # photo steps are top-anchored: no jumping
        image_meta = None
        layout_meta = []
        for blk, it in zip(ev.blocks, items):
            if it.flexible:
                self._paint_image(layer, blk["path"], y, img_h)
                image_meta = (blk["path"], BODY_X0, y, BODY_W, img_h)
                layout_meta.append((blk.get("type"), BODY_X0, y, BODY_W, img_h))
                y += img_h + int(GAP * s)
            else:
                it.paint(layer, BODY_X0, y)
                layout_meta.append((blk.get("type"), BODY_X0, y, BODY_W, it.h))
                y += it.h + int(GAP * s)
        self._layout_meta[idx] = layout_meta
        if image_meta:
            self._image_meta[idx] = image_meta
        self._content_cache[cache_key] = layer
        while len(self._content_cache) > 8:
            self._content_cache.popitem(last=False)
        return layer

    def _paint_image(self, layer, path: str, y: int, h: int, zoom: float = 1.0) -> None:
        """Photo card: a slow, subtle Ken Burns zoom, still inside the original safe frame."""
        iw, ih = BODY_W - 12, h - 12
        im = ImageOps.fit(self._image(path), (iw, ih), method=Image.LANCZOS, centering=(0.5, 0.4))
        if zoom > 1.0001:
            zw, zh = int(iw * zoom), int(ih * zoom)
            im = im.resize((zw, zh), Image.LANCZOS)
            left, top = (zw - iw) // 2, (zh - ih) // 2
            im = im.crop((left, top, left + iw, top + ih))
        layer.alpha_composite(_rrect(BODY_W, h, 40, (255, 255, 255, 255)), (BODY_X0, y))
        layer.paste(im, (BODY_X0 + 6, y + 6), D.rounded_mask((iw, ih), 34))

    def _base_layer(self, idx: int) -> Image.Image:
        ev = self.tl.events[idx]
        f = self.bg.copy()
        if ev.kind not in ("intro", "outro"):
            f.paste(self.title, (int(C.CENTER_X - self.title.width / 2), C.TITLE_TEXT_BOX[1] - 4), self.title)
            if ev.item is not None and ev.item < len(self.pills):
                pill = self.pills[ev.item]
                f.paste(pill, (int(C.CENTER_X - pill.width / 2), C.PILL_BOX[1]), pill)
        return f

    def layer(self, idx: int, focus=None) -> Image.Image:
        """Full RGB frame (background + title + pills + content) for a step state."""
        key = (idx, focus)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        f = self._base_layer(idx)
        content = self.content_layer(idx, focus)
        f.paste(content, (0, 0), content)
        self._cache[key] = f
        while len(self._cache) > 6:
            self._cache.popitem(last=False)
        return f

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
            for clip in ev.clips:
                if clip.show_subtitle:
                    probe = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                    self._subtitle(probe, clip.text, 1.0)
                    sub_box = probe.getchannel("A").getbbox()
                    if sub_box and (sub_box[0] < x0 or sub_box[1] < y0 or
                                    sub_box[2] > x1 or sub_box[3] > y1):
                        raise E.WCError(E.RENDER_FAILED,
                                        f"subtitle for {clip.key} draws outside the safe area: {sub_box}", "render")

    # -- frames
    def _subtitle(self, frame: Image.Image, text: str, alpha: float,
                  reveal_fraction: float = 1.0) -> Image.Image:
        words = str(text).split()
        if words:
            visible = max(1, min(len(words), int(math.ceil(len(words) * reveal_fraction))))
            text = " ".join(words[:visible])
        x0, y0, x1, y1 = SUBTITLE_BOX
        w, h = x1 - x0, y1 - y0
        size = 54
        lines = []
        while size >= 28:
            font = _font("bold", size)
            lines = _wrap(text, font, w - 52)
            if len(lines) <= 2:
                break
            size -= 2
        if len(lines) > 2:
            raise E.WCError(E.RENDER_FAILED, "subtitle does not fit in two lines", "render")
        font = _font("bold", size)
        patch = _rrect(w, h, 30, (22, 25, 33, int(178 * alpha)))
        d = ImageDraw.Draw(patch)
        line_h = int(size * 1.2)
        yy = (h - len(lines) * line_h) // 2
        for line in lines:
            d.text((w / 2, yy), line, font=font, fill=(255, 255, 255, int(255 * alpha)), anchor="ma",
                   stroke_width=1, stroke_fill=(0, 0, 0, int(90 * alpha)))
            yy += line_h
        frame.alpha_composite(patch, (x0, y0))
        return frame

    def _animate_content(self, idx: int, focus, local: float) -> Image.Image:
        base = self._base_layer(idx).convert("RGBA")
        content = self.content_layer(idx, focus)
        p = ease_out_cubic(min(1.0, max(0.0, local / 0.45)))
        scale = 0.94 + 0.06 * p
        size = (max(1, int(W * scale)), max(1, int(H * scale)))
        moving = content.resize(size, Image.LANCZOS)
        moving.putalpha(moving.getchannel("A").point(lambda a: int(a * (0.82 + 0.18 * p))))
        base.alpha_composite(moving, ((W - size[0]) // 2, (H - size[1]) // 2 + int(24 * (1 - p))))
        return base

    def _fix_correct_layer(self, idx: int, focus, reveal_local: float) -> Image.Image:
        """Hold the crossed-out wrong card, then ease the correction in after voice onset."""
        content = self.content_layer(idx, focus)
        blocks = self._layout_meta.get(idx, [])
        if len(blocks) < 2:
            return self._animate_content(idx, focus, local)
        base = self._base_layer(idx).convert("RGBA")
        first = blocks[0]
        crop = content.crop((first[1], first[2], first[1] + first[3], first[2] + first[4]))
        base.alpha_composite(crop, (first[1], first[2]))
        second = blocks[1]
        patch = content.crop((second[1], second[2], second[1] + second[3], second[2] + second[4]))
        p = ease_out_cubic(min(1.0, max(0.0, reveal_local / 0.5)))
        patch.putalpha(patch.getchannel("A").point(lambda a: int(a * p)))
        base.alpha_composite(patch, (second[1], second[2] + int(26 * (1.0 - p))))
        return base

    def _photo_zoom(self, frame: Image.Image, idx: int, local: float, duration: float) -> None:
        meta = self._image_meta.get(idx)
        if not meta:
            return
        path, _x, y, _w, h = meta
        p = min(1.0, max(0.0, local / max(duration, 0.1)))
        patch = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        self._paint_image(patch, path, y, h, zoom=1.0 + 0.045 * p)
        frame.alpha_composite(patch)

    def frame(self, i: int) -> Image.Image:
        t = min(i, self.tl.frames() - 1) / self.tl.fps
        idx = self.tl.step_index_at(t)
        ev = self.tl.events[idx]
        local = t - ev.start
        focus = self.tl.focus_at(ev, t)
        if self.tl.mode == "fix_mistake" and ev.key == "correct" and local < LEAD_IN + 0.5:
            cur = self._fix_correct_layer(idx, focus, local - LEAD_IN)
        else:
            cur = self._animate_content(idx, focus, local) if local < 0.45 and ev.kind != "think" else self.layer(idx, focus)
        cur = cur.convert("RGBA")
        if idx > 0 and local < TRANSITION:
            prev = self.tl.events[idx - 1]
            cur = Image.blend(self.layer(idx - 1, prev.end_focus).convert("RGBA"), cur,
                              ease_out_cubic(local / TRANSITION))
        self._photo_zoom(cur, idx, local, ev.duration)
        if ev.kind == "think" and ev.think > 0:
            cur = cur.copy()
            self._countdown(cur, local, ev.think)
        if ev.key in ("term", "meaning") and local < 0.65:
            for block_type, bx, by, bw, bh in self._layout_meta.get(idx, []):
                if block_type == "term":
                    p = ease_out_cubic(min(1.0, local / 0.65))
                    d = ImageDraw.Draw(cur, "RGBA")
                    y_line = by + bh - 4
                    left = bx + int(bw * 0.22)
                    right = left + int(bw * 0.56 * p)
                    d.rounded_rectangle((left, y_line, max(left + 1, right), y_line + 7),
                                        radius=3, fill=(*D.hex_to_rgb(self.theme["accent"]), 150))
                    break
        if ev.key in ("answer", "correct") and self.tl.mode in QUIZ_MODES and local < 0.7:
            p = ease_out_cubic(min(1.0, local / 0.7))
            d = ImageDraw.Draw(cur, "RGBA")
            for cx, cy, r in ((155, 520, 22), (925, 610, 17), (180, 1190, 14), (900, 1260, 20)):
                rr = int(8 + r * p)
                d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr),
                          outline=(*D.hex_to_rgb(self.theme["accent"]), int(100 * (1 - p * 0.4))), width=3)
        for clip in ev.clips:
            if clip.show_subtitle and clip.start <= t < clip.end:
                fade = min(1.0, max(0.0, (t - clip.start) / 0.12), max(0.0, (clip.end - t) / 0.16))
                reveal = min(1.0, max(0.0, (t - clip.start) / max(0.25, clip.duration)))
                self._subtitle(cur, clip.text, fade, reveal)
                break
        # A tiny, low-contrast ambient accent keeps static backgrounds from feeling flat.
        if ev.kind not in ("intro", "outro"):
            d = ImageDraw.Draw(cur, "RGBA")
            phase = (t * 0.35) % 1.0
            cx = int(930 - 90 * phase)
            d.ellipse((cx - 18, 285, cx + 18, 321), outline=(255, 255, 255, 38), width=3)
        # ffmpeg's shared rawvideo pipe expects RGB24, while overlays above use RGBA.
        return cur.convert("RGB")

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
    proc = subprocess.Popen(encode_cmd(audio_wav, str(out_path), preset, crf, fps=tl.fps),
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
