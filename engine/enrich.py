"""Optional AI polish for a lesson: a catchy opening line and a missing "tip".

Uses the same provider as the rest of the engine (Cloudflare Workers AI, else Groq).
It NEVER changes the lesson itself (questions, answers, examples) and NEVER stops a build:
any problem returns the items unchanged.
"""
from __future__ import annotations

import json
import re

import requests

from . import llm

HOOK_MAX, TIP_MAX = 48, 90
_FIELDS = ("question", "options", "correct_index", "rule", "wrong", "correct", "reason", "verb", "particle",
           "preposition", "meaning", "example", "examples", "scenario", "key_phrase", "turns")


def _clean(value, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    v = " ".join(value.replace("’", "'").split())
    if not v or len(v) > limit or not v.isascii() or re.search(r"https?:|www\.|[<>{}\\]", v):
        return ""
    return v


def _ask(settings, prompt: str) -> dict:
    url, token, model, _provider = llm.resolve("text", settings.text_model)
    r = requests.post(url, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                      json={"model": model, "messages": [{"role": "user", "content": prompt}],
                            "temperature": 0.4, "max_tokens": 1500}, timeout=60)
    r.raise_for_status()
    content = r.json()["choices"][0]["message"]["content"]
    if isinstance(content, dict):
        return content
    return json.loads(content[content.index("{"):content.rindex("}") + 1])


def enrich(mode: str, items: list, settings, mock: bool = False) -> tuple:
    """(items, notes). Adds `hook` to the first item and `tip` to items that have none."""
    if mock or not getattr(settings, "ai_enrich", False) or not items or not llm.available():
        return items, []
    lessons = [{"id": it["id"], **{k: it[k] for k in _FIELDS if k in it}} for it in items]
    prompt = (
        "You polish short English-learning videos for beginners.\n"
        f"Lesson type: {mode}. Lessons (JSON): {json.dumps(lessons)}\n"
        f'Reply with JSON only: {{"hook": "...", "tips": {{"<id>": "..."}}}}\n'
        f"hook: one catchy, honest opening line, at most {HOOK_MAX} characters, no emoji, no answers.\n"
        f"tips: for each id one practical, 100% correct memory tip, at most {TIP_MAX} characters, "
        "plain ASCII English. Leave an id out if you are not certain.")
    try:
        data = _ask(settings, prompt)
        tips = data.get("tips") if isinstance(data.get("tips"), dict) else {}
        out, notes = [], []
        for n, item in enumerate(items):
            item = dict(item)
            tip = _clean(tips.get(item["id"]), TIP_MAX)
            if tip and not any(item.get(k) for k in ("tip", "memory_trick", "common_mistake", "contrast")):
                item["tip"] = tip
                notes.append(f"AI wrote a tip for '{item['id']}' (please check it): {tip}")
            hook = _clean(data.get("hook"), HOOK_MAX) if n == 0 else ""
            if hook and not item.get("hook"):
                item["hook"] = hook
                notes.append(f"AI wrote the opening line: {hook}")
            out.append(item)
        return out, notes
    except Exception as ex:  # noqa: BLE001 - AI is optional
        print(f"[enrich] skipped: {type(ex).__name__}", flush=True)
        return items, []
