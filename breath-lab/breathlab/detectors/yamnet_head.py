"""YAMNet embedding + small dense head: the Breath of the Bow / Breeze 2 detector family."""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from pathlib import Path

import numpy as np

from ..audio import SR, to_yamnet_input
from ..head import DenseHead
from .base import WindowedDetector


class CachedEmbedder:
    """Memoises YAMNet embeddings by window content, so several heads fed the same
    audio (evaluation, A/B in the bridge) pay for YAMNet once."""

    def __init__(self, embedder, max_items: int = 4096):
        self.embedder, self.max_items = embedder, max_items
        self._cache: OrderedDict[bytes, np.ndarray] = OrderedDict()
        self.hits = self.misses = 0

    def embed_window(self, w: np.ndarray) -> np.ndarray:
        key = hashlib.blake2b(np.ascontiguousarray(w, np.float32).tobytes(), digest_size=16).digest()
        e = self._cache.get(key)
        if e is not None:
            self.hits += 1
            self._cache.move_to_end(key)
            return e
        self.misses += 1
        e = self.embedder.embed_window(w)
        self._cache[key] = e
        if len(self._cache) > self.max_items:
            self._cache.popitem(last=False)
        return e


class YamnetHeadDetector(WindowedDetector):
    """Last `input_s` of 16 kHz audio -> (tiled to 0.975 s) -> YAMNet -> head -> p.

    input_s = 0.975: Breath of the Bow as written; 0.195: Breeze 2's tiled snippets.
    A decision describes the centre of its window (lag = input_s / 2).
    """

    sample_rate = SR

    def __init__(self, head: DenseHead, embedder, input_s: float | None = None, hop_s: float = 0.2,
                 name: str = "yamnet"):
        self.head, self.embedder, self.name = head, embedder, name
        self.input_s = float(input_s if input_s is not None else (head.input_s or 0.975))
        if head.input_s is not None and abs(head.input_s - self.input_s) > 1e-6:
            raise ValueError(f"{name}: head was trained on {head.input_s} s inputs, not {self.input_s} s")
        self.hop_s = hop_s
        self.context_s = self.min_context_s = self.input_s
        self.lag_s = self.input_s / 2
        super().__init__()

    def predict(self, window: np.ndarray) -> np.ndarray:
        return self.head.predict_proba(self.embedder.embed_window(to_yamnet_input(window)))

    def describe(self) -> dict:
        return {**super().describe(), "kind": "yamnet", "input_s": self.input_s,
                "activation": self.head.activation}


def resolve_head(ref: str, models_dir: Path) -> Path:
    """A head path, or a tag: models/head_<tag>.json, then models/head_all_<tag>.json."""
    p = Path(ref)
    if p.suffix == ".json" and p.exists():
        return p
    for c in (models_dir / f"head_{ref}.json", models_dir / f"head_all_{ref}.json", models_dir / f"{ref}.json"):
        if c.exists():
            return c
    known = sorted(f.stem.removeprefix("head_") for f in models_dir.glob("head_*.json"))
    raise FileNotFoundError(f"no head '{ref}' (known tags: {', '.join(known) or 'none; run train_head.py'})")
