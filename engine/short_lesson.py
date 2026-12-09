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
from . import diagram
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
    style: str = ""           # "explain" = slower, conversational delivery
    pause: float | None = None  # silence before this clip (None = timeline default)
    caption: str = ""         # readable form of `text` for subtitles ("" = use text)


LINE_PAUSE = 0.55            # a clear breath between a heading and what follows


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


# ------------------------------------------------------------------ narration + subtitles
_CONTRACT = [(r"\bdo not\b", "don't"), (r"\bdoes not\b", "doesn't"), (r"\bdid not\b", "didn't"),
             (r"\bis not\b", "isn't"), (r"\bare not\b", "aren't"), (r"\bcannot\b", "can't"),
             (r"\bit is(?= [a-z])", "it's"), (r"\byou are(?= [a-z])", "you're"),
             (r"\bwe are(?= [a-z])", "we're"), (r"\bthey are(?= [a-z])", "they're"),
             (r"\bthat is(?= [a-z])", "that's")]
MAX_CLIP_CHARS = 180          # Groq Orpheus accepts 200 characters; leave room for a vocal tag
# spoken openers that the on-screen label already says (RULE, WHY, EXAMPLE, ...)
_LEAD_INS = re.compile(r"^(for example|find the mistake|the correct sentence is|key phrase|"
                       r"the correct answer is [abc]|here is the rule|here is why|quick tip|"
                       r"watch out|compare these|remember it like this|it means)\b ?")
EXTRA_FIELDS = (("tip", "TIP", "Quick tip.", "accent"),
                ("common_mistake", "WATCH OUT", "Watch out.", "bad"),
                ("contrast", "COMPARE", "Compare these.", "neutral"),
                ("memory_trick", "MEMORY TRICK", "Remember it like this.", "accent"))


def conversational(text: str) -> str:
    """Add contractions outside 'quoted examples' (quoted words are the lesson itself)."""
    parts = re.split(r"((?<![A-Za-z])'[^']*'(?![A-Za-z]))", " ".join(str(text).split()))
    for i in range(0, len(parts), 2):
        for pat, rep in _CONTRACT:
            parts[i] = re.sub(pat, lambda m, r=rep: r[0].upper() + r[1:] if m.group(0)[0].isupper() else r,
                              parts[i], flags=re.I)
    return "".join(parts)


def sentences(text: str, limit: int = MAX_CLIP_CHARS) -> list:
    out = []
    for s in re.split(r"(?<=[.!?])\s+(?=['\"]?[A-Z])", " ".join(str(text).split())):
        while len(s) > limit:
            cut = s.rfind(", ", 0, limit)
            cut = cut + 1 if cut > 40 else s.rfind(" ", 0, limit)
            if cut <= 0:
                break
            out.append(s[:cut].strip())
            s = s[cut:].strip()
        if s:
            out.append(s)
    return out


def two_part(key: str, lead: str, text: str, role: str = NARRATOR, style: str = "",
             focus=None) -> list:
    """"For example." <pause> "The book is on the table." - never run together."""
    return [ClipSpec(key, lead, role, style=style, focus=focus),
            ClipSpec(f"{key}.1", text, role, style=style, focus=focus, pause=LINE_PAUSE)]


def explain_clips(key: str, text: str, lead: str = "") -> list:
    """Sentence-level clips for explanation narration. The first clip keeps `key`."""
    said = ([lead] if lead else []) + sentences(conversational(text))
    return [ClipSpec(key if n == 0 else f"{key}.{n}", speak(s), NARRATOR, style="explain", caption=s)
            for n, s in enumerate(said)]


def _norm(text: str) -> str:
    t = speak(text).lower()
    for a, b in (("don't", "do not"), ("doesn't", "does not"), ("didn't", "did not"), ("isn't", "is not"),
                 ("aren't", "are not"), ("can't", "cannot"), ("it's", "it is"), ("you're", "you are"),
                 ("we're", "we are"), ("they're", "they are"), ("that's", "that is"),
                 ("here's", "here is")):
        t = t.replace(a, b)
    return " ".join(w.strip("'") for w in re.findall(r"[a-z0-9']+", t))


def subtitle_for(step: "StepSpec", clip: ClipSpec) -> str:
    """The part of a clip that is NOT already readable on screen ("" = no subtitle)."""
    shown = [_norm(t) for t in displayed_texts(step)]
    for b in step.blocks:
        if b["type"] == "options":
            shown += [_norm(f"{letter} {item}") for letter, item in zip(b["letters"], b["items"])]
    everything = " ".join(x for x in shown if x)

    def visible(n: str) -> bool:
        n = _LEAD_INS.sub("", n).strip()
        if not n or any(f" {n} " in f" {s} " for s in shown + [everything]):
            return True
        a, sep, b = n.partition(" means ")
        return bool(sep) and visible(a) and visible(b)

    hidden = [s for s in sentences(clip.caption or clip.text, 10 ** 6) if not visible(_norm(s))]
    return " ".join(hidden)


# ------------------------------------------------------------------ block builders
def panel(label: str, text=None, tone: str = "neutral", lines=None, dim: bool = False,
          strike: bool = False, compact: bool = False, hl: dict | None = None) -> dict:
    return {"type": "panel", "label": label, "text": text, "lines": list(lines or []),
            "tone": tone, "dim": dim, "strike": strike, "compact": compact, "hl": dict(hl or {})}


_IRREGULAR = {"run": "ran", "give": "gave given", "get": "got", "come": "came", "take": "took taken",
              "put": "putting", "look": "looked looking",
              "find": "found", "wake": "woke woken", "break": "broke broken"}


def highlights(verb: str, particle: str) -> dict:
    """lower-case word -> "verb" | "particle" (coloured and underlined by the renderer)."""
    out = {w: "particle" for w in particle.lower().split()}
    v = verb.lower()
    if v:
        forms = [v, v + "s", v + "ed", v + "ing", v.rstrip("e") + "ing", v + v[-1] + "ing",
                 v + v[-1] + "ed"] + _IRREGULAR.get(v, "").split()
        out.update({w: "verb" for w in forms})
    return out


def connector_block() -> dict:
    return {"type": "connector"}


def options_block(items, correct=None, follow_focus: bool = False) -> dict:
    return {"type": "options", "items": list(items), "correct": correct,
            "follow_focus": follow_focus, "letters": list(LETTERS[:len(items)])}


def term_block(text: str, chip: str, small: bool = False, particle: str = "") -> dict:
    return {"type": "term", "text": text, "chip": chip, "small": small, "particle": particle}


def image_block(path, card: str = "") -> dict:
    """A photo, or (path empty) a drawn keyword card that fills the same slot."""
    return {"type": "image", "path": str(path or ""), "card": card}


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
    rule_blocks = [panel("ANSWER", f"{LETTERS[ci]}. {opts[ci]}", tone="good", compact=True),
                   panel("RULE", item["rule"], tone="accent")]
    rule_clips = explain_clips(f"i{i}.rule", item["rule"], "Here's the rule.")
    if item.get("explain"):
        rule_blocks.append(panel("WHY", item["explain"], compact=True))
        rule_clips += explain_clips(f"i{i}.explain", item["explain"])
    return [
        StepSpec(i, "question", "content", [qpanel, options_block(opts, follow_focus=True)],
                 clips, cover=True),
        StepSpec(i, "think", "think", [qpanel, options_block(opts)], [], think=THINK_SEC),
        StepSpec(i, "answer", "content", [qpanel, options_block(opts, correct=ci)],
                 two_part(f"i{i}.ans", f"The correct answer is {LETTERS[ci]}.", f"{speak(opts[ci])}.")),
        StepSpec(i, "rule", "content", rule_blocks, rule_clips),
        StepSpec(i, "example", "content",
                 [panel("ANSWER", f"{LETTERS[ci]}. {opts[ci]}", tone="good", compact=True),
                  panel("EXAMPLE", item["example"])],
                 two_part(f"i{i}.ex", "For example.", speak(item['example']))),
    ]


def _fix(item: dict, i: int) -> list:
    wrong, right = item["wrong"], item["correct"]
    wrong_p = panel("FIND THE MISTAKE", wrong, tone="bad")
    return [
        StepSpec(i, "wrong", "content", [wrong_p],
                 two_part(f"i{i}.wrong", "Find the mistake.", speak(wrong), PROMPTER)),
        StepSpec(i, "think", "think", [wrong_p], [], think=THINK_SEC),
        StepSpec(i, "correct", "content",
                 [panel("INCORRECT", wrong, tone="bad", dim=True, strike=True),
                  panel("CORRECT", right, tone="good")],
                 two_part(f"i{i}.right", "The correct sentence is.", speak(right)),
                 cover=True),
        StepSpec(i, "reason", "content",
                 [panel("CORRECT", right, tone="good", compact=True),
                  panel("WHY", item.get("explain") or item["reason"], tone="accent")],
                 explain_clips(f"i{i}.reason", item.get("explain") or item["reason"], "Here's why.")),
        StepSpec(i, "example", "content",
                 [panel("CORRECT", right, tone="good", compact=True),
                  panel("EXAMPLE", item["example"])],
                 two_part(f"i{i}.ex", "For example.", speak(item['example']))),
    ]


def _image_blocks(image) -> list:
    if not image:
        return []
    if isinstance(image, dict):                       # drawn card for a photo-less item
        return [image_block("", image["card"])]
    return [image_block(image)]


def _phrasal(item: dict, i: int, image) -> list:
    phrase = f"{item['verb']} {item['particle']}"
    img = _image_blocks(image)
    term = term_block(phrase, "PHRASAL VERB", particle=item["particle"])
    small = term_block(phrase, "PHRASAL VERB", small=True, particle=item["particle"])
    ex1, ex2 = item["examples"]
    meaning = panel("MEANING", item["meaning"], tone="accent")
    hl = highlights(item["verb"], item["particle"])
    return [
        StepSpec(i, "term", "content", img + [term],
                 [ClipSpec(f"i{i}.term", speak(phrase), PROMPTER)]),
        StepSpec(i, "meaning", "content", img + [term, meaning],
                 two_part(f"i{i}.meaning", f"{speak(phrase)}.", f"It means, {speak(item['meaning'])}.",
                          style="explain"),
                 cover=True),
        StepSpec(i, "example1", "content", img + [small, panel("EXAMPLE 1", ex1, hl=hl)],
                 [ClipSpec(f"i{i}.ex1", speak(ex1), NARRATOR)]),
        StepSpec(i, "example2", "content",
                 img + [small, panel("EXAMPLE 1", ex1, dim=True), panel("EXAMPLE 2", ex2, hl=hl)],
                 [ClipSpec(f"i{i}.ex2", speak(ex2), NARRATOR)]),
    ]


def _preposition(item: dict, i: int, image) -> list:
    word = item["preposition"]
    img = _image_blocks(image)
    if diagram.supports(word):
        if img:
            img = [{**img[0], "demo": word}]              # photo + animated inset
        else:
            img = [{**image_block("", word), "demo": word}]
    term = term_block(word, "PREPOSITION")
    small = term_block(word, "PREPOSITION", small=True)
    return [
        StepSpec(i, "term", "content", img + [term],
                 [ClipSpec(f"i{i}.term", speak(word), PROMPTER)]),
        StepSpec(i, "meaning", "content",
                 img + [term, connector_block(), panel("MEANING", item["meaning"], tone="accent")],
                 two_part(f"i{i}.meaning", f"{speak(word)}.", f"It means, {speak(item['meaning'])}.",
                          style="explain"),
                 cover=True),
        StepSpec(i, "example", "content",
                 img + [small, panel("EXAMPLE", item["example"], hl=highlights("", word))],
                 two_part(f"i{i}.ex", "For example.", speak(item['example']))),
    ]


MAX_BUBBLES = 4          # older turns scroll away so long dialogues still fit the screen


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
                   for j, u in enumerate(turns[:k + 1])][-MAX_BUBBLES:]
        said = f"{t['speaker']}. {speak(t['text'])}" if name_speakers else speak(t["text"])
        steps.append(StepSpec(i, f"turn{k}", "content",
                              [panel("SCENARIO", item["scenario"], compact=True)] + bubbles,
                              [ClipSpec(f"i{i}.turn{k}", said, role)],
                              cover=(k == min(1, len(turns) - 1))))
    steps.append(StepSpec(i, "key", "content",
                          [panel("SCENARIO", item["scenario"], compact=True),
                           panel("KEY PHRASE", item["key_phrase"], tone="good")],
                          two_part(f"i{i}.key", "Key phrase.", speak(item['key_phrase']))))
    return steps


def _extras(mode: str, item: dict, i: int) -> list:
    """Optional explain / tip / common_mistake / contrast steps (items without them: none)."""
    fields = list(EXTRA_FIELDS)
    if mode not in ("grammar_quiz", "fix_mistake"):       # those two show `explain` with the rule
        fields.insert(0, ("explain", "WHY", "", "accent"))
    head = {"grammar_quiz": lambda: item["options"][item["correct_index"]],
            "fix_mistake": lambda: item["correct"],
            "phrasal_verbs": lambda: f"{item['verb']} {item['particle']}",
            "prepositions": lambda: item["preposition"],
            "dialogue": lambda: item["key_phrase"]}[mode]()
    return [StepSpec(i, key, "content",
                     [panel("REMEMBER", head, tone="good", compact=True),
                      panel(label, item[key], tone=tone)],
                     explain_clips(f"i{i}.x_{key}", item[key], lead))
            for key, label, lead, tone in fields if item.get(key)]


def plan_item(mode: str, item: dict, index: int, image=None, name_speakers: bool = False) -> list:
    return _base_plan(mode, item, index, image, name_speakers) + _extras(mode, item, index)


def _base_plan(mode: str, item: dict, index: int, image=None, name_speakers: bool = False) -> list:
    if mode == "grammar_quiz":
        return _grammar(item, index)
    if mode == "fix_mistake":
        return _fix(item, index)
    if mode == "phrasal_verbs":
        return _phrasal(item, index, image)
    if mode == "prepositions":
        return _preposition(item, index, image)
    if mode == "dialogue":
        return _dialogue(item, index, name_speakers)
    raise E.WCError(E.SELECTION_BAD, f"unknown short mode: {mode}", "plan")


def plan_video(mode: str, items: list, settings=None, images: dict | None = None) -> list:
    """Full step list: intro, every item, outro. `images` maps item id -> prepared image path."""
    images = images or {}
    lines = hook_lines(mode, len(items))
    hook = " ".join(str(items[0].get("hook") or "").split()) if items else ""
    if hook and len(hook) <= 60 and hook.isascii():
        lines = [lines[0], hook]
    steps = [StepSpec(None, "intro", "intro", [hero_block(lines)],
                      [ClipSpec("intro", speak(lines[0]).rstrip(".!?") + ".", PROMPTER),
                       ClipSpec("intro.1", speak(lines[1]), PROMPTER, pause=0.65)])]
    name_speakers = not voices_distinct(settings)
    for i, item in enumerate(items):
        image = images.get(item["id"])
        if mode == "phrasal_verbs" and images and not image:      # never mix photo / no-photo layouts
            image = {"card": f"{item['verb']} {item['particle']}"}
        steps += plan_item(mode, item, i, image, name_speakers)
    out_lines, spoken = outro_lines(mode, settings)
    handle = getattr(settings, "channel_handle", "") if settings is not None else ""
    name = C.spoken_channel_name(settings) if settings is not None else ""
    shown_say = spoken.replace(f"follow {name},", f"follow {handle},") if name and handle else spoken
    steps.append(StepSpec(None, "outro", "outro", [hero_block(out_lines), follow_block(handle)],
                          [ClipSpec("outro", speak(spoken), PROMPTER, caption=shown_say)]))
    pause = float(getattr(settings, "explain_pause", 0.3))
    for s in steps:
        for c in s.clips:
            if c.style == "explain" and c.pause is None:
                c.pause = pause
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
