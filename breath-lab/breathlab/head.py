"""Classifier head: dense(32, relu) -> dense(3, softmax) on YAMNet embeddings.

"A two-layer dense neural network is trained on these embeddings" (Breath of the Bow, sec. 4);
Breeze 2 reports 32 and 3 units. Implemented in numpy for inference so the weights
can be ported 1:1 to GDScript/C# (it is two matmuls). Training uses scikit-learn.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class DenseHead:
    W1: np.ndarray  # (1024, 32)
    b1: np.ndarray  # (32,)
    W2: np.ndarray  # (32, 3)
    b2: np.ndarray  # (3,)

    def predict_proba(self, emb: np.ndarray) -> np.ndarray:
        single = emb.ndim == 1
        e = np.atleast_2d(emb)
        h = np.maximum(e @ self.W1 + self.b1, 0.0)
        z = h @ self.W2 + self.b2
        z -= z.max(axis=1, keepdims=True)
        p = np.exp(z)
        p /= p.sum(axis=1, keepdims=True)
        return p[0] if single else p

    @classmethod
    def from_sklearn(cls, mlp) -> "DenseHead":
        assert len(mlp.coefs_) == 2 and mlp.out_activation_ == "softmax" and mlp.activation == "relu"
        return cls(mlp.coefs_[0], mlp.intercepts_[0], mlp.coefs_[1], mlp.intercepts_[1])

    def save(self, path: str | Path) -> None:
        """JSON on purpose: trivially loadable from Godot/Unity for a port."""
        d = {k: getattr(self, k).tolist() for k in ("W1", "b1", "W2", "b2")}
        d["classes"] = ["inhale", "exhale", "none"]
        d["activation"] = ["relu", "softmax"]
        Path(path).write_text(json.dumps(d))

    @classmethod
    def load(cls, path: str | Path) -> "DenseHead":
        d = json.loads(Path(path).read_text())
        return cls(*(np.asarray(d[k], np.float32) for k in ("W1", "b1", "W2", "b2")))
