"""Common interface for breathing-phase detectors.

A detector turns a stream of audio into `Decision`s: a probability vector over
(inhale, exhale, none) for a moment in the stream. It knows nothing about games,
pacers or post-processing; those live in `breathlab.pipeline`, so every detector
gets the same game-side treatment and the same evaluation.

To add a detector, subclass `WindowedDetector` (buffering, hop timing and lag are
handled for you; implement `predict(window)`), or subclass `Detector` and implement
`push` yourself. Register it in `registry.py`, or load it without editing this
package with the spec "py:your.module:YourClass,key=value".
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..phases import Phase


@dataclass
class Decision:
    t: float            # stream time (s) the decision describes
    t_emit: float       # stream time (s) of the newest audio it used, i.e. when it became available
    p: np.ndarray       # probabilities in Phase order: (inhale, exhale, none)

    @property
    def raw(self) -> Phase:
        return Phase(int(np.argmax(self.p)))

    @property
    def lag(self) -> float:
        return self.t_emit - self.t


class Detector:
    """Base class. Subclasses set the class attributes and implement push/reset."""

    name: str = "detector"
    sample_rate: int = 16_000     # audio the detector expects (mono float32 in [-1, 1])
    hop_s: float = 0.2            # one decision per hop
    lag_s: float = 0.0            # how far back (s) a decision's moment is from its newest audio

    def reset(self) -> None:
        raise NotImplementedError

    def push(self, chunk: np.ndarray) -> list[Decision]:
        raise NotImplementedError

    def describe(self) -> dict:
        """Settings worth logging next to results (sent in the bridge's hello message)."""
        return {"name": self.name, "sample_rate": self.sample_rate, "hop_s": self.hop_s, "lag_s": self.lag_s}


class WindowedDetector(Detector):
    """Buffers audio and calls `predict` on the last `context_s` seconds every `hop_s`.

    Decisions are emitted at multiples of hop_s once `min_context_s` of audio has arrived
    (with a shorter, growing window until `context_s` is reached). Stream time comes only
    from the number of samples received, so file playback, tests and live audio behave
    the same.
    """

    context_s: float = 1.0        # audio given to predict()
    min_context_s: float = 1.0    # first decision only once this much audio exists

    def __init__(self):
        self.reset()

    def predict(self, window: np.ndarray) -> np.ndarray:
        """Return p(inhale, exhale, none) for the newest audio in `window`."""
        raise NotImplementedError

    def reset(self) -> None:
        self._buf = np.zeros(0, np.float32)
        self._n = 0
        hop = int(round(self.hop_s * self.sample_rate))
        first = int(round(self.min_context_s * self.sample_rate))
        self._hop = hop
        self._next_at = int(np.ceil(first / hop)) * hop

    def push(self, chunk: np.ndarray) -> list[Decision]:
        chunk = np.asarray(chunk, np.float32).reshape(-1)
        self._buf = np.concatenate([self._buf, chunk])
        self._n += len(chunk)
        ctx = int(round(self.context_s * self.sample_rate))
        out = []
        while self._n >= self._next_at:
            end = len(self._buf) - (self._n - self._next_at)
            w = self._buf[max(0, end - ctx):end]
            t_emit = self._next_at / self.sample_rate
            out.append(Decision(t_emit - self.lag_s, t_emit, np.asarray(self.predict(w), float)))
            self._next_at += self._hop
        keep = ctx + self._hop + len(chunk)
        if len(self._buf) > keep:
            self._buf = self._buf[-keep:]
        return out

    def describe(self) -> dict:
        return {**super().describe(), "context_s": self.context_s, "min_context_s": self.min_context_s}
