"""Model-agnostic game-side pipeline: detector -> post-processing -> event tracker.

    audio --Detector--> Decision(t, t_emit, p) --PhasePostProcessor(expected)--> phase
          --BreathTracker--> debounced phase / breath events (protocol v1)

Every detector gets the same treatment, so a game, the bridge and the evaluator can swap
detectors without touching anything else.

Post-processing rules (`make_post`):
  none / argmax : argmax of p (no game context)
  thr03         : Breeze 2 threshold rule (exhale >= 0.3 first, then inhale), no hold
  breeze        : thr03 + Breeze 2's 300 ms exhale hold
  botb          : Breath of the Bow: x1.3 / x0.85 bias towards the expected phase + prototypes
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .detectors.base import Decision, Detector
from .events import BreathTracker
from .phases import Phase
from .postprocess import PhasePostProcessor, PostProcConfig

RULES = ("argmax", "thr03", "breeze", "botb")


def make_post(rule: str, **overrides) -> PhasePostProcessor | None:
    if rule in ("none", "argmax"):
        return None
    cfgs = {
        "thr03": dict(use_bias=False, use_prototypes=False, decision="threshold"),
        "breeze": dict(use_bias=False, use_prototypes=False, decision="threshold", exhale_hold_s=0.3),
        "botb": {},
    }
    if rule not in cfgs:
        raise ValueError(f"unknown rule {rule!r} ({' | '.join(RULES)})")
    return PhasePostProcessor(PostProcConfig(**{**cfgs[rule], **overrides}))


@dataclass
class Step:
    decision: Decision
    phase: Phase                 # after post-processing
    expected: Phase | None       # what the game expected at decision.t
    events: list = field(default_factory=list)

    @property
    def t(self) -> float:
        return self.decision.t


class BreathPipeline:
    def __init__(self, detector: Detector, post: PhasePostProcessor | None = None,
                 expected_fn: Callable[[float], Phase | None] | None = None,
                 tracker: BreathTracker | None = None):
        """expected_fn(t) -> the phase the game expects at stream time t (None if it has no
        opinion). It is asked about decision.t, the moment the decision describes, so a
        detector's lag is compensated for automatically."""
        self.detector, self.post, self.expected_fn, self.tracker = detector, post, expected_fn, tracker
        self.sample_rate = detector.sample_rate

    def reset(self) -> None:
        self.detector.reset()
        if self.post is not None:
            self.post.reset()

    def push(self, chunk: np.ndarray, level_db: float | None = None) -> list[Step]:
        steps = []
        for d in self.detector.push(chunk):
            expected = self.expected_fn(d.t) if self.expected_fn else None
            phase = d.raw if self.post is None else self.post.step(d.p, expected, d.t)
            events = (self.tracker.update(d.t, phase, float(np.max(d.p)), level_db)
                      if self.tracker is not None else [])
            steps.append(Step(d, phase, expected, events))
        return steps
