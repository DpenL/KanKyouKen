"""Build detectors from short spec strings, so every tool takes the same `--detector` argument.

  yamnet:<tag|path.json>[,input_s=0.975][,hop=0.2]     YAMNet + dense head (BotB / Breeze 2 family)
  v2[:onnx|:torch][,path=...][,hop=0.2][,threads=N]    breathing-classification-v2 transformer
  py:<module>:<Class>[,key=value,...]                  any Detector subclass, without editing breathlab

Values after the first comma are key=value options, passed to the constructor (numbers and
true/false are converted). Examples:
  yamnet:w975_botb      yamnet:s195_breeze2,hop=0.1      v2      v2:torch,path=/x/best_model_epoch_31.pth
  py:my_lab.detectors:EnergyDetector,threshold_db=-45
"""

from __future__ import annotations

import importlib
from pathlib import Path

from .base import Detector

DEFAULT_MODELS = Path(__file__).resolve().parents[2] / "models"
_shared_embedder = None


def _value(v: str):
    lo = v.lower()
    if lo in ("true", "false"):
        return lo == "true"
    for cast in (int, float):
        try:
            return cast(v)
        except ValueError:
            pass
    return v


def parse_spec(spec: str) -> tuple[str, list[str], dict]:
    """'v2:onnx,hop=0.1' -> ('v2', ['onnx'], {'hop': 0.1})."""
    head, *opts = [s.strip() for s in spec.split(",")]
    kind, *args = head.split(":")
    kw = {}
    for o in opts:
        if "=" not in o:
            raise ValueError(f"detector option {o!r} in {spec!r} is not key=value")
        k, v = o.split("=", 1)
        kw[k.strip()] = _value(v.strip())
    return kind.strip().lower(), args, kw


def shared_embedder():
    """One cached YAMNet for all yamnet:* detectors in a process (heads on the same audio share it)."""
    global _shared_embedder
    if _shared_embedder is None:
        from ..yamnet import YamnetEmbedder
        from .yamnet_head import CachedEmbedder
        _shared_embedder = CachedEmbedder(YamnetEmbedder())
    return _shared_embedder


def make_detector(spec: str, models_dir: str | Path | None = None, embedder=None) -> Detector:
    models_dir = Path(models_dir) if models_dir else DEFAULT_MODELS
    kind, args, kw = parse_spec(spec)
    if "hop" in kw:
        kw["hop_s"] = kw.pop("hop")
    if kind in ("yamnet", "head"):
        if len(args) != 1:
            raise ValueError(f"{spec!r}: use yamnet:<tag or head json>")
        from ..head import DenseHead
        from .yamnet_head import YamnetHeadDetector, resolve_head
        path = resolve_head(args[0], models_dir)
        kw.setdefault("name", Path(args[0]).stem if args[0].endswith(".json") else args[0])
        return YamnetHeadDetector(DenseHead.load(path), embedder or shared_embedder(), **kw)
    if kind == "v2":
        from .v2 import V2TransformerDetector
        backend = args[0] if args else "onnx"
        if "context" in kw:
            kw["context_s"] = kw.pop("context")
        path = kw.pop("path", None)
        if path is None:
            path = models_dir / ("v2_transformer.onnx" if backend == "onnx" else "v2_best_model_epoch_31.pth")
        if not Path(path).exists():
            hint = ("run scripts/export_v2_onnx.py --v2 <checkout>" if backend == "onnx"
                    else "pass path=<checkout>/breathing_model/model/transformer/best_models/best_model_epoch_31.pth")
            raise FileNotFoundError(f"{spec!r}: {path} not found ({hint})")
        kw.setdefault("name", "v2" if backend == "onnx" else "v2_torch")
        return V2TransformerDetector(path, backend=backend, **kw)
    if kind == "py":
        if len(args) != 2:
            raise ValueError(f"{spec!r}: use py:<module>:<Class>[,key=value]")
        cls = getattr(importlib.import_module(args[0]), args[1])
        det = cls(**kw)
        if not isinstance(det, Detector):
            raise TypeError(f"{spec!r}: {cls.__name__} is not a breathlab.detectors.Detector")
        return det
    raise ValueError(f"unknown detector kind {kind!r} in {spec!r} (yamnet | v2 | py)")
