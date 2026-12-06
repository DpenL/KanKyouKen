"""Streaming breathing-phase detector: feed audio chunks of any size, get phase frames.

Time is derived purely from the number of samples received, so file playback,
simulation and live microphone behave identically (and deterministically).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from .audio import SR, WINDOW_SAMPLES, to_yamnet_input
from .head import DenseHead
from .phases import Phase
from .postprocess import PhasePostProcessor


@dataclass
class Frame:
    t: float               # stream time the decision refers to (s)
    p_raw: np.ndarray      # head probabilities (inhale, exhale, none)
    raw: Phase             # argmax of p_raw
    phase: Phase           # post-processed decision
    expected: Phase | None


class BreathDetector:
    def __init__(
        self,
        embedder,
        head: DenseHead,
        post: PhasePostProcessor,
        expected_fn: Callable[[float], Phase | None] | None = None,
        hop_s: float = 0.25,
        latency_compensation: bool = True,
        input_s: float = WINDOW_SAMPLES / SR,
    ):
        """latency_compensation: a 0.975 s window describes the past ~1 s, so compare it to
        the pacer phase at the window *centre* (t - 0.49 s) instead of 'now'.
        Not mentioned in the paper; switchable for comparison.
        input_s: audio per decision. 0.975 = Breath of the Bow as written; 0.195 = Breeze 2
        (snippet tiled x5 to fill YAMNet's input -> ~5x lower detection latency)."""
        self.embedder, self.head, self.post = embedder, head, post
        self.expected_fn = expected_fn
        self.hop = int(round(hop_s * SR))
        self.win = min(WINDOW_SAMPLES, int(round(input_s * SR)))
        self.latency_compensation = latency_compensation
        self.reset()

    def reset(self) -> None:
        self._buf = np.zeros(0, np.float32)
        self._n = 0                 # total samples received
        self._next_at = self.win
        self.post.reset()

    def push(self, chunk_16k: np.ndarray) -> list[Frame]:
        self._buf = np.concatenate([self._buf, np.asarray(chunk_16k, np.float32)])
        self._n += len(chunk_16k)
        frames = []
        while self._n >= self._next_at:
            end = len(self._buf) - (self._n - self._next_at)
            w = to_yamnet_input(self._buf[end - self.win:end])
            t_end = self._next_at / SR
            t = t_end - self.win / SR / 2 if self.latency_compensation else t_end
            expected = self.expected_fn(t) if self.expected_fn else None
            p = self.head.predict_proba(self.embedder.embed_window(w))
            phase = self.post.step(p, expected, t)
            frames.append(Frame(t, p, Phase(int(np.argmax(p))), phase, expected))
            self._next_at += self.hop
        keep = WINDOW_SAMPLES + self.hop
        if len(self._buf) > keep:
            self._buf = self._buf[-keep:]
        return frames
