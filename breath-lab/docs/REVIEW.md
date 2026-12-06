# breath-lab: review package (6 Dec 2026)

This is one document to judge the R&D state before moving on to integration. It covers what exists, what each claim rests on, which leads were followed or are blocked, and what to decide.

## 1. Bottom line

@@BOTTOM_LINE@@

## 2. How to review (pick a depth)

* **15 min:** read §1, §4 and §7.
* **45 min:** add §3 and §5, and skim `README.md` (results tables) and `docs/PROTOCOL.md`.
* **Hands-on:**
  ```bash
  cd breath-lab
  python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev,live]"
  python -m pytest
  python scripts/serve.py --source fake --print
  python scripts/play.py
  ```
  * The full test suite (36 tests) needs the model and data: `scripts/fetch_assets.py`, then the training commands in the README. Without them, the real-audio tests skip.
  * `serve.py --source fake` shows the game-facing messages; it needs no model.
  * `play.py` runs the live mic loop and is still untested on real hardware.

## 3. What exists (code)

| Part | File(s) | What it does | Tested how |
|---|---|---|---|
| Audio front end | `breathlab/audio.py` | 16 kHz mono, windows, Breeze-style tiling of short snippets | unit |
| Embedding | `breathlab/yamnet.py` | YAMNet TFLite → 1024-d (≈2–3 ms per inference on a server CPU) | smoke test on the real model |
| Classifier head | `breathlab/head.py` | dense 32 → 3 in numpy, Adam with early stopping; BotB and Breeze 2 recipes | unit (toy problem) + e2e |
| Game-aware post-processing | `breathlab/postprocess.py` | BotB ×1.3/×0.85 bias + per-phase prototypes; Breeze 0.3 threshold + 300 ms exhale hold | unit |
| Streaming detector | `breathlab/detector.py` | push audio chunks, get phase frames; time comes from the sample count, so runs are deterministic | unit (fake embedder) + e2e |
| Pacer, focus circle | `breathlab/pacer.py`, `focus.py` | BotB breathing patterns, the 28-day schedule, focus-circle mechanic | unit |
| Game events | `breathlab/events.py` | debounced phase changes back-dated to their real start, breath cycles, rate; works with any sensor | unit |
| Bridge to a game | `scripts/serve.py`, `docs/PROTOCOL.md`, `integration/unity/BreathReceiver.cs` | JSON over localhost UDP; sources fake, wav, mic | e2e (fake, wav); **the C# receiver is untested** |
| Reference model from the literature | `breathlab/v2_transformer.py` | the breathing-classification-v2 transformer, loaded as plain weights | used in the comparison |
| Evaluation | `scripts/train_head.py`, `evaluate_stream.py`, `eval_continuous.py`, `build_embeddings*.py` | cross-validation, simulated sessions, continuous labelled recordings | e2e on synthetic and real audio |
| Terminal prototype | `scripts/play.py`, `summarize_recording.py` | the BotB loop on mic or wav, with recording | e2e from wav; **never run on a live mic** |

Tests: 36 in total (29 unit/integration, 7 end-to-end on the scripts). The script tests were added in this round; before that, the code producing every reported number had no test.

## 4. Claims and the evidence behind them

@@CLAIMS@@

## 5. Leads: followed, blocked, open

| Lead | Status | What it gave |
|---|---|---|
| BotB BSG draft, BotB GALA WiP | read in full | the method; no code. Release at bullseye size; a detection-off mode |
| Breeze 2 (JMIR 2022) | read in full | the exact recipe (0.195 s tiling, swish, no class balancing, threshold, exhale hold); no code or data |
| Breathing-Classification v1 (Sankowski et al.) + its report PDF (Polish) | code and data used; report read | 1000 clips of ~3 s, nose and mouth plus mic-on-larynx; **random test split** (87%); tiling 0.5 s or 0.25 s snippets into 1 s worked "practically as well"; "the microphone type has a decisive impact"; earbud mics clearly worse; "not fully solved", usable for approximate breathing rate; **no licence** |
| **breathing-classification-v2** (Szymański, Sankowski, Sulewski, Czartowski, Medina Quero; arXiv:2611.16710, Nov 2026) | **new**; repo inspected, model and data used | MIT licence. A CNN + transformer on 3.5 s of context that decides every 0.2 s; continuous 60 s recordings labelled with a strain-gauge belt (tensometer); a 3-person training set and **13 unseen people** (2 h); a Flutter app; ONNX export (its weights file is missing from the repo, so the PyTorch checkpoint was used). Reported: 76.9% frame accuracy and 99.2% breath-cycle detection on unseen people |
| Web search for BotB code | none found | a TU Delft *Delta* article says BotB was released on Android (the page itself was not reachable) |
| Breeze 1 (IMWUT 2019) | **blocked** (ACM 403, ETH host unreachable) | — |
| "Optimizing MFCC Parameters for Breathing Phase Detection" (Sensors 2025; compares YAMNet, VGGish, MobileNetV2) | **blocked** (PMC and MDPI) | — |
| "Classification of Breathing Phase and Path with In-Ear Microphones" (PMC11510962) | **blocked** | the most relevant paper for headset mics |
| "Parallel Datasets for Classification of Respiratory Rhythm Phases" + its mostwiedzy.pl dataset | **blocked** | possibly more labelled data from the same group |
| Lukic 2021 (e22802), Miner CHI 2024, Rockstroh 2021, Asati 2019 | not read | VR and physiological context; none is a code or data source |
| Unity / Godot plugins | one search earlier | Breathing Labs Unity script (MIT, 2016, breath vs no breath only); qurihara JS (work in progress) |

You could fetch the four blocked papers through your institution and drop the PDFs in; I'll take them into account.

## 6. Known gaps and risks (honest list)

1. **No headset or VR microphone data at all.** Every number here is from desktop or smartphone microphones. This is the largest unknown.
2. **The live microphone loop has never run.** Real end-to-end delay is unmeasured; the numbers given are window arithmetic.
3. **Nose breathing is quiet.** The v2 recordings are all nose breathing, which is harder than mouth breathing. Kendo breathing and kiai are mostly mouth breathing and louder: easier for detection, but not represented in any data.
4. **No speech, shouting or game audio in the negatives.**
5. **Single trained heads, no tuning, no ensembles.** The spread between sessions and people is large, so small differences between variants are noise.
6. **Data licences.** v1 data has none, so it is for internal experiments only. The v2 repo is MIT; it is reasonable but not certain that this covers the recordings, so ask the authors before shipping anything trained on them.
7. **The Unity receiver is untested,** and the bridge assumes PC VR. Standalone headsets need the detector in-engine.

## 7. Decisions and questions for you

@@DECISIONS@@
