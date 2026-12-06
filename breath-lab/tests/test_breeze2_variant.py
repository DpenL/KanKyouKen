import numpy as np
from breathlab.audio import SR, WINDOW_SAMPLES, to_yamnet_input
from breathlab.detector import BreathDetector
from breathlab.focus import FocusCircle, FocusConfig
from breathlab.head import train_head
from breathlab.phases import Phase
from breathlab.postprocess import PhasePostProcessor, PostProcConfig


def test_snippet_tiling():
    s = np.arange(3120, dtype=np.float32)
    x = to_yamnet_input(s)
    assert x.shape == (WINDOW_SAMPLES,) and np.array_equal(x[:3120], s) and np.array_equal(x[3120:6240], s)
    long = np.arange(20000, dtype=np.float32)
    assert np.array_equal(to_yamnet_input(long), long[-WINDOW_SAMPLES:])


def test_threshold_rule_exhale_first():
    pp = PhasePostProcessor(PostProcConfig(use_bias=False, use_prototypes=False, decision="threshold"))
    assert pp.step(np.array([0.35, 0.31, 0.34]), Phase.INHALE) == Phase.EXHALE  # exhale checked first
    assert pp.step(np.array([0.32, 0.10, 0.58]), None) == Phase.INHALE
    assert pp.step(np.array([0.25, 0.25, 0.50]), None) == Phase.NONE


def test_exhale_hold_overrides_inhale_within_window():
    pp = PhasePostProcessor(PostProcConfig(use_bias=False, use_prototypes=False, exhale_hold_s=0.3))
    assert pp.step(np.array([0.1, 0.8, 0.1]), None, t=0.0) == Phase.EXHALE
    assert pp.step(np.array([0.8, 0.1, 0.1]), None, t=0.2) == Phase.EXHALE
    assert pp.step(np.array([0.8, 0.1, 0.1]), None, t=0.4) == Phase.INHALE


def test_detection_off_shrinks_regardless():
    fc = FocusCircle(FocusConfig(detection_off=True, auto_seconds_to_min=10, r_min=0.0))
    fc.update(5, Phase.NONE, Phase.INHALE)
    assert np.isclose(fc.r, 0.5)


def test_numpy_trainer_learns_separable_classes():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 3, 600)
    X = rng.normal(0, 1, (600, 1024)).astype(np.float32)
    for k in range(3):
        X[y == k, k * 20:(k + 1) * 20] += 3.0  # class signal spread over 20 dims
    for act in ("relu", "swish"):
        h = train_head(X[:450], y[:450], X[450:], y[450:], activation=act, max_epochs=30)
        assert (h.predict_proba(X[450:]).argmax(1) == y[450:]).mean() > 0.95
        assert h.activation == act


class _Emb:
    def embed_window(self, w):
        assert w.shape == (WINDOW_SAMPLES,)
        return np.zeros(1024, np.float32)


def test_detector_short_input_rate_and_latency():
    from breathlab.head import DenseHead
    head = DenseHead(np.zeros((1024, 32), np.float32), np.zeros(32, np.float32),
                     np.zeros((32, 3), np.float32), np.zeros(3, np.float32))
    det = BreathDetector(_Emb(), head, PhasePostProcessor(), hop_s=0.195, input_s=0.195)
    fr = det.push(np.zeros(2 * SR, np.float32))
    assert len(fr) == int(2 * SR // 3120)
    assert np.isclose(fr[0].t, 0.0975)  # first decision after 0.195 s, centred
