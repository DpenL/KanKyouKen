"""Focus-circle mechanic (Breath of the Bow, sec. 3.5).

Paper: the circle "begins large and contracts while they match the breathing pattern";
"the mechanic is lenient"; on release "a random position within the focus circle [is]
sampled". The paper gives no rates -> all numbers here are our assumptions.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .phases import Phase


@dataclass
class FocusConfig:
    r_start: float = 1.0
    r_min: float = 0.08            # ~ bullseye-sized when fully focused
    match_seconds_to_min: float = 16.0  # seconds of matched breathing to go r_start -> r_min
    regrow_per_s: float = 0.0      # 0 = lenient: mismatches never undo progress
    ignore_holds: bool = False     # True: holds neither shrink nor grow (silence is "free")


class FocusCircle:
    def __init__(self, cfg: FocusConfig | None = None):
        self.cfg = cfg or FocusConfig()
        self.r = self.cfg.r_start
        self.matched_s = 0.0
        self.total_s = 0.0

    @property
    def shrink_per_s(self) -> float:
        return (self.cfg.r_start - self.cfg.r_min) / self.cfg.match_seconds_to_min

    def update(self, dt: float, detected: Phase, expected: Phase) -> float:
        self.total_s += dt
        if self.cfg.ignore_holds and expected == Phase.NONE:
            return self.r
        if detected == expected:
            self.matched_s += dt
            self.r = max(self.cfg.r_min, self.r - self.shrink_per_s * dt)
        else:
            self.r = min(self.cfg.r_start, self.r + self.cfg.regrow_per_s * dt)
        return self.r

    @property
    def focused(self) -> bool:
        return self.r <= self.cfg.r_min + 1e-9

    def shoot(self, rng: np.random.Generator, target_radius: float = 0.1) -> tuple[np.ndarray, bool]:
        """Uniform point in the disk (sqrt for uniform area). Returns (xy, hit)."""
        ang = rng.uniform(0, 2 * np.pi)
        rad = self.r * np.sqrt(rng.uniform())
        xy = np.array([np.cos(ang), np.sin(ang)]) * rad
        return xy, bool(rad <= target_radius)
