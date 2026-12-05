import numpy as np
from breathlab.focus import FocusCircle, FocusConfig
from breathlab.phases import Phase


def test_shrinks_only_on_match_and_is_lenient():
    fc = FocusCircle(FocusConfig(match_seconds_to_min=10, r_min=0.1))
    fc.update(5, Phase.INHALE, Phase.INHALE)
    assert np.isclose(fc.r, 0.55)
    fc.update(5, Phase.NONE, Phase.INHALE)  # mismatch: lenient, no regrowth
    assert np.isclose(fc.r, 0.55)
    fc.update(100, Phase.EXHALE, Phase.EXHALE)
    assert fc.focused and fc.r == 0.1


def test_regrow_option():
    fc = FocusCircle(FocusConfig(match_seconds_to_min=10, regrow_per_s=0.1))
    fc.update(5, Phase.INHALE, Phase.INHALE)
    r = fc.r
    fc.update(1, Phase.NONE, Phase.INHALE)
    assert np.isclose(fc.r, r + 0.1)


def test_shot_uniform_in_disk():
    fc = FocusCircle(FocusConfig(r_start=1.0))
    rng = np.random.default_rng(0)
    hits = [fc.shoot(rng, target_radius=0.5)[1] for _ in range(20000)]
    assert abs(np.mean(hits) - 0.25) < 0.01  # area ratio (0.5/1)^2
