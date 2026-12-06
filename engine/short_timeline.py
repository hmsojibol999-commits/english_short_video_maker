"""Timeline for short modes (v2)."""
from dataclasses import dataclass, field

@dataclass
class ShortEvent:
    key: str
    text: str
    start: float
    end: float
    kind: str = "text"

@dataclass
class ShortTimeline:
    mode: str
    events: list[ShortEvent] = field(default_factory=list)
    total: float = 0.0
    
    def add_event(self, key: str, text: str, duration: float) -> None:
        start = self.total
        self.events.append(ShortEvent(key, text, start, start + duration))
        self.total += duration

    @property
    def words(self):
        # For backward compat with audio_events if needed
        return self.events
