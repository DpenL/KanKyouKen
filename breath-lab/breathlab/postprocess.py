"""Post-processing of the head's class probabilities.

Faithful to Breath of the Bow, sec. 4 (quoted):
  "The probabilities yielded from the inference are firstly biased towards the current
   expected phase, the probability coinciding with the expected phase is scaled by a
   factor of 1.3, while the other 2 probabilities are scaled with a factor 0.85. [...]
   The resulting vectors are stored in separate phase-specific buffers (inhale, exhale,
   non-breathing) with a maximum size of 50 samples, which are used to compute the
   moving-average vectors for each phase. Each new biased probability vector is then
   compared to these prototypes using squared distance and assigned to the phase with
   the smallest distance."

NOT specified in the paper, therefore exposed as options (ask the author):
  * store:       which buffer a new vector goes into. "assigned" = the phase it was
                 classified as (online nearest-centroid / self-training), "expected" =
                 the phase the pacer asked for (a per-user calibration).
  * cold start:  what the prototypes are before a buffer has data (here: one-hot).
  * renormalize: whether the biased vector is renormalised to sum 1 (text implies no).

From Breeze 2 (Lukic et al. 2022, full text), optional here:
  * decision="threshold": "threshold of 0.3 is applied first to exhalation and then to
    inhalation", otherwise non-breathing (used instead of argmax).
  * exhale_hold_s: "If an exhalation was detected, we used a delay of 300 ms, during which the
    heuristic set the detected phase to exhalation. Every time the model detected an
    exhalation, the heuristic reset the delay." Breeze 2 value: 0.3 s at ~30 Hz inference.
    Here it overrides any non-exhale decision within the window (not only NONE).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

from .phases import Phase


@dataclass
class PostProcConfig:
    bias_expected: float = 1.3
    bias_other: float = 0.85
    buffer_size: int = 50
    store: str = "assigned"  # "assigned" | "expected"
    renormalize: bool = False
    use_prototypes: bool = True  # False -> decide directly on the (biased) vector
    use_bias: bool = True
    decision: str = "argmax"  # "argmax" | "threshold" (Breeze 2), only when use_prototypes=False
    threshold: float = 0.3
    exhale_hold_s: float = 0.0


class PhasePostProcessor:
    def __init__(self, cfg: PostProcConfig | None = None):
        self.cfg = cfg or PostProcConfig()
        if self.cfg.store not in ("assigned", "expected"):
            raise ValueError("store must be 'assigned' or 'expected'")
        self.reset()

    def reset(self) -> None:
        self.buffers = [deque(maxlen=self.cfg.buffer_size) for _ in range(3)]
        self._last_exhale_t: float | None = None

    # --- pieces, public for testing / visualisation ---
    def bias(self, p: np.ndarray, expected: Phase | None) -> np.ndarray:
        p = np.asarray(p, dtype=np.float64)
        if expected is None or not self.cfg.use_bias:
            return p.copy()
        w = np.full(3, self.cfg.bias_other)
        w[int(expected)] = self.cfg.bias_expected
        q = p * w
        return q / q.sum() if self.cfg.renormalize else q

    def prototypes(self) -> np.ndarray:
        protos = np.eye(3)
        for k, buf in enumerate(self.buffers):
            if buf:
                protos[k] = np.mean(buf, axis=0)
        return protos

    # --- main entry ---
    def step(self, p: np.ndarray, expected: Phase | None, t: float = 0.0) -> Phase:
        q = self.bias(p, expected)
        if self.cfg.use_prototypes:
            d = ((self.prototypes() - q) ** 2).sum(axis=1)
            phase = Phase(int(np.argmin(d)))
        elif self.cfg.decision == "threshold":
            if q[Phase.EXHALE] >= self.cfg.threshold:
                phase = Phase.EXHALE
            elif q[Phase.INHALE] >= self.cfg.threshold:
                phase = Phase.INHALE
            else:
                phase = Phase.NONE
        else:
            phase = Phase(int(np.argmax(q)))

        target = phase if self.cfg.store == "assigned" or expected is None else expected
        self.buffers[int(target)].append(q)

        if self.cfg.exhale_hold_s > 0:
            if phase == Phase.EXHALE:
                self._last_exhale_t = t
            elif self._last_exhale_t is not None and t - self._last_exhale_t <= self.cfg.exhale_hold_s + 1e-9:
                phase = Phase.EXHALE
        return phase
