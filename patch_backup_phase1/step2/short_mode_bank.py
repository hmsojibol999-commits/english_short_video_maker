"""Curated content for WordClip Studio Phase 1 short learning modes.

This module is intentionally independent of the legacy photo-based bank.
Video text must be English-only. Bengali translations belong in app metadata,
not in rendered video content.
"""
from __future__ import annotations

import re
import string

LEVELS = ("A1", "A2", "B1")
MODES = {
    "grammar_quiz": "Grammar Quiz",
    "fix_mistake": "Fix the Mistake",
    "phrasal_verbs": "Phrasal Verbs",
    "prepositions": "Prepositions",
    "dialogue": "Daily Dialogue",
}
TEXT_ONLY_MODES = {"grammar_quiz", "fix_mistake", "dialogue"}
IMAGE_OPTIONAL_MODES = {"phrasal_verbs"}
IMAGE_REQUIRED_MODES = {"prepositions"}


# Grammar item:
# question, options (exactly 3), correct_index, rule, example.
_GRAMMAR = [
    {
        "id": "grammar_a1_present_simple_001",
        "level": "A1",
        "topic": "present_simple",
        "question": "She _____ to school every day.",
        "options": ["go", "goes", "going"],
        "correct_index": 1,
        "rule": "Use -s or -es with he, she, and it in the present simple.",
        "example": "He goes to work by bus.",
    },
    {
        "id": "grammar_a1_articles_001",
        "level": "A1",
        "topic": "articles",
        "question": "I saw _____ elephant at the zoo.",
        "options": ["a", "an", "the"],
        "correct_index": 1,
        "rule": "Use 'an' before a vowel sound.",
        "example": "She ate an apple.",
    },
    {
        "id": "grammar_a2_past_simple_001",
        "level": "A2",
        "topic": "past_simple",
        "question": "They _____ the match yesterday.",
        "options": ["win", "won", "winning"],
        "correct_index": 1,
        "rule": "Use the past form for a finished action in the past.",
        "example": "We visited our uncle last week.",
    },
]

# Common learner errors:
# wrong, correction, reason, example.
_MISTAKES = [
    {
        "id": "mistake_a1_be_001",
        "level": "A1",
        "topic": "be_verb",
        "wrong": "She are happy.",
        "correct": "She is happy.",
        "reason": "Use 'is' with he, she, and it.",
        "example": "He is ready.",
    },
    {
        "id": "mistake_a2_did_001",
        "level": "A2",
        "topic": "past_questions",
        "wrong": "Did you went there?",
        "correct": "Did you go there?",
        "reason": "After 'did', use the base form of the verb.",
        "example": "Did she call you?",
    },
    {
        "id": "mistake_b1_since_001",
        "level": "B1",
        "topic": "since_for",
        "wrong": "I have lived here since five years.",
        "correct": "I have lived here for five years.",
        "reason": "Use 'for' with a duration and 'since' with a starting point.",
        "example": "I have worked here since 2022.",
    },
]

# Phrasal verbs:
# verb, particle, meaning, two examples, optional image query.
_PHRASALS = [
    {
        "id": "phrasal_a2_wake_up_001",
        "level": "A2",
        "verb": "wake",
        "particle": "up",
        "meaning": "to stop sleeping",
        "examples": ["I wake up at seven.", "Please wake me up early."],
        "image_query": "person waking up in a bedroom",
    },
    {
        "id": "phrasal_a2_look_after_001",
        "level": "A2",
        "verb": "look",
        "particle": "after",
        "meaning": "to take care of someone or something",
        "examples": ["She looks after her brother.", "Can you look after my bag?"],
        "image_query": "person taking care of a child",
    },
    {
        "id": "phrasal_b1_find_out_001",
        "level": "B1",
        "verb": "find",
        "particle": "out",
        "meaning": "to discover information",
        "examples": ["I need to find out the truth.", "She found out about the meeting."],
        "image_query": "",
    },
]

# Prepositions:
# preposition, meaning, example, image query.
_PREPOSITIONS = [
    {
        "id": "preposition_a1_on_001",
        "level": "A1",
        "preposition": "on",
        "meaning": "touching and supported by a surface",
        "example": "The book is on the table.",
        "image_query": "book resting on a wooden table",
    },
    {
        "id": "preposition_a1_under_001",
        "level": "A1",
        "preposition": "under",
        "meaning": "below something",
        "example": "The cat is under the chair.",
        "image_query": "cat sitting under a chair",
    },
    {
        "id": "preposition_a2_between_001",
        "level": "A2",
        "preposition": "between",
        "meaning": "in the space separating two things",
        "example": "The bank is between the cafe and the hotel.",
        "image_query": "small shop between a cafe and a hotel",
    },
]

# Dialogue:
# scenario, location, turns, key phrase.
_DIALOGUES = [
    {
        "id": "dialogue_a1_cafe_001",
        "level": "A1",
        "scenario": "Ordering at a cafe",
        "location": "cafe",
        "turns": [
            {"speaker": "Customer", "text": "Can I have a cup of tea, please?"},
            {"speaker": "Staff", "text": "Of course. Anything else?"},
            {"speaker": "Customer", "text": "No, thank you."},
        ],
        "key_phrase": "Can I have ... please?",
    },
    {
        "id": "dialogue_a2_directions_001",
        "level": "A2",
        "scenario": "Asking for directions",
        "location": "street",
        "turns": [
            {"speaker": "Visitor", "text": "Excuse me, how do I get to the station?"},
            {"speaker": "Local", "text": "Go straight and turn left at the bank."},
            {"speaker": "Visitor", "text": "Thank you for your help."},
        ],
        "key_phrase": "How do I get to ...?",
    },
    {
        "id": "dialogue_b1_interview_001",
        "level": "B1",
        "scenario": "A job interview",
        "location": "office",
        "turns": [
            {"speaker": "Interviewer", "text": "Could you tell me about your experience?"},
            {"speaker": "Candidate", "text": "I have three years of experience in customer support."},
            {"speaker": "Interviewer", "text": "What are your main strengths?"},
            {"speaker": "Candidate", "text": "I communicate clearly and solve problems calmly."},
        ],
        "key_phrase": "Could you tell me about ...?",
    },
]

_BANKS = {
    "grammar_quiz": _GRAMMAR,
    "fix_mistake": _MISTAKES,
    "phrasal_verbs": _PHRASALS,
    "prepositions": _PREPOSITIONS,
    "dialogue": _DIALOGUES,
}


def modes() -> dict:
    return dict(MODES)


def mode_requires_images(mode: str) -> bool:
    return mode in IMAGE_REQUIRED_MODES


def mode_uses_optional_images(mode: str) -> bool:
    return mode in IMAGE_OPTIONAL_MODES


def mode_is_text_only(mode: str) -> bool:
    return mode in TEXT_ONLY_MODES


def _video_strings(item: dict):
    """Yield every string intended to appear in the rendered video."""
    for key in ("question", "rule", "example", "wrong", "correct", "reason",
                "meaning", "verb", "particle", "preposition", "scenario",
                "key_phrase"):
        value = item.get(key)
        if isinstance(value, str) and value:
            yield value
    for value in item.get("options", []):
        yield value
    for value in item.get("examples", []):
        yield value
    for turn in item.get("turns", []):
        yield turn["speaker"]
        yield turn["text"]


def validate_item(mode: str, item: dict) -> list[str]:
    errors = []
    if mode not in MODES:
        return [f"Unknown mode: {mode}"]

    if not item.get("id") or not re.fullmatch(r"[a-z0-9_]+", item["id"]):
        errors.append("Missing or invalid stable ID")
    if item.get("level") not in LEVELS:
        errors.append("Invalid CEFR level")

    if mode == "grammar_quiz":
        if not item.get("question"):
            errors.append("Missing question")
        if len(item.get("options", [])) != 3:
            errors.append("Grammar quiz must have exactly 3 options")
        if item.get("correct_index") not in (0, 1, 2):
            errors.append("correct_index must select exactly one option")
        if not item.get("rule") or not item.get("example"):
            errors.append("Missing grammar rule or example")

    elif mode == "fix_mistake":
        for key in ("wrong", "correct", "reason", "example"):
            if not item.get(key):
                errors.append(f"Missing {key}")

    elif mode == "phrasal_verbs":
        if not item.get("verb") or not item.get("particle") or not item.get("meaning"):
            errors.append("Missing phrasal verb fields")
        if len(item.get("examples", [])) != 2:
            errors.append("Phrasal verb must have exactly 2 examples")

    elif mode == "prepositions":
        for key in ("preposition", "meaning", "example", "image_query"):
            if not item.get(key):
                errors.append(f"Missing {key}")

    elif mode == "dialogue":
        if not item.get("scenario") or not item.get("key_phrase"):
            errors.append("Missing dialogue scenario or key phrase")
        turns = item.get("turns", [])
        if len(turns) < 2:
            errors.append("Dialogue must have at least 2 turns")
        for turn in turns:
            if not turn.get("speaker") or not turn.get("text"):
                errors.append("Dialogue turn is missing speaker or text")
                break

    for value in _video_strings(item):
        if not value.isascii():
            errors.append("Video text must contain ASCII English characters only")
            break

    return errors


def items_for(mode: str, level: str = "mixed") -> list[dict]:
    mode = (mode or "").strip().lower()
    level = (level or "mixed").strip().upper()
    if mode not in _BANKS:
        raise ValueError(f"Unknown short video mode: {mode}")
    if level not in ("MIXED", "ALL", "") and level not in LEVELS:
        raise ValueError(f"Unknown CEFR level: {level}")

    items = _BANKS[mode]
    selected = [
        dict(item)
        for item in items
        if level in ("MIXED", "ALL", "") or item["level"] == level
    ]
    return selected


def validate_bank() -> list[str]:
    errors = []
    for mode, items in _BANKS.items():
        seen = set()
        for item in items:
            if item["id"] in seen:
                errors.append(f"{mode}: duplicate ID {item['id']}")
            seen.add(item["id"])
            errors.extend(
                f"{mode}/{item.get('id', '?')}: {error}"
                for error in validate_item(mode, item)
            )
    return errors


if __name__ == "__main__":
    problems = validate_bank()
    if problems:
        print("SHORT_MODE_BANK_FAILED")
        for problem in problems:
            print(problem)
        raise SystemExit(1)

    print("SHORT_MODE_BANK_OK")
    for mode, items in _BANKS.items():
        print(f"{mode}: {len(items)} starter items")
