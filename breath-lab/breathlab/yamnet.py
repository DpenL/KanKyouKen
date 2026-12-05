"""YAMNet embedding extractor (TFLite, via ai-edge-litert).

Uses the TFLite export of YAMNet that has three outputs: scores (N,521),
embeddings (N,1024) and log-mel spectrogram. Feeding exactly one 0.975 s window
yields exactly one 1024-d embedding, which is what the papers describe.
This is the same .tflite artifact that can be bundled into an Android/Godot build.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .audio import WINDOW_SAMPLES

DEFAULT_MODEL = Path(__file__).resolve().parent.parent / "models" / "yamnet.tflite"


class YamnetEmbedder:
    def __init__(self, model_path: str | Path = DEFAULT_MODEL, num_threads: int = 2):
        try:
            from ai_edge_litert.interpreter import Interpreter
        except ImportError:  # older installs
            from tflite_runtime.interpreter import Interpreter  # type: ignore

        if not Path(model_path).exists():
            raise FileNotFoundError(f"{model_path} missing - run scripts/fetch_assets.py first")
        self._it = Interpreter(model_path=str(model_path), num_threads=num_threads)
        self._in = self._it.get_input_details()[0]["index"]
        self._it.resize_tensor_input(self._in, [WINDOW_SAMPLES])
        self._it.allocate_tensors()
        outs = self._it.get_output_details()
        self._emb = next(o["index"] for o in outs if o["shape"][-1] == 1024)
        self._scores = next(o["index"] for o in outs if o["shape"][-1] == 521)

    def embed_window(self, w: np.ndarray) -> np.ndarray:
        """One 15600-sample window -> (1024,) embedding."""
        assert w.shape == (WINDOW_SAMPLES,), w.shape
        self._it.set_tensor(self._in, w.astype(np.float32))
        self._it.invoke()
        return self._it.get_tensor(self._emb)[0].copy()

    def embed_windows(self, ws: np.ndarray) -> np.ndarray:
        return np.stack([self.embed_window(w) for w in ws]) if len(ws) else np.zeros((0, 1024), np.float32)
