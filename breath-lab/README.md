# breath-lab

Test bench for **microphone-based breathing-phase detection** (inhale / exhale / not breathing), reimplemented from three papers:

* **BotB-BSG:** Bantă, Ciaś, Marossi, Oudhuis, Pavić, van der Weide, *Improving Attention Focus with Breath of the Bow: An Archery Game on Mindful Breathing*. TU Delft course paper draft (BSG 2026). This version has the most implementation detail: sec. 4, the 28-day schedule in Appendix A, and the 7-day playtest.
* **BotB-GALA:** Oudhuis, Bantă, Ciaś, Marossi, Pavić, van der Weide, Zaidi, Zheng, Hsieh, Sturrock, Bidarra, *Breath of the Bow: An Archery Game on Mindful Breathing*. GALA 2026 Doctoral Symposium & WIP, CCIS 3234, pp. 130–138, [doi:10.1007/978-3-032-44529-2_15](https://doi.org/10.1007/978-3-032-44529-2_15). This is the short published version. It drops the post-processing details and adds a few mechanics (see below).
* **Breeze 2:** Lukic, Teepe, Fleisch, Kowatsch, *Breathing as an Input Modality in a Gameful Breathing Training App (Breeze 2)*. JMIR Serious Games 10(3):e39186, 2022, [doi:10.2196/39186](https://doi.org/10.2196/39186). Read in full. BotB follows its detection method.

This is an independent reimplementation built from the papers' text. It is **not** the authors' code: neither paper publishes code or training data.

**Local session / next steps:** [docs/START_HERE.md](docs/START_HERE.md) (repo split, integration branch, review list).
**Reviewing the state:** start with [docs/REVIEW.md](docs/REVIEW.md) (bottom line, claims with evidence, leads, decisions).
**Detectors:** [docs/DETECTORS.md](docs/DETECTORS.md) (one interface; v2, YAMNet heads or your own class in every tool). **Hardware test:** [docs/CAMPUS_TEST.md](docs/CAMPUS_TEST.md).

**Using it from a game:** `scripts/serve.py` streams debounced breath events (`phase`, `breath`, per-frame level) as JSON over localhost UDP, from the microphone or from a scripted `fake` source that needs no model. See [docs/PROTOCOL.md](docs/PROTOCOL.md), the Unity reference receiver in `integration/unity/`, and the handoff for game integration in [docs/HANDOFF.md](docs/HANDOFF.md).

## Pipeline

```
mic ─▶ 16 kHz mono ─▶ audio per decision ─▶ YAMNet (TFLite) ─▶ 1024-d embedding ─▶ dense(32) ─▶ dense(3, softmax)
        0.975 s window (BotB as written)     or   0.195 s snippet tiled ×5 to 0.975 s (Breeze 2)
    ─▶ decision rule:  BotB: bias ×1.3/×0.85 toward pacer phase (+ optional prototype buffers of 50)
                       Breeze 2: exhale if p≥0.3, else inhale if p≥0.3, else none; then hold exhale 300 ms
    ─▶ phase ─▶ FocusCircle (shrinks while phase == pacer; release at bullseye size) ─▶ random point in circle
```

| Module | What it does |
|---|---|
| `breathlab/audio.py` | Loading, resampling to 16 kHz mono, framing, `to_yamnet_input` (window as is, or tiled snippet) |
| `breathlab/yamnet.py` | YAMNet TFLite (the variant with an embeddings output) through `ai-edge-litert` |
| `breathlab/head.py` | The 1024→32→3 head (ReLU or swish), a numpy trainer that follows the Breeze 2 recipe, and JSON weights, so a port to GDScript or C# is two matmuls |
| `breathlab/postprocess.py` | BotB bias and prototypes, the Breeze 2 threshold rule and its 300 ms exhale hold, all switchable |
| `breathlab/pacer.py` | Breathing patterns (`4-4`, `4-7-8`, `4-4-4-4`, …), the breath-bubble size, and the 28-day schedule (BotB-BSG Appendix A) |
| `breathlab/focus.py` | Focus circle, the shot, and the GALA "detection off" mode (circle shrinks automatically) |
| `breathlab/detector.py` | Streaming detector. Push audio chunks of any size and get decisions. Time comes from the sample count, so mic, file and simulation behave the same |

## What each paper specifies, and what is assumed here

| Detail | Breeze 2 | BotB-BSG / GALA | Here |
|---|---|---|---|
| Audio per decision | **0.195 s snippet, tiled ×5** to YAMNet's 0.975 s input | "short (0.975 s) windows" | both (`--input-s`) |
| Decision rate | every frame (~30 Hz) on the latest snippet | not stated | 0.25 s hop for windows, 0.195 s for snippets |
| Head | dense 32 **swish** → 3 softmax; Adam, batch 32, early stopping (patience 10, restore best); 1000 models trained, best 3 kept | "two-layer dense network" | `--recipe breeze2` (swish) or `botb` (ReLU); numpy trainer |
| Class balancing | **none, on purpose** ("discourage false positives on breathing sounds") | not stated | `breeze2`: none; `botb`: balanced weights |
| Decision rule | threshold 0.3, exhale checked first, then inhale | bias ×1.3/×0.85 toward the pacer phase, then nearest of 3 prototypes (buffers of 50) | both |
| Exhale heuristic | hold exhale for 300 ms after each detection (resets) | – | `exhale_hold_s=0.3` |
| Which prototype buffer a new vector joins | – | **not stated** | `store="assigned"` (default) or `"expected"` |
| Negatives | ESC-50 **without its breathing class**, folds 1/2/3 for train/val/test, plus lab silence | ESC-50 | ESC-50 minus breathing, plus the dataset's silence clips |
| Breath data | Shih et al. 2019 recordings (20 people, studio mic) plus their own airflow exhalations; **not public** | Sankowski Breathing-Classification | Sankowski (no licence) |
| Focus circle | – | shrinks while matching, "lenient", release at bullseye size; GALA: optional **detection off**, shrinking "slowly automatically" | 16 s of matching to full focus; no regrowth; auto mode takes 30 s (all assumed) |
| Holds in patterns | – | Appendix A notation | treated as `none` |

## Quickstart

```bash
cd breath-lab
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"            # add ".[live]" for the microphone (sounddevice/PortAudio)

python scripts/fetch_assets.py                                             # YAMNet + both datasets into data/
python scripts/build_embeddings.py                                         # 0.975 s windows  -> data/embeddings.npz
python scripts/build_embeddings.py --snippet 0.195 --out data/embeddings_snip195.npz   # Breeze-2 snippets

# variant = audio length x training recipe
python scripts/train_head.py --cv --recipe botb    --tag w975_botb                      # cross-validation by session
python scripts/train_head.py      --recipe botb    --tag w975_botb                      # head + held-out split
python scripts/train_head.py      --recipe breeze2 --emb data/embeddings_snip195.npz --tag s195_breeze2

python scripts/evaluate_stream.py --tag w975_botb --out artifacts/stream_w975_botb.json
python scripts/evaluate_stream.py --tag s195_breeze2 --input-s 0.195 --hop 0.195 --out artifacts/stream_s195_breeze2.json
python scripts/export_dashboard_data.py                                    # package results for the status page

python scripts/play.py --pattern 4-4 --record runs/me1                     # mic, default detector, BotB rule
python scripts/play.py --detector yamnet:s195_breeze2 --rule breeze

# any detector, any tool (docs/DETECTORS.md): v2 | v2:torch,path=.. | yamnet:<tag> | py:module:Class
python scripts/export_v2_onnx.py --checkpoint best_model_epoch_31.pth      # -> models/v2_transformer.onnx
python scripts/mic_check.py --detectors v2 yamnet:w975_botb --record runs/mic1
python scripts/serve.py --source mic --detector v2                         # bridge to the game
python scripts/eval_continuous.py --v2 <checkout> --detectors v2 yamnet:w975_botb --rules argmax thr03
python scripts/summarize_recording.py runs/me1.csv
python -m pytest
```

## Results (CPU, this container, December 2026)

All splits are **by recording session**. The breath data has 8 sessions recorded on 4 days, and a random split would leak speaker and room. Balanced accuracy = mean recall over the 3 classes, the same metric as Breeze 2's 74%. Their 74% comes from their own data, so it is not directly comparable.

**Window classifier, leave-one-session-out (6 folds):**

| variant | audio / decision | balanced acc. (argmax) | with 0.3 threshold rule | test: ESC-50 called breath |
|---|---|---|---|---|
| `w975_botb` | 0.975 s | **0.745 ± 0.034** | 0.752 | 4.8 % |
| `w975_breeze2` | 0.975 s | 0.677 ± 0.070 | 0.705 | 1.3 % |
| `s195_botb` | 0.195 s | 0.673 ± 0.020 | 0.679 | 11.7 % |
| `s195_breeze2` (Breeze 2 recipe) | 0.195 s | 0.562 ± 0.058 | 0.605 | 2.6 % |

The earlier sklearn-trained head reached 0.764. The numpy trainer, which follows the Breeze 2 recipe, lands about 2 points lower.

**Simulated sessions** (`evaluate_stream.py`, 12 sessions from held-out clips). "Match" is the share of inhale/exhale pacer frames where the detection equals the pacer. It should be high for a player who follows the pacer, and low for noise and for silence.

| variant · rule | follower match | follower → full focus | noise match | silence match |
|---|---|---|---|---|
| w975_botb · raw argmax | 0.56 | 26.2 s | 0.04 | 0.04 |
| w975_botb · **bias only** | **0.66** | **22.8 s** | 0.04 | 0.06 |
| w975_botb · bias + prototypes (`assigned`) | 0.66 | 22.6 s | 0.05 | 0.07 |
| w975_botb · bias + prototypes (`expected`) | 0.68 | 22.2 s | **0.54** ✗ | **0.51** ✗ |
| w975_botb · Breeze rule + 300 ms hold | 0.58 | 28.9 s | 0.06 | 0.08 |
| s195_breeze2 · Breeze rule + 300 ms hold | 0.48 | 24.5 s | 0.03 | **0.01** |
| s195_breeze2 · bias only | 0.45 | 26.9 s | 0.02 | 0.00 |
| s195_botb · bias only | 0.76 | 20.2 s | 0.07 | **0.81** ✗ |

What this shows, on this small dataset:

1. **BotB as written (0.975 s windows plus the pacer bias) is the most accurate option here.** The bias accounts for most of the gain. Prototype buffers with `store=assigned` add almost nothing.
2. **`store=expected` can be exploited in every variant.** Noise or silence ends up matching the pacer about 50% of the time. This is the most important question for the author.
3. **Breeze 2's 0.195 s snippets** give a decision about every 0.2 s instead of a window that spans the last second. With Breeze's recipe (no class balancing, 0.3 threshold, 300 ms exhale hold), noise and silence almost never count as breathing. The cost is lower recall of real breathing on this data. Breeze trained on 20 people with a studio microphone, so the gap may be our data rather than the method.
4. **Short snippets with a class-balanced head mistake silence for breathing** (silence match 0.81). That supports Breeze 2's decision not to balance classes.
5. A player lagging the pacer by 1 s still reaches focus with the bias-only rule, at about 28 s instead of about 23 s.

### Continuous recordings of unseen people (the most realistic test so far)

`scripts/eval_continuous.py` on breathing-classification-v2's `eval_unseen_people` split: 120 recordings of 60 s, 10 speakers by filename (the paper says 13), nose breathing on smartphone-class mics, labels from a respiration belt. Each detector decides every 0.2 s from past audio only. Ground truth is the majority label per 0.2 s.

| Detector | Trained on | Accuracy | Balanced acc. | Exhale recall | Rate error (bpm) | Lag |
|---|---|---|---|---|---|---|
| YAMNet 0.975 s, BotB as written | v1 desktop clips | 0.48 | 0.48 | 0.24 | 6.3 | ≈0.5 s |
| YAMNet 0.195 s, Breeze 2 recipe + threshold | v1 desktop clips | 0.42 | 0.49 | 0.19 | 6.9 | ≈0.1 s |
| YAMNet 0.975 s, BotB recipe | v2 training split (3 people) | 0.57 | 0.59 | 0.50 | 6.8 | ≈0.5 s |
| YAMNet 0.195 s, BotB recipe | v2 training split | 0.54 | 0.57 | 0.49 | 6.5 | ≈0.1 s |
| **v2 transformer (authors' checkpoint)** | v2 training split | **0.71** | **0.72** | **0.69** | **2.1** | ≈0.1 s |

Mean true rate is about 11 breaths/min. The rate errors come from our untuned 0.2 s debounce, so they penalise flickering detectors. All rows are in `artifacts/continuous_eval.json`.

How to read this:
* Clip-level cross-validation (above) overstated stream performance.
* Matching training data helps YAMNet, but does not close the gap to a model with 3.5 s of temporal context.
* No headset data exists yet, so none of this says how any detector does in VR.

## Known limitations

* **Dataset licence:** `Breathing-Classification` has no licence file, so use it for internal experiments only. ESC-50 is CC BY-NC.
* **Small data:** about 1000 clips and 44 min from 8 sessions, probably 1–3 speakers, desktop microphones. Expect a domain shift with VR or headset microphones close to the mouth. Breeze 2 also found a difference between headphone and smartphone microphones: on smartphones, exhale detection was better and inhale detection worse.
* **Simulated breaths are short:** the clips last about 2–2.5 s, shorter than real paced breaths, so the stream numbers are only useful for comparing variants. For real numbers, record with `play.py --record` and annotate.
* **No speech in the negatives,** so the "talking" exploit is only approximated.
* **Airflow exhalations are missing.** Breeze 2 added exhalations blown at the microphone as their own data subset. Our data doesn't have them, and VR headset microphones would be strongly affected by this.
* **No model ensemble or threshold tuning.** Breeze 2 picked the best 3 of 1000 trained models. Here a single model is trained and nothing is tuned.

## Questions for the BotB author (Waded Oudhuis; GALA corresponding author: Rafael Bidarra)

1. Window length: are the 0.975 s windows really what runs in the game, or do you use Breeze 2's 0.195 s tiled snippets? How often does inference run on Android?
2. Which prototype buffer does a new vector join, the assigned phase or the expected phase? How do the buffers start?
3. Head training: activation, class balancing, epochs. Did you remove ESC-50's breathing class? Do you use a threshold rule or argmax?
4. Focus circle: shrink rate, how lenient it is (regrowth?), whether holds count, and how fast the "detection off" mode shrinks.
5. Can you share the code, the `.tflite` head, or the Godot/Android plugin? Which microphone settings do you use (automatic gain control and noise suppression on or off)?
6. Do you have recordings or detection accuracy from the 7-day playtest, and is the 28-day State-MAAS study running?

## To-dos (as of 6 Dec 2026)

* **Project owner:** sketch the use cases (headset, seated or moving, shared room or not, one game or a shared breathing layer). Contact the authors with the questions above. Decide where live tests run (laptop via Remote Control, or run `play.py --record` locally). Record paced breathing through the target headset microphone.
* **Bench (next):** test the live mic loop and measure delay on a real device. Retrain and re-evaluate on headset recordings, with speech and room noise added as negatives. Optionally add a Breeze-style ensemble and threshold tuning. Port to the chosen engine once use cases are fixed.
* **Authors (if willing):** code, the `.tflite` head or the plugin; playtest recordings or accuracy numbers.

## Sources

* BotB-BSG draft and BotB-GALA (CCIS 3234): both read in full.
* Breeze 2 (JMIR Serious Games 2022): read in full. It has no code or data release; its only code link is YAMNet.
* Breeze 1: Shih et al., IMWUT 3(4), 2019, [doi:10.1145/3369835](https://doi.org/10.1145/3369835). Its data set is the base of Breeze 2's. Not read.
* Lukic et al. 2021, JMIR Serious Games 9(1):e22802: Breeze physiological study. Cited by GALA. Not read.
* VR breathing work cited by GALA: Miner et al. 2024 (CHI, *Stairway to Heaven*, VR with a respiration sensor) and Rockstroh et al. 2021 (*Flowborne VR*; tracks breathing with a VR controller on the belly). Not read in full.
* Szymański, Sankowski, Sulewski, Czartowski, Medina Quero, *Acoustic Respiratory Phase Detection on Mobile Devices*, arXiv:2611.16710 (Nov 2026). Read via its HTML version; code, models and data at [breathing-classification-v2](https://github.com/peterprospl12/breathing-classification-v2) (MIT). Used for the continuous evaluation and as a reference model.
* Sankowski et al., *Breath Detection from a Microphone Using Machine Learning*, TASK Quarterly 2025: the report PDF in the v1 repo (Polish) was read; the journal page was unreachable.
* Blocked from this environment (ask for the PDFs): Breeze 1 (ACM); *Optimizing MFCC Parameters for Breathing Phase Detection* (Sensors 2025); *Classification of Breathing Phase and Path with In-Ear Microphones* (PMC11510962); *Parallel Datasets for Classification of Respiratory Rhythm Phases*.
* [Breathing-Classification](https://github.com/tomaszsankowski/Breathing-Classification) (inspected and used), [ESC-50](https://github.com/karolpiczak/ESC-50) (used), and YAMNet TFLite `google/yamnet/tfLite/tflite/1` on Kaggle Models (Apache-2.0).
