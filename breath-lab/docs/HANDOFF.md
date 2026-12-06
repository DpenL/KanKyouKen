# Handoff: bring breath management into the VR sword game

This brief is for a Claude Code session running locally next to the game repository. It is self-contained. Read it first, then `docs/PROTOCOL.md`. Read `README.md` only for the evidence behind the numbers.

## 1. What exists

`breath-lab/` is a Python test bench that reimplements the breath detection behind *Breath of the Bow* (TU Delft). That game is a mindfulness archery game, and the method comes from *Breeze 2* (Lukic et al. 2022). Neither paper released code; this is a rebuild from the papers.

The pieces:

* **Detectors, pluggable** (`docs/DETECTORS.md`; every tool takes `--detector <spec>`):
  * `v2`: the breathing-classification-v2 transformer (Szymański et al. 2026, MIT) as ONNX. Best on real recordings of unseen people so far (0.71 balanced accuracy, 0.1 s lag). Runs on Windows with onnxruntime only.
  * `yamnet:<tag>`: YAMNet (TFLite) + a small dense head, the Breath of the Bow / Breeze 2 rebuild, with 0.975 s windows or 0.195 s snippets. 0.37–0.59 balanced accuracy on the same recordings.
  * `py:module:Class`: anything else (a belt, another model) without touching breathlab.
  * The same post-processing rules apply to all of them (`breathlab/pipeline.py`): argmax, Breeze 2 threshold/hold, or BotB's expected-phase bias.
* **`breathlab/events.py`:** turns noisy frames into gameplay events. It debounces phase changes and back-dates them to when they began, and reports breath cycles with their rate. It does not care where the samples come from.
* **`scripts/serve.py`:** a bridge that streams those events as JSON over localhost UDP. Sources:
  * `fake`: scripted breathing, needs only numpy. **Use this for all integration work.**
  * `mic`
  * `wav`
* **`integration/unity/BreathReceiver.cs`:** a reference receiver. It is **untested and was written without a Unity project**, so expect to fix small things. If the game is not Unity, port the ~100 lines.

Known numbers, so expectations are right:

* On 120 one-minute recordings of 10 unseen people (desktop/laptop mics, belt-labelled): v2 gets 0.71 balanced accuracy and a breath-rate error of about 2 bpm; the YAMNet heads get 0.37–0.59 and 6–7 bpm. Headset microphones and VR movement noise have not been tested (campus test: `docs/CAMPUS_TEST.md`).
* Delay: lag of the detector (v2 0.1 s; YAMNet 0.49 s or 0.1 s) + 0.2 s debounce + compute (v2 about 55–75 ms per decision on one or two CPU threads here).
* The live microphone loop has never run on real hardware; the cloud machine it was built on had no audio device.

The project owner will tune and calibrate input in the lab. **Your focus is the game side: a clean breath service, mechanics that use it, and logging.** Assume the input will change: microphone variants, maybe a belt or a controller resting on the belly.

## 2. Setup (local)

```bash
git clone -b ccr-b0c24ce9-n0rxkc https://github.com/DpenL/KanKyouKen && cd KanKyouKen/breath-lab
python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
python -m pytest                                   # model tests skip until the models exist
python scripts/serve.py --source fake --print      # watch the messages; Ctrl+C to stop
```

The fake source needs no model and no data. For the real microphone:

1. `pip install -e ".[live]"` (sounddevice + soxr; devices that only offer 48 kHz are resampled).
2. Get `models/v2_transformer.onnx` as in `docs/DETECTORS.md` (one 74 MB checkpoint download + `scripts/export_v2_onnx.py`).
3. `python scripts/mic_check.py --list`, then `python scripts/serve.py --source mic --device <id>`.
4. YAMNet heads (optional, not on Windows as far as we know): `fetch_assets.py`, `build_embeddings.py`, `train_head.py` as in the README.
5. Keep data and models out of the game repo: the v1 training data has no licence, and the v2 weights are MIT (keep the notice if you ship them).

## 3. Your steps

**Step 0: survey the game, then report back before writing code.** Find out:

* engine and version, XR stack (OpenXR, XR Interaction Toolkit, Meta SDK, …)
* **build target:**
  * PC VR / Link: the Python bridge can run next to the game.
  * Standalone Quest: it cannot. The detector would need an in-engine port (Unity Sentis or a TFLite plugin) or a companion PC. Flag this early: it shapes everything.
* how sword strikes are detected (velocity threshold, collider hit, target zones), and where the timestamp of a strike is available
* game state flow (menu, bout, rest), the opponent AI, and the existing HUD/UI
* any existing audio/microphone use: the game may already open the mic or play loud sound effects that the mic will pick up.

**Step 1: breath service.** Add one engine-side interface, so gameplay never talks to UDP directly. For example:

```
IBreathSource
  CurrentPhase, PhaseElapsed, RateBpm, LevelDb
  PhaseAt(unixTime) -> phase | unknown
  KnownUntil
  events OnPhase, OnBreath
```

Implement it with:

* `BridgeBreathSource`: wraps `BreathReceiver`.
* `DebugBreathSource`: e.g. hold a controller button = exhale, so the game can be played and tested without the bridge. This is worth doing first.

Later, an in-engine model or a sensor only needs a new implementation.

**Step 2: debug overlay in VR.** Show current phase, elapsed time, rate, level, lost messages and a 10 s phase strip. Calibration in the lab depends on it.

**Step 3: one mechanic** from §4, chosen by the owner. Expose every threshold as a tunable value, not a constant.

**Step 4: session logging.** Write one CSV/JSON per session in the game's persistent data path, with:

* strikes: Unix time, target, hit or miss, speed
* every `phase` and `breath` message
* game state changes.

This makes the lab sessions analysable without rerunning anything.

## 4. Mechanic menu for kendo (the owner decides; none of these are validated)

The key constraint is delay. Breath information about a moment arrives 0.3–0.7 s after it. Mechanics that **judge after the fact** work with either detector variant. Mechanics that must **react in the moment** need the 0.195 s variant, and even then they lag.

| Mechanic | Uses | Delay tolerant? |
|---|---|---|
| **Strike on the exhale.** A strike counts fully, or earns a bonus, if it lands during an exhale. This is loosely inspired by *ki-ken-tai-itchi* (spirit, sword and body as one). | `PhaseAt(strikeTime)` once `KnownUntil` passes it | yes, judged after the fact |
| **Kiai.** A loud vocal exhale around the strike, checked with a `level_db` peak within ±300 ms of the strike. | `level_db` from frames; works without the classifier | yes |
| **Composure between bouts.** A meter that fills with slow, even breathing (e.g. ≤ 8 breaths/min, steady cycle lengths). It is the BotB focus circle, reframed. | `breath` events | yes |
| **Opponent reads your breath.** The AI is likelier to attack while the player inhales. It is often taught that the moment of inhaling is an opening. | current phase | needs low delay; telegraph it softly |
| **Paced drill.** The game shows a breathing pacer, as in BotB, and sends `expect` messages to bias detection. | `phase` + `expect` | yes |

Things to check with the owner and an actual kendo practitioner, not to assume:

* how breathing and kiai are actually taught
* whether stomping (*fumikomi*) and swing sounds matter: the classifier was trained on breathing versus environmental sounds, not on shouts or stomps, so a kiai may come out as "exhale" or "none" — test it
* whether players should ever see the breath state, or only feel its effects.

## 5. Rules of thumb

* Never block the main thread on the socket (the receiver already uses a thread and a queue).
* Judge timing with `t_wall` against the strike's Unix time, never with "phase right now".
* Don't send `expect` unless the game really shows a pacer. Otherwise detection is biased toward what the game wants, not what the player does.
* Keep the protocol version check; ignore unknown fields.
* Commit to the game repo's own branch conventions. Do not copy breath-lab's data or models into it.

## 6. Open questions for the owner

1. Which mechanic(s) first?
2. Build target: PC VR or standalone?
3. Should breath be visible (HUD, pacer) or only implicit (scoring, AI)?
4. Who in the lab can advise on kendo breathing and kiai?
5. The BotB authors were asked for code and their trained model. If it arrives, it may replace the detector, but not the event layer or the protocol.
