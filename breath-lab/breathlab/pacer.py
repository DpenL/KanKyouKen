"""Breathing patterns ("pacer") and the 28-day schedule from Breath of the Bow, Appendix A.

Pattern notation (Appendix A): "x-x" = inhale-exhale, "x-x-x" = inhale-hold-exhale,
"x-x-x-x" = inhale-hold-exhale-hold, in seconds. Holds map to Phase.NONE for detection.
"""

from __future__ import annotations

from dataclasses import dataclass

from .phases import Phase


@dataclass(frozen=True)
class BreathPattern:
    inhale: float
    hold_in: float
    exhale: float
    hold_out: float = 0.0

    @classmethod
    def parse(cls, s: str) -> "BreathPattern":
        v = [float(x) for x in s.split("-")]
        if len(v) == 2:
            return cls(v[0], 0.0, v[1], 0.0)
        if len(v) == 3:
            return cls(v[0], v[1], v[2], 0.0)
        if len(v) == 4:
            return cls(*v)
        raise ValueError(f"bad pattern {s!r}")

    @property
    def segments(self) -> list[tuple[str, Phase, float]]:
        segs = [
            ("inhale", Phase.INHALE, self.inhale),
            ("hold_in", Phase.NONE, self.hold_in),
            ("exhale", Phase.EXHALE, self.exhale),
            ("hold_out", Phase.NONE, self.hold_out),
        ]
        return [s for s in segs if s[2] > 0]

    @property
    def cycle(self) -> float:
        return self.inhale + self.hold_in + self.exhale + self.hold_out

    def at(self, t: float) -> tuple[str, Phase, float]:
        """(segment name, expected detection phase, progress 0..1 within segment) at time t>=0."""
        tc = t % self.cycle
        for name, ph, dur in self.segments:
            if tc < dur:
                return name, ph, tc / dur
            tc -= dur
        name, ph, _ = self.segments[-1]
        return name, ph, 1.0

    def bubble_size(self, t: float) -> float:
        """Breath-indicator bubble in [0,1]: grows on inhale, holds, shrinks on exhale."""
        name, _, prog = self.at(t)
        return {"inhale": prog, "hold_in": 1.0, "exhale": 1.0 - prog, "hold_out": 0.0}[name]


@dataclass(frozen=True)
class LevelSpec:
    day: int
    pattern: str
    targets: int
    season: str
    time: str
    in_7day_playtest: bool = False


# Appendix A, Table 1 (verbatim)
SCHEDULE_28 = [
    LevelSpec(1, "4-4", 3, "Summer", "Morning", True),
    LevelSpec(2, "4-4", 2, "Summer", "Midday"),
    LevelSpec(3, "5-5", 3, "Summer", "Evening", True),
    LevelSpec(4, "5.5-5.5", 3, "Summer", "Dusk", True),
    LevelSpec(5, "5.5-5.5", 4, "Summer", "Night"),
    LevelSpec(6, "4-6", 2, "Summer", "Midnight", True),
    LevelSpec(7, "4-6", 3, "Summer", "Dawn"),
    LevelSpec(8, "4-7", 3, "Autumn", "Morning", True),
    LevelSpec(9, "4-7", 2, "Autumn", "Midday"),
    LevelSpec(10, "4-8", 4, "Autumn", "Evening"),
    LevelSpec(11, "4-8", 3, "Autumn", "Dusk"),
    LevelSpec(12, "4-8", 2, "Autumn", "Night"),
    LevelSpec(13, "5.5-5.5", 3, "Autumn", "Midnight"),
    LevelSpec(14, "5-5-5", 4, "Autumn", "Dawn"),
    LevelSpec(15, "5-5-5", 3, "Winter", "Morning"),
    LevelSpec(16, "4-8", 3, "Winter", "Midday"),
    LevelSpec(17, "5-5-5", 2, "Winter", "Evening"),
    LevelSpec(18, "5.5-5.5", 3, "Winter", "Dusk"),
    LevelSpec(19, "6-6-6", 3, "Winter", "Night"),
    LevelSpec(20, "6-6-6", 3, "Winter", "Midnight"),
    LevelSpec(21, "4-8", 3, "Winter", "Dawn"),
    LevelSpec(22, "4-4-4-4", 3, "Spring", "Morning", True),
    LevelSpec(23, "4-4-4-4", 4, "Spring", "Midday"),
    LevelSpec(24, "5.5-5.5", 2, "Spring", "Evening"),
    LevelSpec(25, "5.5-5.5", 2, "Spring", "Dusk"),
    LevelSpec(26, "4-4-4-4", 3, "Spring", "Night", True),
    LevelSpec(27, "4-4-4-4", 3, "Spring", "Midnight"),
    LevelSpec(28, "4-4-4-4", 3, "Spring", "Dawn"),
]
