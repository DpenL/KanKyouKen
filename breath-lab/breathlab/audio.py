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


def to_yamnet_input(x: np.ndarray) -> np.ndarray:
    """Make a 15600-sample YAMNet input from audio of any length.

    * exactly 0.975 s -> unchanged (Breath of the Bow, as written)
    * shorter        -> tiled (repeated) to fill the window, as Breeze 2 does with
      0.195 s snippets (3120 samples x 5): "we then concatenated this snippet to arrive
      at the total input for YAMNet" (Lukic et al. 2022, Preprocessing)
    * longer         -> the last 15600 samples
    """
    x = np.asarray(x, np.float32)
    if len(x) >= WINDOW_SAMPLES:
        return x[-WINDOW_SAMPLES:]
    reps = int(np.ceil(WINDOW_SAMPLES / len(x)))
    return np.tile(x, reps)[:WINDOW_SAMPLES]


def resample(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if x.ndim == 2:
        x = x.mean(axis=1)
    if sr_in == sr_out:
        return x
    g = gcd(sr_in, sr_out)
    return resample_poly(x, sr_out // g, sr_in // g).astype(np.float32)


def load_wav_at(path, sr_out: int) -> np.ndarray:
    """Mono float32 at the sample rate a detector expects."""
    x, sr = sf.read(str(path), dtype="float32", always_2d=False)
    return resample(x, sr, sr_out)
