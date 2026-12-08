"""Parse and validate the compact selection JSON sent by the UI to build.yml.

Format (kept small, well under 60k chars):
{"v":1,"sid":"20261021-0930-ab12","theme":"auto",
 "w":[{"w":"umbrella stand","p":123456,"f":[0.41,0.62],"o":[0.5,0.5]},
      {"w":"wheelbarrow","u":"sessions/<sid>/uploads/a.jpg","f":[0.5,0.5]}]}
p = Pixabay photo id, u = uploaded path on the state branch (exactly one).
f = optional arrow target; without it the video is rendered without the arrow.
x = optional list of skipped words (they join bad_words.txt after a good build).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from . import errors as E
from .words import normalize

SID_RE = re.compile(r"^[A-Za-z0-9_-]{6,48}$")
MAX_CHARS = 60000


@dataclass
class Pick:
    word: str
    photo_id: int | None
    upload: str | None
    focus: tuple | None    # None = no arrow (the user did not tap the picture)
    offset: tuple


@dataclass
class Selection:
    sid: str
    theme: str
    picks: list
    skipped: list = None   # words the user skipped (added to bad_words after a good build)


def _frac(v, name):
    try:
        a, b = float(v[0]), float(v[1])
    except Exception:
        raise E.WCError(E.SELECTION_BAD, f"{name} must be [x,y]", "selection")
    if not (0.0 <= a <= 1.0 and 0.0 <= b <= 1.0):
        raise E.WCError(E.SELECTION_BAD, f"{name} must be in 0..1", "selection")
    return (a, b)


def parse_selection(text: str, expect_words: int | None = 3) -> Selection:
    if len(text) > MAX_CHARS:
        raise E.WCError(E.SELECTION_BAD, "selection too long", "selection")
    try:
        d = json.loads(text)
    except json.JSONDecodeError as ex:
        raise E.WCError(E.SELECTION_BAD, f"invalid JSON: {ex}", "selection")
    if not isinstance(d, dict) or d.get("v") != 1:
        raise E.WCError(E.SELECTION_BAD, "unsupported version", "selection")
    sid = str(d.get("sid", ""))
    if not SID_RE.match(sid):
        raise E.WCError(E.SELECTION_BAD, "bad session id", "selection")
    items = d.get("w")
    if not isinstance(items, list) or not items:
        raise E.WCError(E.SELECTION_BAD, "no words", "selection")
    if expect_words and len(items) != expect_words:
        raise E.WCError(E.SELECTION_BAD,
                        f"expected {expect_words} words, got {len(items)}", "selection")
    picks, seen = [], set()
    for it in items:
        word = " ".join(re.findall(r"[a-z]+", str(it.get("w", "")).lower()))
        if not word:
            raise E.WCError(E.SELECTION_BAD, "empty word", "selection")
        n = normalize(word)
        if n in seen:
            raise E.WCError(E.SELECTION_BAD, f"duplicate word: {word}", "selection")
        seen.add(n)
        p, u = it.get("p"), it.get("u")
        if (p is None) == (u is None):
            raise E.WCError(E.SELECTION_BAD, f"{word}: need exactly one of p/u", "selection")
        if u is not None:
            u = str(u)
            if ".." in u or not u.startswith(f"sessions/{sid}/uploads/"):
                raise E.WCError(E.SELECTION_BAD, f"{word}: bad upload path", "selection")
        if p is not None:
            try:
                p = int(p)
            except (TypeError, ValueError):
                raise E.WCError(E.SELECTION_BAD, f"{word}: bad photo id", "selection")
        focus = _frac(it["f"], "f") if it.get("f") is not None else None
        picks.append(Pick(word, p, u, focus, _frac(it.get("o", [0.5, 0.5]), "o")))
    theme = str(d.get("theme", "auto"))
    skipped = []
    for x in (d.get("x") or [])[:30]:
        w = " ".join(re.findall(r"[a-z]+", str(x).lower()))
        if w and w not in skipped:
            skipped.append(w)
    return Selection(sid, theme, picks, skipped)


# ============================================================
# Version 2 Selection (Short Modes)
# ============================================================
#
# {"v":2,"sid":"...","theme":"auto","mode":"prepositions","ids":["preposition_a1_on_001", ...],
#  "img":{"preposition_a1_on_001":{"p":123456}, "<id>":{"u":"sessions/<sid>/uploads/a.jpg"}},
#  "x":["<skipped item id>", ...]}
#
# "img" is optional and only allowed for the image modes (phrasal_verbs, prepositions).
# Selections made before "img" existed stay valid. p = Pixabay photo id, u = uploaded
# path on the state branch (exactly one per item). "x" holds skipped item ids (or, for
# compatibility with the v1 UI, skipped words).
# "script" is optional: "sessions/<sid>/script.json". The ids then name items of that
# script (checked at build time) instead of bank items; any count 1..10 is allowed.

from . import short_mode_bank

MAX_SHORT_IDS = 10
ID_RE = re.compile(r"^[a-z0-9_]+$")


@dataclass
class ShortSelection:
    sid: str
    theme: str
    mode: str
    ids: list[str]
    skipped: list = None
    images: dict = None     # item id -> {"p": int} or {"u": str}; None/{} = no photos chosen
    script: str = ""        # state-branch path of a user-written script ("" = built-in bank)


def _parse_short_images(raw, sid: str, mode: str, ids: list) -> dict:
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict):
        raise E.WCError(E.SELECTION_BAD, "img must be an object", "selection")
    if short_mode_bank.mode_is_text_only(mode):
        raise E.WCError(E.SELECTION_BAD, f"mode {mode} is text-only: images are not allowed",
                        "selection")
    out = {}
    for key, val in raw.items():
        if key not in ids:
            raise E.WCError(E.SELECTION_BAD, f"image given for an item that is not selected: {key}",
                            "selection")
        if not isinstance(val, dict):
            raise E.WCError(E.SELECTION_BAD, f"{key}: image must be an object", "selection")
        p, u = val.get("p"), val.get("u")
        if (p is None) == (u is None):
            raise E.WCError(E.SELECTION_BAD, f"{key}: need exactly one of p/u", "selection")
        if u is not None:
            u = str(u)
            if ".." in u or not u.startswith(f"sessions/{sid}/uploads/"):
                raise E.WCError(E.SELECTION_BAD, f"{key}: bad upload path", "selection")
            out[key] = {"u": u}
        else:
            try:
                out[key] = {"p": int(p)}
            except (TypeError, ValueError):
                raise E.WCError(E.SELECTION_BAD, f"{key}: bad photo id", "selection")
    return out


def parse_selection_v2(d: dict, expect_words: int | None = None) -> ShortSelection:
    sid = str(d.get("sid", ""))
    if not SID_RE.match(sid):
        raise E.WCError(E.SELECTION_BAD, "bad session id", "selection")

    mode = str(d.get("mode", ""))
    if mode not in short_mode_bank.modes():
        raise E.WCError(E.SELECTION_BAD, f"unknown short mode: {mode}", "selection")

    script = d.get("script")
    if script is not None and script != f"sessions/{sid}/script.json":
        raise E.WCError(E.SELECTION_BAD, "bad script path", "selection")

    raw_ids = d.get("ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        raise E.WCError(E.SELECTION_BAD, "no ids provided", "selection")
    if len(raw_ids) > MAX_SHORT_IDS:
        raise E.WCError(E.SELECTION_BAD, f"too many ids (max {MAX_SHORT_IDS})", "selection")
    if expect_words and not script and len(raw_ids) != expect_words:
        raise E.WCError(E.SELECTION_BAD,
                        f"expected {expect_words} items, got {len(raw_ids)}", "selection")

    # Only ids that exist in the trusted bank for this mode are accepted.
    valid_ids = {x["id"] for x in short_mode_bank.items_for(mode, "mixed")}
    ids, seen = [], set()
    for raw in raw_ids:
        item_id = str(raw)
        if not ID_RE.fullmatch(item_id):
            raise E.WCError(E.SELECTION_BAD, f"invalid id format: {item_id}", "selection")
        if not script and item_id not in valid_ids:
            raise E.WCError(E.SELECTION_BAD, f"id not authorized for mode {mode}: {item_id}", "selection")
        if item_id in seen:
            raise E.WCError(E.SELECTION_BAD, f"duplicate id: {item_id}", "selection")
        seen.add(item_id)
        ids.append(item_id)

    theme = str(d.get("theme", "auto"))
    skipped = []
    for x in (d.get("x") or [])[:30]:
        raw = str(x)
        w = raw if (ID_RE.fullmatch(raw) and raw in valid_ids) else \
            " ".join(re.findall(r"[a-z]+", raw.lower()))
        if w and w not in skipped:
            skipped.append(w)

    images = _parse_short_images(d.get("img"), sid, mode, ids)
    return ShortSelection(sid, theme, mode, ids, [] if script else skipped, images, script or "")


def parse_selection_any(text: str, expect_words: int | None = 3):
    if len(text) > MAX_CHARS:
        raise E.WCError(E.SELECTION_BAD, "selection too long", "selection")
    try:
        d = json.loads(text)
    except json.JSONDecodeError as ex:
        raise E.WCError(E.SELECTION_BAD, f"invalid JSON: {ex}", "selection")
    
    if not isinstance(d, dict):
        raise E.WCError(E.SELECTION_BAD, "selection must be an object", "selection")
        
    version = d.get("v")
    if version == 1:
        return parse_selection(text, expect_words)
    elif version == 2:
        return parse_selection_v2(d, expect_words)
    else:
        raise E.WCError(E.SELECTION_BAD, f"unsupported version: {version}", "selection")

