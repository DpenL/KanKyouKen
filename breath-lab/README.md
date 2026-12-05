# breath-lab

Test bench for **microphone-based breathing-phase detection**, reimplemented from:

* Bantă, Ciaś, Marossi, Oudhuis, Pavić, van der Weide, *Improving Attention Focus with Breath of the Bow: An Archery Game on Mindful Breathing* (TU Delft, BSG 2026 paper draft), sec. 3.5, sec. 4 and Appendix A. Below it is called **BotB**.
* Lukic, Teepe, Fleisch, Kowatsch, *Breathing as an Input Modality in a Gameful Breathing Training App (Breeze 2)*, JMIR Serious Games 10(3):e39186, 2022. [doi:10.2196/39186](https://doi.org/10.2196/39186). BotB follows this paper's detection procedure.

This is an independent reimplementation built from the papers' text. It is **not** the authors' code. Every detail the papers leave open is a named, switchable parameter. The table below lists them, and they are the questions to ask the author.

## Pipeline

```
mic ─▶ 16 kHz mono ─▶ 0.975 s windows (hop 0.25 s) ─▶ YAMNet (TFLite) ─▶ 1024-d embedding
    ─▶ dense(32, ReLU) ─▶ dense(3, softmax) ─▶ p(inhale, exhale, none)
    ─▶ PhasePostProcessor: bias toward pacer phase (×1.3 / ×0.85) + per-phase prototype buffers (50)
    ─▶ phase ─▶ FocusCircle (shrinks while phase == pacer) ─▶ release: random point in circle
```

| Module | What it does |
|---|---|
| `breathlab/audio.py` | Loading, resampling to 16 kHz mono, 15 600-sample windows |
| `breathlab/yamnet.py` | YAMNet TFLite (the variant with an embeddings output) through `ai-edge-litert` |
| `breathlab/head.py` | The 1024→32→3 head. Numpy inference, JSON weights, so a port to GDScript or C# is two matmuls |
| `breathlab/postprocess.py` | BotB post-processing, plus an optional Breeze-2-style exhale extension |
| `breathlab/pacer.py` | Breathing patterns (`4-4`, `4-7-8`, `4-4-4-4`, …), the breath-bubble size, and the 28-day schedule (Appendix A) |
| `breathlab/focus.py` | Focus-circle mechanic and the shot |
| `breathlab/detector.py` | Streaming detector. Push audio chunks of any size and get decisions. Time comes from the sample count, so mic, file and simulation behave the same |

## Paper-specified vs. our assumptions

| Detail | Source | Value here |
|---|---|---|
| 0.975 s windows, YAMNet embeddings, 2-layer dense head, 3 classes | BotB sec. 4 | as specified |
| Head sizes 32 → 3 | Breeze 2 (abstract-level info) | as specified |
| ESC-50 as non-breathing negatives | BotB sec. 4 | as specified, **except that the ESC-50 `breathing` class is removed** (otherwise breathing would be labelled as non-breathing; the papers don't say how they handled it) |
| Breath data: Sankowski et al. *Breathing-Classification* | BotB footnote 1 | as specified |
| Bias ×1.3 for the expected phase, ×0.85 for the others | BotB sec. 4 | as specified |
| Per-phase buffers of 50, moving-average prototypes, squared distance | BotB sec. 4 | as specified |
| **Which buffer a new vector goes into** | *not specified* | `store="assigned"` (default) or `"expected"`. **This choice matters, see results** |
| Prototype cold start, renormalising after the bias | not specified | one-hot; no renormalisation |
| Hop between windows | not specified | 0.25 s |
| Comparing a window with the pacer at its centre (latency compensation) | not specified | on (switchable) |
| Breeze 2 "exhalation extension" heuristic | Breeze 2; exact parameters not accessible to us | `exhale_hold_s`, off by default |
| Focus-circle shrink and regrowth rates, minimum radius | BotB only says it is "lenient" | 16 s of matched breathing to full focus, no regrowth |
| Hold phases | BotB Appendix A notation | treated as the `none` class |
| Head training (optimizer, regularisation, class balancing) | not specified | sklearn MLP, Adam, L2 = 1e-3, early stopping, balanced sample weights |

## Quickstart

```bash
cd breath-lab
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"            # add ".[live]" for the microphone (sounddevice/PortAudio)

python scripts/fetch_assets.py      # YAMNet tflite (Kaggle) + Breathing-Classification + ESC-50 into data/
python scripts/build_embeddings.py  # ~1 min on CPU -> data/embeddings.npz
python scripts/train_head.py        # held-out sessions -> models/head.json + split.json
python scripts/train_head.py --cv   # leave-one-session-out estimate
python scripts/evaluate_stream.py --out artifacts/ablation_lag0.json  # simulated sessions: post-processing ablation
python scripts/export_dashboard_data.py  # package results for the status page
python scripts/train_head.py --all  # final head on all data -> models/head_all.json

python scripts/play.py --pattern 4-4 --record runs/me1   # play with the mic, record the session
python scripts/summarize_recording.py runs/me1.csv
python -m pytest                    # unit tests (no model or data needed, except one smoke test)
```

## Results so far (CPU, this container, December 2026)

**Window classifier.** Splits are by *recording session*. The breath data comes from only 8 sessions on 4 days, and a random split would leak speaker and room.

* Leave-one-session-out balanced accuracy: **0.76 ± 0.04** (range 0.73–0.84).
* Held-out test set (sessions `05-12_15`, `05-27_01` and ESC-50 fold 5): **0.70**.
* Most errors are **inhale ↔ exhale** confusions. Non-breathing ESC-50 sounds are called breath in about 4–5 % of windows.
* For reference, Breeze 2 reports 74 % without its heuristic, on its own (unpublished) data. That is *not* a like-for-like comparison.

**Post-processing ablation** (`evaluate_stream.py`, 12 simulated sessions built from held-out clips, hop 0.25 s):

| condition | follower frame acc | follower match | time to focus (follower) | exploit match ↓ | exploit reaches focus? |
|---|---|---|---|---|---|
| raw argmax (no game context) | 0.66 | 0.52 | 24.5 s | 0.03 | no |
| bias only | 0.73 | 0.61 | 21.2 s | 0.04 | no |
| bias + prototypes, `store=assigned` | 0.72 | 0.62 | 21.5 s | 0.05 | no |
| bias + prototypes, `store=expected` | **0.76** | **0.67** | 21.0 s | **0.54** | **yes (28.5 s)** |
| assigned + exhale hold 1 s | 0.72 | 0.64 | 22.6 s | 0.09 | no |

Reading the table:

1. **The expected-phase bias carries most of the gain** (+7 points of frame accuracy). On this data the prototype buffers with `store=assigned` add almost nothing on top.
2. **`store=expected` is exploitable.** The prototypes learn whatever sound the player makes during "inhale", so environmental noise matched the pacer 54 % of the time and reached full focus. BotB says a player "talking or screaming still fails", which suggests they use something like `assigned`. **Confirm this with the author.**
3. A player lagging the pacer by 1 s still reaches focus, at ~26 s instead of ~21 s. Turning latency compensation off costs about 2–4 points of frame accuracy.

## Known limitations of this bench

* **Dataset licence:** `Breathing-Classification` has no licence file. Use it for internal experiments only and don't redistribute it. ESC-50 is CC BY-NC.
* The breath data is small: ~1000 clips, ~44 min, 8 sessions, probably 1–3 speakers, desktop microphones at 44.1/48 kHz. Expect domain shift for other microphones, **especially headset or VR microphones close to the mouth**.
* Simulated breaths are ~2–2.5 s clips, so they are shorter than real paced breaths of 4–8 s. The stream numbers are relative comparisons, not field accuracy. For real numbers, record yourself with `play.py --record` and annotate.
* There is no speech in the negatives (ESC-50 has none), so the "talking" exploit is only approximated. Record speech to test it properly.
* We could not open the Breeze 2 full text from this environment, so the exhale heuristic is an approximation. The Breeze 2 numbers above come from its abstract.

## Questions for the author

1. Which buffer does a new vector go into: the assigned phase or the pacer's expected phase? How are the buffers initialised?
2. What hop or inference rate do they use on Android, and do they compensate for window latency?
3. Focus-circle parameters: shrink and regrowth rates, minimum radius, and whether holds count.
4. Head training details (epochs, class balancing). Did they drop ESC-50's `breathing` class?
5. Is the code or the `.tflite` head shareable? Are the Godot plugin and the Android microphone settings (AGC/noise suppression on or off?) available?

## Sources checked

* BotB paper draft: read in full.
* Breeze 2: abstract and indexed text ([JMIR](https://games.jmir.org/2022/3/e39186), [PMC9428773](https://pmc.ncbi.nlm.nih.gov/articles/PMC9428773/)). The full text was not reachable from this environment.
* Breeze 1: Shih et al., *Breeze: Smartphone-based Acoustic Real-time Detection of Breathing Phases for a Gamified Biofeedback Breathing Training*, IMWUT 3(4):152, 2019. Not yet read.
* [Breathing-Classification](https://github.com/tomaszsankowski/Breathing-Classification): inspected and used.
* [ESC-50](https://github.com/karolpiczak/ESC-50): used.
* YAMNet TFLite: `google/yamnet/tfLite/tflite/1` on Kaggle Models (Apache-2.0).
