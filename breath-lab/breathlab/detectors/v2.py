"""breathing-classification-v2 transformer (Szymanski, Sankowski et al., arXiv:2611.16710, MIT).

Streaming as in the authors' inference code: the last 3.5 s of 44.1 kHz audio -> mel (dB) ->
CNN + transformer -> per-frame probabilities; the decision is their mean over the last 0.2 s.
The buffer grows from the first 0.2 s, so decisions start almost immediately.

Backends
  * "onnx"  : models/v2_transformer.onnx made by scripts/export_v2_onnx.py (mel inside the graph);
              needs only onnxruntime. Also the format Unity Sentis imports.
  * "torch" : the authors' checkpoint (.pth) loaded as plain weights into breathlab.v2_transformer;
              needs torch + torchaudio.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..phases import Phase
from .base import WindowedDetector

SR44 = 44_100
HOP_LENGTH = 512
CHECKPOINT_IN_REPO = Path("breathing_model/model/transformer/best_models/best_model_epoch_31.pth")


def to_phase_order(p_v2: np.ndarray) -> np.ndarray:
    """v2 class order is (exhale, inhale, silence); breathlab uses (inhale, exhale, none)."""
    out = np.empty(3)
    out[Phase.INHALE], out[Phase.EXHALE], out[Phase.NONE] = p_v2[1], p_v2[0], p_v2[2]
    return out


def _softmax(z):
    z = z - z.max(axis=-1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=-1, keepdims=True)


class V2TransformerDetector(WindowedDetector):
    sample_rate = SR44
    min_context_s = 0.2

    def __init__(self, path: str | Path, backend: str = "onnx", hop_s: float = 0.2, context_s: float = 3.5,
                 decision_s: float = 0.2, threads: int | None = None, name: str = "v2"):
        self.name, self.backend, self.path = name, backend, str(path)
        self.hop_s, self.context_s, self.decision_s = hop_s, context_s, decision_s
        self.lag_s = decision_s / 2
        self._last = int(decision_s * SR44 / HOP_LENGTH)
        if backend == "onnx":
            import onnxruntime as ort
            so = ort.SessionOptions()
            if threads:
                so.intra_op_num_threads = threads
            self._sess = ort.InferenceSession(self.path, so, providers=["CPUExecutionProvider"])
            self._in = self._sess.get_inputs()[0].name
        elif backend == "torch":
            import torch

            from ..v2_transformer import V2Detector
            if threads:
                torch.set_num_threads(threads)
            self._torch = V2Detector(self.path, buffer_s=context_s, decision_s=decision_s)
        else:
            raise ValueError(f"unknown v2 backend {backend!r} (onnx | torch)")
        super().__init__()

    def frame_logits(self, window: np.ndarray) -> np.ndarray:
        """Per-frame logits [T, 3] in v2 class order (onnx backend)."""
        return self._sess.run(None, {self._in: np.ascontiguousarray(window, np.float32)})[0][0]

    def predict(self, window: np.ndarray) -> np.ndarray:
        if self.backend == "torch":
            return self._torch.probs(window)
        return to_phase_order(_softmax(self.frame_logits(window))[-self._last:].mean(0))

    def describe(self) -> dict:
        return {**super().describe(), "kind": "v2", "backend": self.backend, "path": Path(self.path).name,
                "decision_s": self.decision_s}
