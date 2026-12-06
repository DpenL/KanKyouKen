# Start here: handoff to a local Claude Code session

This is for the owner and a Claude Code session on the owner's laptop. It covers three things:
* moving breath-lab into its own repository
* starting an integration branch in the VR fencing game
* preparing tomorrow's campus hardware test

It ends with the owner's review list. Everything else is linked from here.

**To start, open Claude Code in the folder that contains `KanKyouKen/` and `vr-app-historical-fencing/`, then paste:**

> Read `KanKyouKen/breath-lab/docs/START_HERE.md` and follow it step by step. Ask me before creating any GitHub repository, before pushing, and before changing the game's build settings or packages. Report after each step.

---

## 1. State in brief (7 Dec 2026)

* **What breath-lab is:** a Python test bench for detecting the breathing phase (inhale / exhale / none) from a microphone, for VR games. It started as a rebuild of *Breath of the Bow* (TU Delft) and *Breeze 2*.
* **Detectors are interchangeable** (`docs/DETECTORS.md`). Every tool takes `--detector <spec>`:
  * `v2`: the transformer of Szymański et al. 2026 (MIT), run as ONNX. Best so far, at 0.715 balanced accuracy on 10 unseen people.
  * `yamnet:<tag>`: our rebuilt YAMNet heads. 0.37–0.59 on the same data.
  * `py:module:Class`: your own detector.
* **The game-side layer doesn't depend on the detector:**
  * post-processing rules
  * a debounced event tracker
  * a UDP bridge to the game (protocol v1, `docs/PROTOCOL.md`)
  * an untested Unity receiver
* **Evidence:** 46 tests. The evaluator on continuous, belt-labelled recordings reproduces the pre-refactor numbers exactly.
* **Never tested:** a headset microphone, a live microphone at all (the cloud machine had no audio device), VR movement noise, and the Unity receiver compiling.

## 2. Step A: move breath-lab into its own repository

Why: breath-lab has nothing to do with the rest of KanKyouKen, and the game should depend on a small, versioned thing.

1. **Make sure the branch is current:**
   ```bash
   cd KanKyouKen && git fetch origin && git checkout ccr-b0c24ce9-n0rxkc && git pull
   ```
2. **Split with history:**
   ```bash
   git subtree split -P breath-lab -b breath-lab-only
   ```
   This creates a branch whose root is breath-lab, keeping its commits.
3. **Create the new repository.** Ask the owner for the name, e.g. `breath-lab`, and for private vs public. Private is suggested until the data-licence questions in §5 are answered. Then:
   ```bash
   mkdir ../breath-lab && cd ../breath-lab && git init -b main && git pull ../KanKyouKen breath-lab-only
   git remote add origin <new repo URL> && git push -u origin main
   ```
4. **Check before pushing:**
   * `git ls-files | grep -E "\.(npz|onnx|pth|tflite|wav)$|^data/|^models/|^artifacts/"` must print nothing. Data and models stay out of git.
   * `.gitignore` is in place.
5. **Fix the paths:**
   * `docs/HANDOFF.md` §2 and `docs/CAMPUS_TEST.md` §1 still clone `KanKyouKen` on branch `ccr-b0c24ce9-n0rxkc`. Change them to the new repository.
   * The prompt in `CAMPUS_TEST.md` §4 has a `../KanKyouKen/breath-lab` path. Fix it too.
6. **Add a `LICENSE`.** The owner decides which. Add `NOTICE.md`:
   * The v2 transformer architecture is re-declared from breathing-classification-v2 (MIT, Szymański, Sankowski et al.). Include their copyright line if the weights or the exported ONNX are ever distributed.
   * The v1 Breathing-Classification data has no licence: internal use only.
7. **Tag the state that the game will pin:** `git tag v0.2.0` (pluggable detectors, protocol v1).
8. **Leave the KanKyouKen branch as it is.** Delete it only if the owner asks.

## 3. Step B: set up breath-lab on the laptop

Follow `docs/CAMPUS_TEST.md` §1. In short:

```bash
python -m venv .venv && .venv\Scripts\activate          # Windows; macOS/Linux: . .venv/bin/activate
pip install -e ".[dev,live]"
python -m pytest -q
pip install -e ".[compare,onnx]"
curl -LO https://raw.githubusercontent.com/peterprospl12/breathing-classification-v2/main/breathing_model/model/transformer/best_models/best_model_epoch_31.pth
python scripts/export_v2_onnx.py --checkpoint best_model_epoch_31.pth     # -> models/v2_transformer.onnx, prints parity
python -m pytest -q tests/test_detectors.py                              # the v2 test runs now instead of skipping
python scripts/mic_check.py --list
python scripts/mic_check.py --seconds 30
```

Report to the owner:
* `ms/decision` from the mic-check summary (it must be well below 100 ms)
* whether the phases follow your breathing
* whether `pip` installed `ai-edge-litert` on Windows. I expect it not to; the YAMNet heads are then unavailable on that machine, and that's acceptable.

## 4. Step C: integration branch in `vr-app-historical-fencing`

The game doesn't import breath-lab. The bridge runs as a separate process and sends UDP, so the game needs only the receiver code and the protocol.

1. **Survey first and report, before any code** (`docs/HANDOFF.md` §3 step 0):
   * engine and version, XR stack
   * **build target**: PC VR / Link, or standalone headset (decides the network setup and which mic can be used; `CAMPUS_TEST.md` §1)
   * how strikes are detected and timestamped
   * game states
   * any existing mic or audio use
2. **Branch:** `git checkout -b breath-integration`. Ask the owner if they prefer another name.
3. **Bring in the receiver.** Copy `integration/unity/BreathReceiver.cs` into the game, e.g. under `Assets/Breath/`, with a header comment naming the breath-lab repo, the tag (`v0.2.0`) and the protocol version.
   * Copying is chosen over a git submodule or a UPM package because it's a single file and the game shouldn't need Python on build machines.
   * Revisit this if the receiver grows, or if the detector moves into the engine.
4. **Do HANDOFF.md §3 steps 1, 2 and 4:**
   * a breath-source interface with a bridge source and a debug source (hold a button = exhale)
   * an in-VR debug overlay (phase, elapsed time, rate, level, lost messages, detector name from `hello`, a 10 s strip)
   * session logging
   * No breath-driven gameplay yet.
   * Optional and cheap: log the breath phase at each strike time, as data only.
5. **Test in the editor** against `python scripts/serve.py --source fake --print`, then with `--source mic`. Commit on the branch. Push only after the owner says so.

## 5. The owner's review list

This collects REVIEW.md §7, what changed since then, and what only you can judge. Tick items off or answer them inline.

**Look at (about 30 min)**
- [ ] `docs/REVIEW.md` §1 and §4: the bottom line and the claims table. Is the evidence enough for you, given that every number comes from desktop or smartphone mics?
- [ ] `artifacts/continuous_eval.json`, or the status page: v2 at 0.715 vs the YAMNet heads at 0.37–0.59, and the rate error of 2.1 vs about 6 bpm.
- [ ] `docs/DETECTORS.md`: is the spec scheme what you want? Every tool takes `--detector`; a detector reports `t` (the moment described) and `t_emit` (when it became available).
- [ ] `docs/PROTOCOL.md`: the message set the game will depend on (`hello` now carries the detector; `info` carries the mic). Freeze it as v1?

**Decide**
- [ ] **Detector direction** (REVIEW §7.1). The options, with my lean:
  * (a) v2 as the default. I lean to this as the baseline.
  * (b) Retrain v2 on lab recordings, once lab data exists. I lean to this as the follow-up.
  * (c) YAMNet plus a temporal model.
  * (d) A non-mic sensor.
  * Keep YAMNet as the cheap comparison either way.
- [ ] **Platform:** PC VR or standalone? On standalone, the Python bridge can't use the headset mic, and v2 would need an in-engine port (Unity Sentis imports the ONNX; this is untested).
- [ ] **Default rule:** the bridge now defaults to `argmax`, which is what was measured; `play.py` still defaults to Breath of the Bow's rule (`botb`). Keep it that way?
- [ ] **New repo:** name, visibility, licence (§2).
- [ ] **What the kendo game should do with breath.** HANDOFF §4 has the options; none is validated.

**Verify yourself (things I couldn't)**
- [ ] The live mic works on your laptop and on the campus PC (the 48 kHz path is tested only against a simulated device).
- [ ] The headset mic: is nose breathing detected at all? Mouth breathing? Kiai? Sword-swing and footstep noise?
- [ ] End-to-end delay: a clap test against the overlay. The expected order is 0.3–0.5 s.
- [ ] `BreathReceiver.cs` compiles and receives messages.

**Ask other people**
- [ ] v2 authors (Gdańsk University of Technology): do the recordings fall under MIT? Do they have headset data, or interest in cooperating?
- [ ] BotB authors: the questions in the README.
- [ ] Does your chair have a respiration belt? It would give real labels for lab recordings.
- [ ] Blocked papers (REVIEW §5): fetch through your institution if you want them included.

**Open but low priority**
- [ ] Tune the debounce for breath counting on the v2 *training* split.
- [ ] Wrap the v1 authors' detectors through `py:`, with weights loaded as plain tensors, never by running their code.
- [ ] A non-audio source loop in the bridge (for a belt or controller sensor).

## 6. Rules for the local session

* Never commit data, models, recordings or `runs/`. The v1 data has no licence, and recordings of people are personal data.
* Don't execute code downloaded from third-party repos. Re-declare architectures and load weights with `torch.load(..., weights_only=True)`, as `breathlab/v2_transformer.py` does.
* Treat numbers as provisional until they come from headset-mic recordings. When reporting, say which data a number comes from.
* Ask the owner before creating repositories, pushing, changing the game's build target, project settings or packages, or adding breath-driven gameplay.
