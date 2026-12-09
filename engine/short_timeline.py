"""Timeline for the short learning modes.

Every time is derived from the REAL duration of the generated voice clips. The only
silent time in a video is (a) the fixed padding around a step and (b) the explicit
"your turn" pause of the quiz-style modes, which is displayed as a countdown.

`ShortEvent` / `ShortTimeline.add_event(key, text, duration)` are kept for backward
compatibility with the first short-mode prototype; the production pipeline uses
`build_short_timeline`.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import config as C
from . import errors as E
from . import short_lesson as SL

LEAD_IN = 0.70        # silence at the start of a step: the reveal animation plays first
CLIP_GAP = 0.28       # silence between two clips of one step
TAIL = 0.65           # hold after the last clip of a step (time to read)
ITEM_BREATH = 0.45    # extra hold before the next lesson item starts
MIN_STEP = 1.2
TRANSITION = 0.25     # visual cross-fade into a step (does not change timing)
INTRO_TAIL = 0.80
OUTRO_TAIL = 1.2
OUTRO_MIN = 4.0

# steps that reveal something: a short "pop" sound plays with them
REVEAL_KEYS = {"answer", "correct", "meaning", "key"}
QUIZ_MODES = {"grammar_quiz", "fix_mistake"}
SFX_PRE = 0.12            # effects start this long before the visual reveal
VOICE_ONSET = 0.20        # no effect may sound inside the first 0.2 s of a voice clip
SFX_LEN = {"whoosh": 0.38, "tick": 0.12, "pop": 0.14, "correct": 0.5,
           "click": 0.07, "bubble": 0.13, "riser": 0.42}


@dataclass
class ClipTime:
    key: str
    text: str
    role: str
    slow: bool
    start: float          # absolute seconds
    duration: float       # real audio duration
    focus: object = None
    sub: str = ""         # subtitle: narration that is not already on screen

    @property
    def end(self) -> float:
        return self.start + self.duration


@dataclass
class ShortEvent:
    key: str
    text: str
    start: float
    end: float
    kind: str = "text"
    item: int | None = None
    uid: str = ""
    blocks: list = field(default_factory=list)
    clips: list = field(default_factory=list)
    think: float = 0.0
    cover: bool = False
    end_focus: object = None

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class ShortTimeline:
    mode: str
    events: list = field(default_factory=list)
    total: float = 0.0
    fps: int = C.FPS
    envelope: list = field(default_factory=list)     # per-frame voice loudness (presenter mouth)
    mascot: bool = True

    # ---- legacy API (first prototype)
    def add_event(self, key: str, text: str, duration: float) -> None:
        start = self.total
        self.events.append(ShortEvent(key, text, start, start + duration))
        self.total += duration

    @property
    def words(self):
        return self.events

    # ---- helpers
    def frames(self) -> int:
        return int(round(self.total * self.fps))

    def step_index_at(self, t: float) -> int:
        for i, ev in enumerate(self.events):
            if ev.start <= t < ev.end:
                return i
        return len(self.events) - 1

    def step_at(self, t: float) -> ShortEvent:
        return self.events[self.step_index_at(t)]

    @staticmethod
    def focus_at(ev: ShortEvent, t: float):
        """Which part of the step is highlighted at absolute time t (None = nothing).
        The highlight of a clip stays until the next clip starts, so it never flickers."""
        if not ev.clips or t < ev.clips[0].start:
            return None
        if t >= ev.clips[-1].end:
            return ev.end_focus
        cur = None
        for c in ev.clips:
            if c.start <= t:
                cur = c.focus
        return cur

    def clips(self) -> list:
        return [c for ev in self.events for c in ev.clips]

    def item_ranges(self) -> dict:
        """item index -> (start, end) in seconds."""
        out: dict = {}
        for ev in self.events:
            if ev.item is None:
                continue
            a, b = out.get(ev.item, (ev.start, ev.end))
            out[ev.item] = (min(a, ev.start), max(b, ev.end))
        return out

    def audio_events(self) -> list:
        """(absolute_time, kind, key): kind 'voice' keys are clip keys; kind 'sfx' keys are
        sfx.make_all() names. Reveal sounds are short pops, so they never cover the voice."""
        ev_list = []
        first_of_item = set()
        for ev in self.events:
            before = max(0.0, ev.start - SFX_PRE)
            if ev.kind in ("intro", "outro"):
                ev_list.append((before, "sfx", "pop"))
            elif ev.kind == "think":
                for k in range(int(ev.think)):                 # silent countdown only
                    ev_list.append((ev.start + k * 1.0, "sfx", "tick"))
                ev_list.append((ev.end - SFX_LEN["riser"] - 0.02, "sfx", "riser"))
            else:
                if ev.item is not None and ev.item not in first_of_item:
                    first_of_item.add(ev.item)
                    ev_list.append((before, "sfx", "whoosh"))
                elif ev.key in REVEAL_KEYS:
                    ev_list.append((before, "sfx", "pop"))
                else:                                          # every other new card gets a tap
                    ev_list.append((before, "sfx", "bubble" if ev.key.startswith("turn") else "click"))
                for c in ev.clips[1:]:                         # answer options pop in one by one
                    if isinstance(c.focus, int):
                        ev_list.append((c.start - SFX_LEN["bubble"] - 0.02, "sfx", "bubble"))
                if self.mode in QUIZ_MODES and ev.key in ("answer", "correct") and ev.clips:
                    ev_list.append((ev.clips[-1].end + 0.05, "sfx", "correct"))
            for c in ev.clips:
                ev_list.append((c.start, "voice", c.key))
        ev_list.sort(key=lambda e: e[0])
        return ev_list

    def key_times(self) -> list:
        """(label, time) pairs for the contact sheet: one late frame of every step."""
        out = []
        for ev in self.events:
            if ev.kind == "think":
                continue
            out.append((ev.uid or ev.key, max(ev.start, ev.end - max(0.12, 0.25 * ev.duration))))
        return out

    def cover_time(self) -> float:
        """Late frame of the first step flagged as cover (falls back to the second step)."""
        for ev in self.events:
            if ev.cover:
                return max(ev.start, ev.end - 0.12)
        ev = self.events[1] if len(self.events) > 1 else self.events[0]
        return max(ev.start, ev.end - 0.12)


def build_short_timeline(mode: str, steps: list, durations: dict, fps: int | None = None,
                         subtitles: bool = True) -> ShortTimeline:
    """Steps (short_lesson.StepSpec) + real clip durations (clip key -> seconds)."""
    tl = ShortTimeline(mode, fps=int(fps or C.FPS))
    t = 0.0
    for n, s in enumerate(steps):
        t0 = t
        clips = []
        if s.clips:
            cur = t0 + LEAD_IN
            for c in s.clips:
                if clips:
                    cur = clips[-1].end + (CLIP_GAP if c.pause is None else c.pause)
                d = durations.get(c.key)
                if d is None or d <= 0.05:
                    raise E.WCError(E.TTS_FAILED,
                                    f"no usable voice clip for '{c.key}' (duration {d})", "timeline")
                clips.append(ClipTime(c.key, c.text, c.role, c.slow, cur, float(d), c.focus,
                                      SL.subtitle_for(s, c) if subtitles else ""))
            voice_end = clips[-1].end
            tail = {"intro": INTRO_TAIL, "outro": OUTRO_TAIL}.get(s.kind, TAIL)
            dur = max(MIN_STEP, voice_end - t0 + tail)
            if s.item is not None and n + 1 < len(steps) and steps[n + 1].item != s.item:
                dur += ITEM_BREATH
            if s.kind == "outro":
                dur = max(OUTRO_MIN, dur)
        elif s.think > 0:
            dur = float(s.think)
        else:
            raise E.WCError(E.RENDER_FAILED, f"step {s.uid} has neither narration nor a pause", "timeline")
        text = " ".join(c.text for c in clips)
        tl.events.append(ShortEvent(s.key, text, t0, t0 + dur, s.kind, s.item, s.uid, s.blocks,
                                    clips, s.think, s.cover, s.end_focus))
        t = t0 + dur
    # snap the total up to whole frames so audio and video lengths match exactly
    frames = int(-(-t * tl.fps // 1))
    total = frames / tl.fps
    tl.events[-1].end = total
    tl.total = total
    return tl


def validate_timeline(tl: ShortTimeline) -> list:
    """Return a list of problems (empty = consistent)."""
    problems = []
    if not tl.events:
        return ["timeline has no steps"]
    prev_end = 0.0
    for ev in tl.events:
        if abs(ev.start - prev_end) > 1e-6:
            problems.append(f"gap or overlap before step {ev.uid or ev.key}")
        if ev.end <= ev.start:
            problems.append(f"step {ev.uid or ev.key} has no duration")
        last = None
        for c in ev.clips:
            if c.start < ev.start - 1e-6 or c.end > ev.end + 1e-6:
                problems.append(f"clip {c.key} leaves its step")
            if last is not None and c.start < last - 1e-6:
                problems.append(f"clip {c.key} overlaps the previous clip")
            last = c.end
        prev_end = ev.end
    if abs(prev_end - tl.total) > 1e-6:
        problems.append("total does not equal the end of the last step")
    if abs(tl.total * tl.fps - round(tl.total * tl.fps)) > 1e-6:
        problems.append("total is not a whole number of frames")
    voices = tl.clips()
    for t, kind, key in tl.audio_events():
        if kind != "sfx":
            continue
        end = t + SFX_LEN[key]
        for c in voices:
            stop = c.end if key == "whoosh" else c.start + VOICE_ONSET
            if t < stop - 1e-6 and end > c.start + 1e-6:
                problems.append(f"sound '{key}' at {t:.2f}s overlaps the voice of {c.key}")
    return problems
