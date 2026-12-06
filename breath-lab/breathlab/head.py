"""Classifier head: dense(32, relu) -> dense(3, softmax) on YAMNet embeddings.

"A two-layer dense neural network is trained on these embeddings" (Breath of the Bow, sec. 4).
Breeze 2 (full text, "Training"): dense(32, swish) -> dense(3, softmax), Adam, categorical
cross-entropy, batch 32, early stopping (patience 10, restore best), NO class balancing. Implemented in numpy for inference so the weights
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
    activation: str = "relu"  # "relu" | "swish"
    input_s: float | None = None  # seconds of audio per YAMNet input it was trained on (0.975, or 0.195 tiled)

    def hidden(self, e: np.ndarray) -> np.ndarray:
        z = e @ self.W1 + self.b1
        return z / (1.0 + np.exp(-np.clip(z, -60, 60))) if self.activation == "swish" else np.maximum(z, 0.0)

    def predict_proba(self, emb: np.ndarray) -> np.ndarray:
        single = emb.ndim == 1
        e = np.atleast_2d(emb)
        h = self.hidden(e)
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
        d["activation"] = [self.activation, "softmax"]
        if self.input_s is not None:
            d["input_s"] = self.input_s
        Path(path).write_text(json.dumps(d))

    @classmethod
    def load(cls, path: str | Path) -> "DenseHead":
        d = json.loads(Path(path).read_text())
        act = d.get("activation", ["relu"])[0]
        return cls(*(np.asarray(d[k], np.float32) for k in ("W1", "b1", "W2", "b2")), activation=act,
                   input_s=d.get("input_s"))


def train_head(X, y, Xval, yval, activation="swish", class_weight=None, lr=1e-3, batch=32,
               max_epochs=200, patience=10, l2=0.0, seed=0, verbose=False) -> DenseHead:
    """Minimal numpy trainer matching the Breeze 2 recipe (Adam, CE, batch 32, early stopping
    on validation loss with patience 10, restore best). class_weight: None or array(3)."""
    rng = np.random.default_rng(seed)
    d, H = X.shape[1], 32
    P = {"W1": rng.normal(0, np.sqrt(2 / d), (d, H)).astype(np.float32), "b1": np.zeros(H, np.float32),
         "W2": rng.normal(0, np.sqrt(2 / H), (H, 3)).astype(np.float32), "b2": np.zeros(3, np.float32)}
    m = {k: np.zeros_like(v) for k, v in P.items()}
    v = {k: np.zeros_like(v) for k, v in P.items()}
    cw = np.ones(3, np.float32) if class_weight is None else np.asarray(class_weight, np.float32)
    Y = np.eye(3, dtype=np.float32)

    def loss(head, Xs, ys):
        p = head.predict_proba(Xs)
        return float(np.mean(-np.log(p[np.arange(len(ys)), ys] + 1e-9) * cw[ys]))

    best, best_loss, bad, t = None, np.inf, 0, 0
    for ep in range(max_epochs):
        for idx in np.array_split(rng.permutation(len(X)), max(1, len(X) // batch)):
            xb, yb = X[idx], y[idx]
            z1 = xb @ P["W1"] + P["b1"]
            if activation == "swish":
                sg = 1 / (1 + np.exp(-np.clip(z1, -60, 60)))
                h, dh_dz = z1 * sg, sg * (1 + z1 * (1 - sg))
            else:
                h, dh_dz = np.maximum(z1, 0), (z1 > 0).astype(np.float32)
            z2 = h @ P["W2"] + P["b2"]
            z2 -= z2.max(1, keepdims=True)
            p = np.exp(z2)
            p /= p.sum(1, keepdims=True)
            w = cw[yb][:, None] / len(yb)
            g2 = (p - Y[yb]) * w
            g = {"W2": h.T @ g2 + l2 * P["W2"], "b2": g2.sum(0)}
            g1 = (g2 @ P["W2"].T) * dh_dz
            g["W1"], g["b1"] = xb.T @ g1 + l2 * P["W1"], g1.sum(0)
            t += 1
            for k in P:
                m[k] = 0.9 * m[k] + 0.1 * g[k]
                v[k] = 0.999 * v[k] + 0.001 * g[k] ** 2
                P[k] -= lr * (m[k] / (1 - 0.9 ** t)) / (np.sqrt(v[k] / (1 - 0.999 ** t)) + 1e-7)
        head = DenseHead(**{k: x.copy() for k, x in P.items()}, activation=activation)
        vl = loss(head, Xval, yval)
        if verbose:
            print(f"epoch {ep + 1} val loss {vl:.4f}")
        if vl < best_loss - 1e-5:
            best, best_loss, bad = head, vl, 0
        else:
            bad += 1
            if bad >= patience:
                break
    return best
