import json

import numpy as np
from breathlab.audio import SR, WINDOW_SAMPLES, frame
from breathlab.detector import BreathDetector
from breathlab.head import DenseHead
from breathlab.phases import Phase
from breathlab.postprocess import PhasePostProcessor


class FakeEmbedder:
    """Embedding = [mean of window] * 1024, so we can steer the head deterministically."""

    def embed_window(self, w):
        assert w.shape == (WINDOW_SAMPLES,)
        return np.full(1024, w.mean(), np.float32)


def steer_head():
    W1 = np.zeros((1024, 32), np.float32)
    W1[0, 0], W1[0, 1] = 1.0, -1.0
    W2 = np.zeros((32, 3), np.float32)
    W2[0, 0] = 50.0   # positive mean -> inhale
    W2[1, 1] = 50.0   # negative mean -> exhale
    return DenseHead(W1, np.zeros(32, np.float32), W2, np.array([0, 0, 0.5], np.float32))


def test_chunking_invariance_and_timing():
    x = np.random.default_rng(0).normal(0, 0.1, 3 * SR).astype(np.float32)
    a = BreathDetector(FakeEmbedder(), steer_head(), PhasePostProcessor(), hop_s=0.25)
    b = BreathDetector(FakeEmbedder(), steer_head(), PhasePostProcessor(), hop_s=0.25)
    fa = a.push(x)
    fb = [f for i in range(0, len(x), 333) for f in b.push(x[i:i + 333])]
    assert len(fa) == len(fb) == 1 + (len(x) - WINDOW_SAMPLES) // 4000
    for u, v in zip(fa, fb):
        assert u.t == v.t and np.allclose(u.p_raw, v.p_raw)
    assert np.isclose(fa[0].t, WINDOW_SAMPLES / SR / 2)  # latency compensation: window centre


def test_detects_steered_phases():
    x = np.concatenate([np.full(2 * SR, 0.5), np.full(2 * SR, -0.5), np.zeros(2 * SR)]).astype(np.float32)
    det = BreathDetector(FakeEmbedder(), steer_head(), PhasePostProcessor(), hop_s=0.5)
    raws = [f.raw for f in det.push(x)]
    assert raws[0] == Phase.INHALE and Phase.EXHALE in raws and raws[-1] == Phase.NONE


def test_head_json_roundtrip(tmp_path):
    h = steer_head()
    h.save(tmp_path / "h.json")
    h2 = DenseHead.load(tmp_path / "h.json")
    e = np.random.default_rng(1).normal(size=(4, 1024)).astype(np.float32)
    assert np.allclose(h.predict_proba(e), h2.predict_proba(e), atol=1e-6)
    assert json.loads((tmp_path / "h.json").read_text())["classes"] == ["inhale", "exhale", "none"]


def test_head_matches_sklearn():
    from sklearn.neural_network import MLPClassifier
    rng = np.random.default_rng(0)
    X, y = rng.normal(size=(90, 1024)), np.repeat([0, 1, 2], 30)
    mlp = MLPClassifier(hidden_layer_sizes=(32,), max_iter=50, random_state=0).fit(X, y)
    assert np.allclose(DenseHead.from_sklearn(mlp).predict_proba(X), mlp.predict_proba(X), atol=1e-6)


def test_frame_padding():
    assert frame(np.ones(100, np.float32), 1000).shape == (1, WINDOW_SAMPLES)
    assert frame(np.ones(WINDOW_SAMPLES + 2000, np.float32), 1000).shape == (3, WINDOW_SAMPLES)
