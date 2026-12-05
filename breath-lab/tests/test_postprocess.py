import numpy as np
import pytest
from breathlab.phases import Phase
from breathlab.postprocess import PhasePostProcessor, PostProcConfig


def test_bias_factors_match_paper():
    pp = PhasePostProcessor()
    q = pp.bias(np.array([0.5, 0.3, 0.2]), Phase.EXHALE)
    assert q == pytest.approx([0.5 * 0.85, 0.3 * 1.3, 0.2 * 0.85])


def test_bias_flips_close_call_toward_expected():
    pp = PhasePostProcessor(PostProcConfig(use_prototypes=False))
    assert pp.step(np.array([0.45, 0.40, 0.15]), Phase.EXHALE) == Phase.EXHALE
    # ...but not a confident non-match (anti-exploit)
    assert pp.step(np.array([0.05, 0.05, 0.90]), Phase.EXHALE) == Phase.NONE


def test_buffer_size_and_prototype_mean():
    pp = PhasePostProcessor(PostProcConfig(buffer_size=3))
    for _ in range(10):
        pp.step(np.array([0.9, 0.05, 0.05]), None)
    assert len(pp.buffers[0]) == 3
    assert pp.prototypes()[0] == pytest.approx([0.9, 0.05, 0.05])
    assert pp.prototypes()[1] == pytest.approx([0, 1, 0])  # cold start one-hot


def test_store_modes():
    noise = np.array([0.1, 0.1, 0.8])
    a = PhasePostProcessor(PostProcConfig(store="assigned"))
    e = PhasePostProcessor(PostProcConfig(store="expected"))
    for _ in range(5):
        a.step(noise, Phase.INHALE)
        e.step(noise, Phase.INHALE)
    assert len(a.buffers[Phase.NONE]) == 5 and not a.buffers[Phase.INHALE]
    # 'expected' mode learns the noise as the inhale prototype -> exploitable
    assert len(e.buffers[Phase.INHALE]) == 5
    assert e.step(noise, Phase.INHALE) == Phase.INHALE


def test_exhale_hold():
    pp = PhasePostProcessor(PostProcConfig(use_prototypes=False, exhale_hold_s=0.5))
    ex, no = np.array([0.1, 0.8, 0.1]), np.array([0.1, 0.1, 0.8])
    assert pp.step(ex, None, t=0.0) == Phase.EXHALE
    assert pp.step(no, None, t=0.25) == Phase.EXHALE
    assert pp.step(no, None, t=0.5) == Phase.EXHALE
    assert pp.step(no, None, t=0.75) == Phase.NONE


def test_bad_store():
    with pytest.raises(ValueError):
        PhasePostProcessor(PostProcConfig(store="x"))
