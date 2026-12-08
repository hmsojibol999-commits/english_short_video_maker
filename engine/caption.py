"""Deterministic, platform-neutral post caption built from the video's actual items.
The same text works unchanged on TikTok, Reels, Shorts and Facebook. No AI call."""
from __future__ import annotations

_HOOKS = {
    "grammar_quiz": "Can you get all {n} right? Test your English grammar!",
    "fix_mistake": "Spot the mistake! Can you fix all {n}?",
    "phrasal_verbs": "{n} phrasal verbs you can use today.",
    "prepositions": "Stop mixing up prepositions! Learn {n} in under a minute.",
    "dialogue": "Speak more naturally with {n} real-life conversations.",
}
_HOOKS_ONE = {
    "grammar_quiz": "Can you get this one right? Test your English grammar!",
    "fix_mistake": "Spot the mistake! Can you fix it?",
    "phrasal_verbs": "A phrasal verb you can use today.",
    "prepositions": "Stop mixing up prepositions! Learn one in seconds.",
    "dialogue": "Speak more naturally with this real-life conversation.",
}
_TAGS = {
    "grammar_quiz": ["#EnglishGrammar", "#GrammarQuiz", "#EnglishTest"],
    "fix_mistake": ["#EnglishGrammar", "#CommonMistakes", "#EnglishTips"],
    "phrasal_verbs": ["#PhrasalVerbs", "#Vocabulary", "#EnglishVocabulary"],
    "prepositions": ["#Prepositions", "#EnglishGrammar", "#EnglishTips"],
    "dialogue": ["#EnglishConversation", "#SpeakingPractice", "#DailyEnglish"],
}
_BASE_TAGS = ["#LearnEnglish", "#SpokenEnglish", "#ESL", "#StudyEnglish"]


def _point(mode: str, item: dict) -> str:
    if mode == "grammar_quiz":
        return item["rule"]
    if mode == "fix_mistake":
        return item["reason"]
    if mode == "phrasal_verbs":
        return f"{item['verb']} {item['particle']} = {item['meaning']}"
    if mode == "prepositions":
        return f"{item['preposition']} = {item['meaning']}"
    return f"Key phrase: {item['key_phrase']}"


def build_caption(mode: str, items: list, handle: str = "") -> dict:
    hook = (_HOOKS_ONE[mode] if len(items) == 1 else _HOOKS[mode]).format(n=len(items))
    points = []
    for it in items:
        p = _point(mode, it)
        if p not in points:
            points.append(p)
    points = points[:3]
    handle = (handle or "").strip()
    ask = "Comment your score below" if mode in ("grammar_quiz", "fix_mistake") else "Save this and practise today"
    cta = f"{ask}, and follow {handle} for more!" if handle else f"{ask}, and follow for more!"
    tags = _BASE_TAGS + _TAGS[mode]
    text = "\n".join([hook, ""] + [f"- {p}" for p in points] + ["", cta, "", " ".join(tags)]) + "\n"
    return {"text": text, "hook": hook, "points": points, "cta": cta, "hashtags": tags}
