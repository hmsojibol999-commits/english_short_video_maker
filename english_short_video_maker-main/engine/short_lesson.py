"""Lesson plans for the five short learning modes.

A plan is a list of `StepSpec`s. Each step carries

* `blocks`  - declarative description of what is DISPLAYED (rendered by short_render)
* `clips`   - what the voice SAYS, one `ClipSpec` per voice clip (rendered by VoiceEngine)

Everything here is pure data (no TTS, no ffmpeg, no files), so the tests can check that
the displayed text and the narration describe the same content. Real durations are only
known after the voice clips exist; short_timeline turns a plan + durations into times.

Voice roles reuse the existing VoiceEngine roles ("question" / "answer"), so the
configured Groq / edge-tts voices, caching and fallbacks all apply unchanged.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import config as C
from . import errors as E
from . import short_mode_bank as bank

MODE_TITLES = {
    "grammar_quiz": "GRAMMAR QUIZ",
    "fix_mistake": "FIX THE MISTAKE",
    "phrasal_verbs": "PHRASAL VERBS",
    "prepositions": "PREPOSITIONS",
    "dialogue": "DAILY DIALOGUE",
}
LETTERS = ("A", "B", "C")
NARRATOR = "answer"          # explanations / reveals (VoiceEngine role)
PROMPTER = "question"        # questions, prompts, hook
THINK_SEC = 2.0              # silent "your turn" pause before a reveal (shown as a countdown)


@dataclass
class ClipSpec:
    key: str
    text: str                 # exactly what the voice says (already TTS-friendly)
    role: str = NARRATOR      # VoiceEngine role: "question" | "answer"
    slow: bool = False
    focus: object = None      # part of the step highlighted while this clip plays


@dataclass
class StepSpec:
    item: int | None          # index of the lesson item; None for intro / outro
    key: str
    kind: str                 # "intro" | "content" | "think" | "outro"
    blocks: list = field(default_factory=list)
    clips: list = field(default_factory=list)
    think: float = 0.0        # silent "your turn" pause (seconds) - no narration
    cover: bool = False       # the cover image is taken from this step
    end_focus: object = None

    @property
    def uid(self) -> str:
        return f"{'x' if self.item is None else self.item}.{self.key}"


# ------------------------------------------------------------------ text helpers
def speak(text: str) -> str:
    """Display text -> TTS-friendly text. The displayed words stay the same; only
    symbols a voice would read badly are spelled out."""
    t = " ".join(str(text or "").split())
    t = re.sub(r"_{2,}", " blank ", t)
    t = re.sub(r"\s*\.\.\.\s*", " something ", t)
    t = t.replace("+", " plus ").replace("/", " or ")
    t = re.sub(r"(?<=\w)-(?=\w)", " ", t)       # verb-ing -> verb ing
    t = re.sub(r"(?<!\w)-(?=\w)", "", t)        # -es -> es
    return " ".join(t.split())


_NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]


def count_word(n: int) -> str:
    return _NUMBERS[n] if 0 <= n < len(_NUMBERS) else str(n)


def hook_lines(mode: str, n: int) -> list:
    """Two display lines for the opening card; the voice reads exactly these lines."""
    c, plural = count_word(n), n != 1
    title = {"grammar_quiz": "Grammar Quiz", "fix_mistake": "Fix the Mistake",
             "phrasal_verbs": "Phrasal Verbs", "prepositions": "Prepositions",
             "dialogue": "Daily Dialogue"}[mode]
    second = {
        "grammar_quiz": f"Can you answer all {c}?" if plural else "Can you answer this one?",
        "fix_mistake": f"Can you fix all {c}?" if plural else "Can you fix this one?",
        "phrasal_verbs": f"Learn {c} useful phrasal verbs." if plural else "Learn a useful phrasal verb.",
        "prepositions": f"Learn {c} useful prepositions." if plural else "Learn a useful preposition.",
        "dialogue": f"Learn {c} real conversations." if plural else "Learn a real conversation.",
    }[mode]
    return [title, second]


def outro_lines(mode: str, settings) -> tuple:
    """(display lines, spoken text). The channel name is spoken the way config.yaml
    `channel_spoken_name` says it and shown as the channel handle."""
    if mode in ("grammar_quiz", "fix_mistake"):
        lines = ["How many did you get?", "Comment below!"]
    else:
        lines = ["Did you learn something new?", "Comment below!"]
    spoken = " ".join(lines)
    name = C.spoken_channel_name(settings) if settings is not None else ""
    if name and getattr(settings, "outro_follow", True):
        spoken += f" And follow {name}, for a new lesson every day!"
    return lines, spoken


def voices_distinct(settings) -> bool:
    """True when two dialogue speakers can be told apart by voice alone.

    Both the primary (Groq) pair and the fallback (edge-tts) pair must differ: if the
    primary engine fails mid-build the fallback pair is used, and the speakers must stay
    distinguishable. When they do not differ, dialogue turns are introduced by name."""
    if settings is None:
        return False
    return (getattr(settings, "voice_question", "") != getattr(settings, "voice_answer", "")
            and getattr(settings, "edge_voice_question", "") != getattr(settings, "edge_voice_answer", ""))


def conversational(text: str) -> str:
    """Use light contractions in narration without changing the on-screen copy."""
    t = " ".join(str(text or "").split())
    replacements = ((r"\bdo not\b", "don't"), (r"\bdoes not\b", "doesn't"),
                    (r"\bdid not\b", "didn't"), (r"\bis not\b", "isn't"),
                    (r"\bare not\b", "aren't"), (r"\bwas not\b", "wasn't"),
                    (r"\bwere not\b", "weren't"), (r"\bit is\b", "it's"),
                    (r"\bthat is\b", "that's"), (r"\byou are\b", "you're"),
                    (r"\byou have\b", "you've"), (r"\bthere is\b", "there's"))
    for pattern, value in replacements:
        t = re.sub(pattern, value, t, flags=re.IGNORECASE)
    return t


def explanation_clips(key: str, text: str, role: str = NARRATOR) -> list:
    """Break longer explanations into sentence clips; timeline adds natural clip gaps."""
    spoken = conversational(speak(text))
    parts = [x.strip() for x in re.split(r"(?<=[.!?])\s+", spoken) if x.strip()]
    if not parts:
        parts = [spoken]
    return [ClipSpec(key if len(parts) == 1 else f"{key}.s{j}", part, role, slow=True)
            for j, part in enumerate(parts)]


def subtitle_needed(spoken: str, visible: list[str]) -> bool:
    """True only when the complete narrated idea is not already represented on screen."""
    def norm(value: str) -> str:
        return " ".join(re.findall(r"[a-z0-9']+", str(value or "").lower()))

    display_parts = [norm(x) for x in visible if norm(x)]
    display_joined = " ".join(display_parts)
    text = norm(spoken)
    for prefix in ("for example", "here's an example", "find the mistake",
                   "the correct sentence is", "key phrase"):
        if text.startswith(prefix + " "):
            text = text[len(prefix):].strip()
            break
    if not text or text in display_joined:
        return False
    visible_tokens = set(re.findall(r"[a-z0-9']+", display_joined))
    tokens = [x for x in re.findall(r"[a-z0-9']+", text)
              if x not in {"a", "an", "the", "is", "are", "was", "were", "to", "of", "and", "for", "in", "on"}]
    return not tokens or not all(token in visible_tokens for token in tokens)


# ------------------------------------------------------------------ block builders
def panel(label: str, text=None, tone: str = "neutral", lines=None, dim: bool = False,
          strike: bool = False, compact: bool = False) -> dict:
    return {"type": "panel", "label": label, "text": text, "lines": list(lines or []),
            "tone": tone, "dim": dim, "strike": strike, "compact": compact}


def options_block(items, correct=None, follow_focus: bool = False) -> dict:
    return {"type": "options", "items": list(items), "correct": correct,
            "follow_focus": follow_focus, "letters": list(LETTERS[:len(items)])}


def term_block(text: str, chip: str, small: bool = False) -> dict:
    return {"type": "term", "text": text, "chip": chip, "small": small}


def image_block(path) -> dict:
    return {"type": "image", "path": str(path)}


def bubble_block(speaker: str, text: str, side: str, active: bool) -> dict:
    return {"type": "bubble", "speaker": speaker, "text": text, "side": side, "active": active}


def hero_block(lines) -> dict:
    return {"type": "hero", "lines": list(lines)}


def follow_block(handle: str) -> dict:
    return {"type": "follow", "handle": handle or ""}


# ------------------------------------------------------------------ per-mode plans
def _grammar(item: dict, i: int) -> list:
    opts = item["options"]
    ci = item["correct_index"]
    q = item["question"]
    qpanel = panel("QUESTION", q)
    clips = [ClipSpec(f"i{i}.q", speak(q), PROMPTER)]
    clips += [ClipSpec(f"i{i}.opt{k}", f"{LETTERS[k]}. {speak(o)}", PROMPTER, focus=k)
              for k, o in enumerate(opts)]
    return [
        StepSpec(i, "question", "content", [qpanel, options_block(opts, follow_focus=True)],
                 clips, cover=True),
        StepSpec(i, "think", "think", [qpanel, options_block(opts)], [], think=THINK_SEC),
        StepSpec(i, "answer", "content", [qpanel, options_block(opts, correct=ci)],
                 [ClipSpec(f"i{i}.ans", f"The correct answer is {LETTERS[ci]}. {speak(opts[ci])}.",
                           NARRATOR)]),
        StepSpec(i, "rule", "content",
                 [panel("ANSWER", f"{LETTERS[ci]}. {opts[ci]}", tone="good", compact=True),
                  panel("RULE", item["rule"], tone="accent")],
                 explanation_clips(f"i{i}.rule", item["rule"])),
        StepSpec(i, "example", "content",
                 [panel("ANSWER", f"{LETTERS[ci]}. {opts[ci]}", tone="good", compact=True),
                  panel("EXAMPLE", item["example"])],
                 explanation_clips(f"i{i}.ex", item['example'])),
    ]


def _fix(item: dict, i: int) -> list:
    wrong, right = item["wrong"], item["correct"]
    wrong_p = panel("FIND THE MISTAKE", wrong, tone="bad")
    return [
        StepSpec(i, "wrong", "content", [wrong_p],
                 [ClipSpec(f"i{i}.wrong", f"Find the mistake. {speak(wrong)}", PROMPTER)]),
        StepSpec(i, "think", "think", [wrong_p], [], think=THINK_SEC),
        StepSpec(i, "correct", "content",
                 [panel("INCORRECT", wrong, tone="bad", dim=True, strike=True),
                  panel("CORRECT", right, tone="good")],
                 [ClipSpec(f"i{i}.right", f"The correct sentence is. {speak(right)}", NARRATOR)],
                 cover=True),
        StepSpec(i, "reason", "content",
                 [panel("CORRECT", right, tone="good", compact=True),
                  panel("WHY", item["reason"], tone="accent")],
                 explanation_clips(f"i{i}.reason", item["reason"])),
        StepSpec(i, "example", "content",
                 [panel("CORRECT", right, tone="good", compact=True),
                  panel("EXAMPLE", item["example"])],
                 explanation_clips(f"i{i}.ex", item['example'])),
    ]


def _phrasal(item: dict, i: int, image) -> list:
    phrase = f"{item['verb']} {item['particle']}"
    img = [image_block(image)] if image else []
    term = term_block(phrase, "PHRASAL VERB")
    term.update(verb=item["verb"], particle=item["particle"])
    small = term_block(phrase, "PHRASAL VERB", small=True)
    small.update(verb=item["verb"], particle=item["particle"])
    ex1, ex2 = item["examples"]
    meaning = panel("MEANING", item["meaning"], tone="accent")
    return [
        StepSpec(i, "term", "content", img + [term],
                 [ClipSpec(f"i{i}.term", speak(phrase), PROMPTER)]),
        StepSpec(i, "meaning", "content", img + [term, meaning],
                 [ClipSpec(f"i{i}.meaning", conversational(f"{speak(phrase)} means {speak(item['meaning'])}."), NARRATOR, slow=True)],
                 cover=True),
        StepSpec(i, "example1", "content", img + [small, panel("EXAMPLE 1", ex1)],
                 explanation_clips(f"i{i}.ex1", ex1)),
        StepSpec(i, "example2", "content",
                 img + [small, panel("EXAMPLE 1", ex1, dim=True), panel("EXAMPLE 2", ex2)],
                 explanation_clips(f"i{i}.ex2", ex2)),
    ]


def _preposition(item: dict, i: int, image) -> list:
    word = item["preposition"]
    img = [image_block(image)] if image else []
    term = term_block(word, "PREPOSITION")
    small = term_block(word, "PREPOSITION", small=True)
    diagram = {"type": "preposition_diagram", "word": word}
    return [
        StepSpec(i, "term", "content", img + [term],
                 [ClipSpec(f"i{i}.term", speak(word), PROMPTER)]),
        StepSpec(i, "meaning", "content", img + [term, panel("MEANING", item["meaning"], tone="accent"), diagram],
                 [ClipSpec(f"i{i}.meaning", conversational(f"{speak(word)} means {speak(item['meaning'])}."), NARRATOR, slow=True)],
                 cover=True),
        StepSpec(i, "example", "content", img + [small, panel("EXAMPLE", item["example"])],
                 explanation_clips(f"i{i}.ex", item['example'])),
    ]


def _dialogue(item: dict, i: int, name_speakers: bool) -> list:
    turns = item["turns"]
    order = []                                  # speakers in order of first appearance
    for t in turns:
        if t["speaker"] not in order:
            order.append(t["speaker"])
    steps = [StepSpec(i, "scenario", "content",
                      [panel("SCENARIO", item["scenario"], tone="accent")],
                      [ClipSpec(f"i{i}.scenario", f"{speak(item['scenario'])}.", PROMPTER)])]
    for k, t in enumerate(turns):
        idx = order.index(t["speaker"])
        role = PROMPTER if idx % 2 == 0 else NARRATOR      # two speakers -> two voice slots
        bubbles = [bubble_block(u["speaker"], u["text"],
                                "left" if order.index(u["speaker"]) % 2 == 0 else "right",
                                active=(j == k))
                   for j, u in enumerate(turns[:k + 1])]
        said = f"{t['speaker']}. {speak(t['text'])}" if name_speakers else speak(t["text"])
        steps.append(StepSpec(i, f"turn{k}", "content",
                              [panel("SCENARIO", item["scenario"], compact=True)] + bubbles,
                              [ClipSpec(f"i{i}.turn{k}", said, role)],
                              cover=(k == min(1, len(turns) - 1))))
    steps.append(StepSpec(i, "key", "content",
                          [panel("SCENARIO", item["scenario"], compact=True),
                           panel("KEY PHRASE", item["key_phrase"], tone="good")],
                          [ClipSpec(f"i{i}.key", f"Key phrase. {speak(item['key_phrase'])}", NARRATOR)]))
    return steps


def _optional_explanation_steps(item: dict, i: int) -> list:
    labels = (("explain", "EXPLANATION"), ("tip", "QUICK TIP"),
              ("common_mistake", "COMMON MISTAKE"), ("contrast", "COMPARE"))
    out = []
    for key, label in labels:
        text = item.get(key)
        if not text:
            continue
        clips = explanation_clips(f"i{i}.{key}", text)
        out.append(StepSpec(i, key, "content", [panel(label, text, tone="accent")], clips))
    return out


def plan_item(mode: str, item: dict, index: int, image=None, name_speakers: bool = False) -> list:
    if mode == "grammar_quiz":
        steps = _grammar(item, index)
    elif mode == "fix_mistake":
        steps = _fix(item, index)
    elif mode == "phrasal_verbs":
        steps = _phrasal(item, index, image)
    elif mode == "prepositions":
        steps = _preposition(item, index, image)
    elif mode == "dialogue":
        steps = _dialogue(item, index, name_speakers)
    else:
        raise E.WCError(E.SELECTION_BAD, f"unknown short mode: {mode}", "plan")
    return steps + _optional_explanation_steps(item, index)


def plan_video(mode: str, items: list, settings=None, images: dict | None = None) -> list:
    """Full step list: intro, every item, outro. `images` maps item id -> prepared image path."""
    images = images or {}
    lines = hook_lines(mode, len(items))
    steps = [StepSpec(None, "intro", "intro", [hero_block(lines)],
                      [ClipSpec("intro", speak(" ".join(lines)), PROMPTER)])]
    name_speakers = not voices_distinct(settings)
    for i, item in enumerate(items):
        steps += plan_item(mode, item, i, images.get(item["id"]), name_speakers)
    out_lines, spoken = outro_lines(mode, settings)
    handle = getattr(settings, "channel_handle", "") if settings is not None else ""
    steps.append(StepSpec(None, "outro", "outro", [hero_block(out_lines), follow_block(handle)],
                          [ClipSpec("outro", speak(spoken), PROMPTER)]))
    return steps


# ------------------------------------------------------------------ checks
def displayed_texts(step: StepSpec) -> list:
    """Every string a step puts on screen (used for the ASCII rule and for tests)."""
    out = []
    for b in step.blocks:
        t = b["type"]
        if t == "panel":
            out += [b["label"]] + ([b["text"]] if b.get("text") else []) + list(b.get("lines") or [])
        elif t == "options":
            out += list(b["letters"]) + list(b["items"])
        elif t == "term":
            out += [b["text"]] + ([] if b.get("small") else [b["chip"]])
        elif t == "bubble":
            out += [b["speaker"], b["text"]]
        elif t == "hero":
            out += list(b["lines"])
        elif t == "preposition_diagram":
            out += [b["word"]]
        elif t == "follow":
            out += [b["handle"]] if b.get("handle") else []
    return out


def check_plan(steps: list) -> None:
    """Fail loudly when a plan is not renderable: non-ASCII video text, empty narration."""
    for s in steps:
        for text in displayed_texts(s):
            if not str(text).isascii():
                raise E.WCError(E.RENDER_FAILED,
                                f"video text must be ASCII English only: {text!r} (step {s.uid})", "plan")
        for c in s.clips:
            if not c.text.strip():
                raise E.WCError(E.TTS_FAILED, f"empty narration for step {s.uid}", "plan")
        if s.kind == "content" and not s.clips:
            raise E.WCError(E.RENDER_FAILED, f"content step without narration: {s.uid}", "plan")
