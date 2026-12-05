"""Audio I/O and framing. YAMNet expects mono float32 at 16 kHz in [-1, 1]."""

from __future__ import annotations

from math import gcd

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

SR = 16_000
WINDOW_SAMPLES = 15_600  # 0.975 s, YAMNet's native patch length (the paper's window)
WINDOW_SECONDS = WINDOW_SAMPLES / SR


def to_mono_16k(x: np.ndarray, sr: int) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if x.ndim == 2:
        x = x.mean(axis=1)
    if sr != SR:
        g = gcd(sr, SR)
        x = resample_poly(x, SR // g, sr // g).astype(np.float32)
    return x


def load_wav(path) -> np.ndarray:
    x, sr = sf.read(str(path), dtype="float32", always_2d=False)
    return to_mono_16k(x, sr)


def frame(x: np.ndarray, hop_samples: int, window: int = WINDOW_SAMPLES, pad_short: bool = True) -> np.ndarray:
    """Split into overlapping windows -> (n, window). Short clips are zero-padded to one window."""
    if len(x) < window:
        if not pad_short:
            return np.zeros((0, window), np.float32)
        x = np.pad(x, (0, window - len(x)))
    n = 1 + (len(x) - window) // hop_samples
    idx = np.arange(window)[None, :] + hop_samples * np.arange(n)[:, None]
    return x[idx].astype(np.float32)
