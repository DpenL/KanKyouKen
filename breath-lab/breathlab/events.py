"""Game-facing breath events, independent of how breathing is sensed.

Any source that yields (t, phase, confidence) samples (microphone classifier, belt
sensor, controller-on-belly, a fake pattern) goes through `BreathTracker`, which turns
the noisy per-frame stream into what a game needs:

  * a debounced current phase with the time it really started (back-dated),
  * `phase` events on each confirmed change, with the previous phase's duration,
  * `breath` events once per completed inhale->exhale cycle (durations, rate),
  * an optional loudness level, so a game can spot shouts (e.g. a kendo kiai)
    without any classifier.

All times are *stream* seconds (`t`) of the sample the decision describes. The bridge
(`scripts/serve.py`) adds a wall-clock estimate so a game can align events with
its own input timestamps (e.g. when a sword strike happened) after the fact.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .phases import Phase

PROTOCOL_VERSION = 1


@dataclass
class TrackerConfig:
    min_dwell_s: float = 0.2      # a new phase must persist this long before it is confirmed
    min_confidence: float = 0.0   # samples below this confidence count as "no change"
    max_cycle_s: float = 20.0     # longer gaps between inhales are not reported as a breath


@dataclass
class BreathTracker:
    cfg: TrackerConfig = field(default_factory=TrackerConfig)

    def __post_init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.phase: Phase = Phase.NONE
        self.phase_start: float | None = None
        self._cand: Phase | None = None
        self._cand_start = 0.0
        self._last_t = 0.0
        self._inhale: tuple[float, float] | None = None   # (start, duration) of last inhale
        self._exhale: tuple[float, float] | None = None   # of the exhale that followed it
        self._cycle_start: float | None = None

    def update(self, t: float, phase: Phase, confidence: float = 1.0,
               level_db: float | None = None) -> list[dict]:
        """Feed one sample; returns the events it triggers (possibly empty)."""
        phase = Phase(phase)
        events: list[dict] = []
        self._last_t = t
        if self.phase_start is None:
            self.phase_start = t
        if confidence < self.cfg.min_confidence or phase == self.phase:
            self._cand = None
            return events
        if self._cand != phase:
            self._cand, self._cand_start = phase, t
        if t - self._cand_start + 1e-9 >= self.cfg.min_dwell_s:
            events += self._confirm(phase, self._cand_start)
            self._cand = None
        return events

    def _confirm(self, new: Phase, start: float) -> list[dict]:
        prev, prev_start = self.phase, self.phase_start
        prev_dur = max(0.0, start - prev_start)
        events = [{"type": "phase", "t": round(start, 3), "phase": new.name.lower(),
                   "prev": prev.name.lower(), "prev_duration": round(prev_dur, 3)}]
        if prev == Phase.INHALE:
            self._inhale = (prev_start, prev_dur)
            self._exhale = None
        elif prev == Phase.EXHALE and self._inhale is not None:
            self._exhale = (prev_start, prev_dur)
        if new == Phase.INHALE:
            if (self._cycle_start is not None and self._inhale and self._exhale
                    and start - self._cycle_start <= self.cfg.max_cycle_s):
                cycle = start - self._cycle_start
                events.append({"type": "breath", "t": round(start, 3),
                               "inhale_s": round(self._inhale[1], 3), "exhale_s": round(self._exhale[1], 3),
                               "cycle_s": round(cycle, 3), "rate_bpm": round(60.0 / cycle, 2)})
            self._cycle_start = start
            self._inhale = self._exhale = None
        self.phase, self.phase_start = new, start
        return events

    def state(self) -> dict:
        return {"phase": self.phase.name.lower(),
                "phase_elapsed": round(self._last_t - (self._last_t if self.phase_start is None else self.phase_start), 3)}
