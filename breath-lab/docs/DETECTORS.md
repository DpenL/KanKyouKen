# Detectors: one interface, any model

Every tool takes the same detector spec, so you can swap one detector for another without changing anything else. That covers the bridge (`serve.py --detector`), the terminal prototype (`play.py --detector`), the mic check (`mic_check.py --detectors`) and the evaluator (`eval_continuous.py --detectors`).

```
audio ──Detector──> Decision(t, t_emit, p) ──rule (pipeline.py)──> phase ──BreathTracker──> events
```

* **`p`**: probabilities in breathlab order, **(inhale, exhale, none)**.
* **`t_emit`**: stream time of the newest audio the decision used, i.e. when it became available.
* **`t`**: the moment the decision describes, `t_emit - lag_s`. The game's expected phase is looked up at `t`, and the evaluator's "aligned" score uses `t`.

Everything after the detector is shared, so every detector gets identical treatment:
* the rules: `argmax`, `thr03`, `breeze`, `botb`
* the debouncing in `BreathTracker`
* the UDP protocol and the scoring

## Built-in specs

| spec | what | needs |
|---|---|---|
| `v2` | breathing-classification-v2 transformer (Szymański et al., arXiv:2611.16710, MIT). ONNX, mel inside the graph, 44.1 kHz, last 3.5 s → mean of last 0.2 s of frames | `onnxruntime`, `models/v2_transformer.onnx` |
| `v2:torch,path=<.pth>` | same model from the authors' checkpoint | `torch`, `torchaudio` |
| `yamnet:<tag>` | YAMNet + our dense head (`models/head_<tag>.json` or `head_all_<tag>.json`). 16 kHz; `input_s` from the head file (0.975 BotB, 0.195 Breeze 2, tiled) | `ai-edge-litert` (no Windows wheels as far as we know), `models/yamnet.tflite` |
| `py:<module>:<Class>[,k=v]` | your own class, without editing breathlab | whatever it imports |

Options are given after commas:
* `hop=0.1` sets the decision interval; the default is 0.2 s.
* `threads=2` limits the threads used by v2's onnxruntime.
* `name=x` renames the detector, which is needed when two specs would otherwise share a name.
* `context=3.5` sets how much past audio v2 looks at.

Values are converted to int, float or bool where possible.

Examples:

```bash
python scripts/serve.py --source mic --detector v2
python scripts/serve.py --source mic --detector yamnet:s195_breeze2 --rule breeze
python scripts/mic_check.py --detectors v2 yamnet:w975_botb yamnet:s195_breeze2
python scripts/eval_continuous.py --v2 <checkout> --detectors v2 py:my_lab.det:BeltDetector,port=COM3 --rules argmax breeze
```

Getting `models/v2_transformer.onnx` (43 MB, git-ignored):

```bash
pip install -e ".[compare,onnx]"     # torch, torchaudio, onnx, onnxscript: only for this step
curl -LO https://raw.githubusercontent.com/peterprospl12/breathing-classification-v2/main/breathing_model/model/transformer/best_models/best_model_epoch_31.pth
python scripts/export_v2_onnx.py --checkpoint best_model_epoch_31.pth
```

The export:
* computes the mel spectrogram with a real-valued DFT, because the ONNX exporter can't handle complex STFT;
* checks the ONNX output against the authors' torchaudio preprocessing plus the model;
* refuses to finish if the probabilities differ by 1e-3 or more. The difference measured here was 2e-6.

## Writing a detector

Subclass `WindowedDetector` and implement `predict`. Buffering, hop timing and the growing first window are handled for you, and stream time comes only from the sample count, so files, tests and live audio behave identically.

```python
import numpy as np
from breathlab.detectors import WindowedDetector

class EnergyDetector(WindowedDetector):
    """Loudness only: breath vs. none, cannot tell inhale from exhale. A floor to beat."""
    sample_rate = 16_000

    def __init__(self, threshold_db=-45.0, hop_s=0.2, name="energy"):
        self.threshold_db, self.hop_s, self.name = threshold_db, hop_s, name
        self.context_s = self.min_context_s = 0.2
        self.lag_s = 0.1                      # the decision describes the window centre
        super().__init__()                    # sets up buffers; call last

    def predict(self, window):
        db = 20 * np.log10(np.sqrt(np.mean(window ** 2)) + 1e-12)
        return np.array([0.25, 0.5, 0.25]) if db > self.threshold_db else np.array([0.05, 0.05, 0.9])
```

Save it in your own module, e.g. `my_lab/det.py`, and use it as `py:my_lab.det:EnergyDetector,threshold_db=-40`. Make sure the module can be imported: run from the folder that contains it, or set `PYTHONPATH`.

Contract:

* `sample_rate`: the rate the detector expects. The tools resample mic and file audio to it.
* `hop_s`: one decision per hop.
* `context_s`: the audio passed to `predict`.
* `min_context_s`: the first decision comes only once this much audio has arrived.
* `lag_s`: how far back from the newest audio the decision's moment lies. Typically half the window that drives the decision. Getting it wrong only shifts the "aligned" score and the game's expected-phase lookup.
* `predict(window) -> p`: 3 probabilities, summing to 1, in breathlab order. If your model uses another order, reorder its output (see `detectors/v2.py: to_phase_order`).
* `describe()`: extend it with the settings that matter, so they end up in `hello` messages and result files.

A detector that isn't window-based (a belt sensor, a controller IMU, a model with internal state) should subclass `Detector` and implement `push(chunk) -> list[Decision]` and `reset()` itself. If it doesn't consume audio, the bridge would need a non-audio source loop. That is not built yet; `serve.py --source fake` shows the shape.

## Not yet on the interface (deliberately)

* **`scripts/evaluate_stream.py`** (stitched v1 clips, post-processing ablation) still uses the YAMNet-only `breathlab/detector.py`. Its test streams are the held-out clips of each head's own split, which has no meaning for detectors trained elsewhere. The continuous evaluator is the cross-detector benchmark.
* **The v1 authors' detectors** (Breathing-Classification repo) are not wrapped. They would plug in through `py:` with their weights loaded as plain tensors. Running their code directly was ruled out: we don't execute downloaded code.
