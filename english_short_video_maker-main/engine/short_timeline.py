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

LEAD_IN = 0.35        # silence at the start of a step: the reveal animation plays first
CLIP_GAP = 0.20       # silence between two clips of one step
TAIL = 0.45           # hold after the last clip of a step
MIN_STEP = 1.2
TRANSITION = 0.25     # visual cross-fade into a step (does not change timing)
INTRO_TAIL = 0.55
OUTRO_TAIL = 1.2
OUTRO_MIN = 4.0
SFX_PREROLL = 0.12
POST_CORRECT_TAIL = 1.25

# steps that reveal something: a short "pop" sound plays with them
REVEAL_KEYS = {"answer", "correct", "meaning", "key"}


@dataclass
class ClipTime:
    key: str
    text: str
    role: str
    slow: bool
    start: float          # absolute seconds
    duration: float       # real audio duration
    focus: object = None
    show_subtitle: bool = False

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
        """(absolute_time, kind, key); reveal SFX finish before the visual/voice reveal."""
        from . import sfx
        ev_list = []
        first_of_item = set()
        for ev in self.events:
            if ev.kind == "think":
                # Ticks occur only in the silent countdown, away from its endpoints.
                for k in range(int(ev.think)):
                    ev_list.append((ev.start + 0.45 + k * 1.0, "sfx", "tick"))
            else:
                is_first = ev.item is not None and ev.item not in first_of_item
                if is_first:
                    first_of_item.add(ev.item)
                    # Short pre-reveal pop; whoosh is reserved for silent transitions.
                    ev_list.append((max(0.0, ev.start - SFX_PREROLL), "sfx", "pop"))
                elif ev.key in REVEAL_KEYS:
                    if self.mode in ("grammar_quiz", "fix_mistake") and ev.key in ("answer", "correct"):
                        ev_list.append((max(0.0, ev.start - SFX_PREROLL), "sfx", "pop"))
                        clip_end = max((c.end for c in ev.clips), default=ev.start)
                        ev_list.append((clip_end + 0.04, "sfx", "ding"))
                    else:
                        ev_list.append((max(0.0, ev.start - SFX_PREROLL), "sfx", "pop"))
                elif ev.kind == "outro":
                    ev_list.append((max(0.0, ev.start - SFX_PREROLL), "sfx", "pop"))
            for c in ev.clips:
                ev_list.append((c.start, "voice", c.key))
        ev_list.sort(key=lambda e: (e[0], e[1] == "voice"))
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


def build_short_timeline(mode: str, steps: list, durations: dict, fps: int = C.FPS) -> ShortTimeline:
    """Steps + real clip durations. FPS is local to short modes; legacy mode remains 30."""
    if isinstance(fps, bool) or str(fps).strip() not in ("30", "60"):
        raise E.WCError(E.SELECTION_BAD, "short fps must be 30 or 60", "timeline")
    tl = ShortTimeline(mode, fps=int(fps))
    t = 0.0
    for s in steps:
        t0 = t
        clips = []
        if s.clips:
            cur = t0 + LEAD_IN
            for c in s.clips:
                d = durations.get(c.key)
                if d is None or d <= 0.05:
                    raise E.WCError(E.TTS_FAILED,
                                    f"no usable voice clip for '{c.key}' (duration {d})", "timeline")
                from .short_lesson import displayed_texts, subtitle_needed
                clips.append(ClipTime(c.key, c.text, c.role, c.slow, cur, float(d), c.focus,
                                      subtitle_needed(c.text, displayed_texts(s))))
                cur += d + CLIP_GAP
            voice_end = clips[-1].end
            tail = {"intro": INTRO_TAIL, "outro": OUTRO_TAIL}.get(s.kind, TAIL)
            if mode in ("grammar_quiz", "fix_mistake") and s.key in ("answer", "correct"):
                tail = max(tail, POST_CORRECT_TAIL)
            dur = max(MIN_STEP, voice_end - t0 + tail)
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
    from . import sfx
    voices = [(c.start, c.end, c.key) for c in tl.clips()]
    think_ranges = [(ev.start, ev.end) for ev in tl.events if ev.kind == "think"]
    for when, kind, key in tl.audio_events():
        if kind != "sfx":
            continue
        duration = sfx.DURATIONS.get(key, 0.0)
        if when < -1e-6 or when + duration > tl.total + 1e-6:
            problems.append(f"SFX {key} leaves the timeline")
        if key == "tick" and not any(a - 1e-6 <= when and when + duration <= b + 1e-6
                                      for a, b in think_ranges):
            problems.append("tick SFX is outside a silent countdown")
        for start, end, voice_key in voices:
            if when < end - 1e-6 and when + duration > start + 1e-6:
                problems.append(f"SFX {key} overlaps voice clip {voice_key}")
            if start <= when < start + 0.2:
                problems.append(f"SFX {key} starts inside first 0.2s of voice clip {voice_key}")
    return problems
