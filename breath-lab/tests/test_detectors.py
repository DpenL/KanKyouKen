"""Detector interface, registry, pipeline. Model-free except the v2 ONNX parity test (skips)."""

import sys
import types
from pathlib import Path

import numpy as np
import pytest
from breathlab.detectors import Decision, Detector, WindowedDetector, make_detector, parse_spec
from breathlab.detectors.yamnet_head import CachedEmbedder, YamnetHeadDetector, resolve_head
from breathlab.events import BreathTracker
from breathlab.head import DenseHead
from breathlab.phases import Phase
from breathlab.pipeline import BreathPipeline, make_post

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "models"


class Scripted(WindowedDetector):
    """Phase from the window's mean sign: >0 inhale, <0 exhale, 0 none."""
    sample_rate = 1000

    def __init__(self, hop_s=0.2, context_s=0.5, min_context_s=0.5, lag_s=0.25, name="scripted"):
        self.hop_s, self.context_s, self.min_context_s, self.lag_s, self.name = hop_s, context_s, min_context_s, lag_s, name
        self.windows = []
        super().__init__()

    def predict(self, w):
        self.windows.append(len(w))
        m = float(np.mean(w))
        p = np.full(3, 0.1)
        p[Phase.INHALE if m > 0 else Phase.EXHALE if m < 0 else Phase.NONE] = 0.8
        return p


def test_parse_spec():
    assert parse_spec("v2") == ("v2", [], {})
    assert parse_spec("v2:torch,path=/a/b.pth,hop=0.1,threads=2") == ("v2", ["torch"], {"path": "/a/b.pth", "hop": 0.1,
                                                                                          "threads": 2})
    assert parse_spec("py:pkg.mod:Cls,flag=true,name=x") == ("py", ["pkg.mod", "Cls"], {"flag": True, "name": "x"})
    with pytest.raises(ValueError):
        parse_spec("v2,hop")


def test_windowed_timing_is_chunk_size_independent():
    x = np.random.default_rng(0).normal(size=3000).astype(np.float32)
    runs = []
    for step in (1, 37, 200, 3000):
        d = Scripted()
        runs.append([(round(dc.t_emit, 6), round(dc.t, 6)) for i in range(0, 3000, step) for dc in d.push(x[i:i + step])])
    assert all(r == runs[0] for r in runs)
    assert runs[0][0] == (0.6, 0.35)   # first at a hop multiple >= min_context (0.5 -> 0.6)
    assert [e for e, _ in runs[0]] == pytest.approx(np.arange(0.6, 3.0001, 0.2))


def test_windowed_growing_context():
    d = Scripted(context_s=1.0, min_context_s=0.2)
    d.push(np.ones(1500, np.float32))
    assert d.windows[:6] == [200, 400, 600, 800, 1000, 1000]


def test_registry_py_plugin_and_type_check():
    mod = types.ModuleType("fake_plugin_mod")
    mod.Scripted = Scripted
    mod.NotADetector = dict
    sys.modules["fake_plugin_mod"] = mod
    d = make_detector("py:fake_plugin_mod:Scripted,hop_s=0.1,name=mine")
    assert isinstance(d, Detector) and d.name == "mine" and d.hop_s == 0.1
    with pytest.raises(TypeError):
        make_detector("py:fake_plugin_mod:NotADetector")
    with pytest.raises(ValueError):
        make_detector("nope:x")


class FakeEmbedder:
    def __init__(self):
        self.calls = 0

    def embed_window(self, w):
        self.calls += 1
        assert len(w) == 15600
        return np.full(1024, float(np.mean(w)), np.float32)


def _head(input_s):
    rng = np.random.default_rng(0)
    h = DenseHead(rng.normal(size=(1024, 32)) * 0.01, np.zeros(32), rng.normal(size=(32, 3)), np.zeros(3))
    h.input_s = input_s
    return h


def test_yamnet_detector_and_cached_embedder(tmp_path):
    emb = CachedEmbedder(FakeEmbedder())
    a = YamnetHeadDetector(_head(0.975), emb, name="a")
    b = YamnetHeadDetector(_head(0.975), emb, name="b")
    x = np.random.default_rng(1).normal(size=16000 * 3).astype(np.float32)
    da, db = a.push(x), b.push(x)
    assert len(da) == len(db) == 11 and da[0].t_emit == pytest.approx(1.0) and a.lag_s == pytest.approx(0.4875)
    assert emb.embedder.calls == 11 and emb.hits == 11          # second head reused every embedding
    assert np.allclose(da[0].p.sum(), 1)
    with pytest.raises(ValueError):
        YamnetHeadDetector(_head(0.975), emb, input_s=0.195)
    s = YamnetHeadDetector(_head(0.195), emb)
    assert s.input_s == 0.195 and s.push(x[:3200])[0].t_emit == pytest.approx(0.2)
    _head(0.5).save(tmp_path / "head_mine.json")
    assert resolve_head("mine", tmp_path).name == "head_mine.json"
    with pytest.raises(FileNotFoundError, match="known tags: mine"):
        resolve_head("other", tmp_path)


def test_head_input_s_roundtrip(tmp_path):
    _head(0.195).save(tmp_path / "h.json")
    assert DenseHead.load(tmp_path / "h.json").input_s == 0.195


def test_pipeline_rules_expected_and_events():
    x = np.concatenate([np.ones(2000), -np.ones(2000), np.ones(2000)]).astype(np.float32)
    asked = []
    pipe = BreathPipeline(Scripted(), make_post("argmax"), expected_fn=lambda t: asked.append(t) or Phase.INHALE,
                          tracker=BreathTracker())
    steps = pipe.push(x)
    assert asked == [s.decision.t for s in steps]               # asked about the moment described, not t_emit
    assert [s.phase for s in steps] == [s.decision.raw for s in steps]
    events = [e for s in steps for e in s.events]
    assert [e["phase"] for e in events if e["type"] == "phase"][:3] == ["inhale", "exhale", "inhale"]
    assert make_post("argmax") is None and make_post("breeze").cfg.exhale_hold_s == 0.3
    assert make_post("botb", store="expected").cfg.store == "expected"
    with pytest.raises(ValueError):
        make_post("bogus")


def test_decision_props():
    d = Decision(1.0, 1.25, np.array([0.1, 0.7, 0.2]))
    assert d.raw == Phase.EXHALE and d.lag == pytest.approx(0.25)


V2_CKPT = Path("/home/user/peterprospl12/breathing-classification-v2/breathing_model/model/transformer/best_models/"
               "best_model_epoch_31.pth")


@pytest.mark.skipif(not (MODELS / "v2_transformer.onnx").exists(), reason="run scripts/export_v2_onnx.py")
def test_v2_onnx_detector_runs_and_matches_torch():
    pytest.importorskip("onnxruntime")
    x = np.random.default_rng(2).normal(0, 0.02, 44100 * 2).astype(np.float32)
    d = make_detector("v2")
    out = d.push(x)
    assert d.sample_rate == 44100 and len(out) == 10 and out[0].t_emit == pytest.approx(0.2)
    assert all(np.isclose(o.p.sum(), 1) for o in out)
    if V2_CKPT.exists() and pytest.importorskip("torch"):
        t = make_detector(f"v2:torch,path={V2_CKPT}")
        ref = t.push(x)
        assert max(np.abs(a.p - b.p).max() for a, b in zip(out, ref)) < 1e-3


def test_mic_stream_falls_back_to_native_rate_and_resamples(monkeypatch):
    pytest.importorskip("soxr")
    from breathlab.mic import MicStream
    sr_dev, f = 48_000, 440.0
    x = np.sin(2 * np.pi * f * np.arange(sr_dev * 2) / sr_dev).astype(np.float32)

    class FakeStream:
        def __init__(self, samplerate, blocksize, callback, **kw):
            self.sr, self.bs, self.cb = samplerate, blocksize, callback

        def start(self):
            for i in range(0, len(x), self.bs):
                self.cb(x[i:i + self.bs, None], self.bs, None, None)

        def stop(self):
            pass

        close = stop

    def check(samplerate, **kw):
        if samplerate != sr_dev:
            raise ValueError("Invalid sample rate")

    sd = types.SimpleNamespace(query_devices=lambda dev, kind: {"name": "Headset Mic", "default_samplerate": 48000.0},
                               check_input_settings=check, InputStream=FakeStream)
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    with MicStream(44_100, "3") as mic:
        assert mic.describe() == {"device": "Headset Mic", "device_rate": 48000, "rate": 44100, "resampled": True}
        y = np.concatenate([mic.read() for _ in range(40)])
    assert abs(len(y) - 2 * 44_100) < 2000                     # soxr holds back a little at the end
    seg = y[20_000:20_000 + 44_100]
    peak = np.argmax(np.abs(np.fft.rfft(seg))) * 44_100 / len(seg)
    assert abs(peak - f) < 2 and 0.9 < np.abs(seg).max() < 1.1
