import numpy as np
import pytest
from breathlab.yamnet import DEFAULT_MODEL

pytestmark = pytest.mark.skipif(not DEFAULT_MODEL.exists(), reason="run scripts/fetch_assets.py first")


def test_embedding_shape_and_determinism():
    from breathlab.yamnet import YamnetEmbedder
    e = YamnetEmbedder()
    w = np.random.default_rng(0).normal(0, 0.05, 15600).astype(np.float32)
    a, b = e.embed_window(w), e.embed_window(w)
    assert a.shape == (1024,) and np.allclose(a, b)
