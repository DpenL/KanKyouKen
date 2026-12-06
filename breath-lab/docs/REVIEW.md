# breath-lab: review package (6 Dec 2026)

This is one document to judge the R&D state before moving on to integration. It covers what exists, what each claim rests on, which leads were followed or are blocked, and what to decide.

## 1. Bottom line

**The core is implemented, tested end to end and ready to review. But this round's main result is a negative one for the detector the papers use.**

* **On continuous real breathing, the papers' detector does poorly.**
  * The data: 2 h of 60 s recordings from 10 unseen people, nose breathing on smartphone-class mics, with labels from a breathing belt.
  * Breath of the Bow's YAMNet approach reaches **0.48 balanced accuracy**. Chance is 0.33.
  * Retrained on recordings from this same setup, it reaches 0.58.
* **The open MIT-licensed model from the dataset's authors does much better.**
  * It is the v2 transformer (arXiv:2611.16710).
  * It reaches **0.72**, and estimates breathing rate within about **2 breaths/min**, against about 6 for ours.
* **The earlier 0.75 from short-clip cross-validation overstated real use.** Clips are clean, single-phase snippets; real breathing has transitions, quiet nose breaths and no clean edges.

**Recommendation:**

* Keep everything *around* the detector: the game-aware post-processing, the event layer, the bridge and the evaluation tools. They don't depend on the model.
* Treat the detector itself as a replaceable part, with the v2 transformer as the leading candidate. Two things are still unknown:
  * **(a) how it does with a headset microphone.** No data of that kind exists yet.
  * **(b) whether it is affordable on the target device:** about 39 ms per decision here, against about 2 ms for YAMNet.
* One recorded lab session in the v2 format settles (a). The evaluator already reads that format.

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

| # | Claim | Evidence | Confidence |
|---|---|---|---|
| 1 | Neither BotB nor Breeze 2 released code or data | both papers read in full; web search; BotB authors not yet asked | high |
| 2 | On real continuous breathing, BotB's YAMNet detector is weak: 48% accuracy, 0.48 balanced (0.37–0.53 across the 8 desktop-trained variants), exhale recall 24%, rate error 6.3 bpm | `artifacts/continuous_eval.json` (120 recordings, 10 speakers by filename, 35,520 decisions) | high for this kind of data (nose breathing, phone mics); **unknown for headset or mouth breathing** |
| 3 | Clip-level cross-validation (0.75) overstates stream performance | claim 2 against the earlier LOSO; the v1 authors' own 87% also comes from a random clip split | high |
| 4 | Matching training data helps YAMNet (+0.1 balanced), but a gap to the v2 model remains (0.58 vs 0.72) | the same evaluation with heads trained on the v2 training split (3 people, none in the test set) | medium: single runs; the v2 model also uses 3.5 s of context, so architecture and context are confounded |
| 5 | The v2 transformer is the best detector found: 71% accuracy, 0.72 balanced, recall 0.73 / 0.69 / 0.73 (inhale / exhale / none), rate error 2.1 bpm, about 0.1 s lag | the same evaluation, authors' checkpoint, their streaming method | medium-high. We get about 6 points less than the paper's 76.9%, likely from evaluation details (we count 10 rather than 13 speakers, skip the first second, and used the checkpoint because the ONNX weights are missing) |
| 6 | Game-aware rules matter: BotB's bias raised the follower match from 0.56 to 0.66; filling prototypes under the *expected* phase lets noise and silence win | simulation from stitched clips | medium (simulation only; not repeated on continuous data, which has no pacer) |
| 7 | Event layer and bridge work and do not depend on the model | unit + e2e tests (fake and wav sources) | high in this container; the Unity receiver is untested |
| 8 | Compute: YAMNet about 2 ms per decision; v2 transformer about 39 ms (3 server CPU threads, full 3.5 s recomputed every 0.2 s) | timings from the evaluation | high here; **unknown on a headset**; v2 could be made cheaper by caching CNN features |
| 9 | The microphone matters most | v1 report ("decisive impact"; earbud mics clearly worse); Breeze 2 (phone vs headphones differ) | literature, consistent across sources |
| 10 | The breath-rate numbers are pessimistic for every model | our tracker's 0.2 s debounce is untuned, so flicker is counted as extra breaths | medium; tuning needs held-out data |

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

1. **Detector direction.** Options, not a verdict:
   * **(a)** Adopt the v2 transformer as the default detector. MIT licence, best numbers, fastest path. Its cost is compute, and it was trained on 3 people.
   * **(b)** Train the v2 architecture on your own lab recordings, starting from their weights.
   * **(c)** Keep YAMNet, which is cheap, and add a small temporal model over a sequence of its embeddings. This is untested; it would show whether context explains the gap.
   * **(d)** Use a non-microphone sensor: a belt, or the controller on the belly.
   * I'd lean to (a) as the baseline plus (b) once lab data exists, and keep YAMNet as the cheap comparison.
2. **Platform:** PC VR or standalone? This decides whether 39 ms per decision is fine or a problem, and whether the Python bridge can be used at all.
3. **First lab session (the integration test before game integration):**
   * **People and material:** 3–5 people on the target headset mic. Paced and free breathing, nose and mouth, a few minutes each with speech and shouting.
   * **Labels:** ideally from a respiration belt, as v2 did (does your chair have one?), or else from the pacer plus manual correction.
   * **Format:** save as 44.1 kHz wav plus `class,start_sample,end_sample` csv. `eval_continuous.py` then scores every detector on it unchanged.
   * **Also measure** the end-to-end delay with a clap test, and compute time on the target machine.
4. **Contacts:**
   * BotB authors: the questions in the README.
   * v2 authors (Gdańsk University of Technology): do the recordings fall under the MIT licence; the missing ONNX weights file; any headset data or cooperation.
5. **Blocked papers** (Breeze 1; Sensors 2025 MFCC comparison; in-ear phase/path paper; "Parallel Datasets"): fetch through your institution if you want them included.

Done since (7 Dec): the detector is a plug-in. Every tool takes `--detector <spec>` (`docs/DETECTORS.md`), v2 runs as ONNX without torch (parity with the authors' torch pipeline within 2e-6), mic input resamples from whatever rate the device offers, and `docs/CAMPUS_TEST.md` plans the first hardware session. Still open without input: test the debounce settings for breath counting on the v2 *training* split, which keeps the test people untouched.
