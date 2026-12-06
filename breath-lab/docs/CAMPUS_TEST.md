# Campus day: breath detectors in vr-app-historical-fencing

This is written without having seen the game repo, which is on your laptop and not reachable from the cloud session. So it covers what is certain: the bridge, the detectors and the measurements. It also includes a prompt for a local Claude Code session that can see the game and wire it in (§4). The order is chosen so that **the day is useful even if the game integration doesn't work**: mic recordings and live detector checks on the real headset are the biggest unknown in the review (REVIEW.md §6), and they need no game.

## 1. Tonight, on the laptop (about 30–45 min)

**First, decide one thing: where does the game run?**

| Build | Bridge runs on | Microphone | Settings |
|---|---|---|---|
| **PC VR** (Link / Air Link / SteamVR, game runs on the PC) | the same PC | the headset mic shows up as a Windows input device (e.g. "Headset Microphone (Oculus Virtual Audio Device)") | defaults: everything on 127.0.0.1 |
| **Standalone** (APK on the headset) | a PC on the same Wi-Fi | **not** the headset mic: the PC's mic, or a clip-on/USB mic on the player | `serve.py --host <headset-ip> --listen-host 0.0.0.0`; in Unity: `listenOnAllInterfaces = true`, `bridgeHost = <PC-ip>`; Android needs the INTERNET permission; campus Wi-Fi often blocks device-to-device traffic, so a phone hotspot is the fallback |

Standalone with the headset's own mic means running the detector on the headset. That is a port, e.g. Unity Sentis importing `v2_transformer.onnx`. It is not ready for tomorrow.

**Install** (Windows; in PowerShell use `.venv\Scripts\activate`):

```bash
git clone -b ccr-b0c24ce9-n0rxkc https://github.com/DpenL/KanKyouKen && cd KanKyouKen/breath-lab
python -m venv .venv && .venv\Scripts\activate
pip install -e ".[dev,live]"                 # onnxruntime is included; YAMNet's LiteRT is skipped on Windows
python -m pytest -q                          # model tests skip until the models exist
python scripts/serve.py --source fake --print   # no model needed; Ctrl+C
```

**Get the v2 model.** This is the best detector so far: 0.71 balanced accuracy on unseen people, against 0.37–0.59 for the YAMNet heads. It runs on Windows.

```bash
pip install -e ".[compare,onnx]"             # torch etc., only for the export (~1 GB download)
curl -LO https://raw.githubusercontent.com/peterprospl12/breathing-classification-v2/main/breathing_model/model/transformer/best_models/best_model_epoch_31.pth
python scripts/export_v2_onnx.py --checkpoint best_model_epoch_31.pth   # prints the parity check; exits 1 if it fails
python -m pytest -q tests/test_detectors.py  # the v2 ONNX test now runs instead of skipping
```

If the torch install is a problem, an alternative is for me to hand you the 43 MB ONNX file directly. MIT allows that with the licence notice. Say where it should go (it should not go into the git repo).

**YAMNet heads on Windows:** LiteRT has no Windows wheels as far as I know. If you want the YAMNet heads for comparison, these are the options:
* `pip install ai-edge-litert`, and if it fails, skip them;
* use WSL, but mic access there is awkward;
* bring a Linux or macOS machine.

v2 alone is enough for tomorrow.

**Smoke test with the laptop mic:**

```bash
python scripts/mic_check.py --list
python scripts/mic_check.py --seconds 30           # breathe through the nose, then talk, then stay silent
```

Look at the summary line. `ms/decision` must stay well below 100 ms for a 200 ms hop, because the game will compete for CPU. In this container it was 55–75 ms on 1–2 threads. If it's too slow, try `--detectors "v2,threads=2"` or `"v2,hop=0.3"`.

## 2. On campus, before the game (20–30 min, worth doing even if nothing else works)

For **each** microphone you can use (headset mic via Link, laptop mic, any clip-on):

1. Check it live: `python scripts/mic_check.py --device <id> --seconds 60`. Breathe normally through your nose for 20 s, then through your mouth, then talk, then make sword swings with your feet stamping, then stay silent. Write down what each detector showed.
2. Record paced breathing with weak labels: `python scripts/play.py --device <id> --pattern 4-4 --targets 99 --record runs/<mic>_paced_1`. Follow the pacer for about 2 minutes, then Ctrl+C. This saves the WAV plus a CSV with the pacer phase per decision. If the player follows the pacer, those phases are approximate labels.
3. Record free breathing during actual fencing movement: `python scripts/mic_check.py --device <id> --seconds 120 --record runs/<mic>_fencing_1`. This gives no labels, but it is the realistic noise case: cloth, steps, controller clicks, the game's own sound.

`runs/` is not in git. Send me the WAVs and CSVs afterwards (zip in the project folder or a drive link). They let me measure what nothing so far could measure: the headset mic, VR movement noise and room acoustics.

## 3. In the game

```bash
python scripts/serve.py --source mic --device <id>            # default detector: v2, rule argmax
python scripts/serve.py --source mic --device <id> --print    # see every message, for debugging
```

* Start the bridge **before** the game, or at any time: it's UDP, so there's no connection to set up.
* `--rule argmax` is the default because that is the configuration we measured. `--rule botb` biases detection toward whatever the game says it expects (`expect` messages). Use it only for paced exercises, and remember that it makes detection agree with the game.
* Check: the debug overlay (handoff step 2) should show phase changes within about 0.3–0.5 s of your breathing. That is v2's 0.1 s lag plus 0.2 s debounce plus compute. If the phase shows `none` most of the time, check the level first: `level_db` near -70 means the wrong device or a muted mic.

**What to note during play.** These are the things I can't get from recordings:
* Does the phase feel late?
* Does the game's own audio or haptics trigger false breaths?
* Does a shout (kiai) register as exhale? It probably does, and for kendo that might even be desired.
* Does breathing through the nose get detected at all with the headset mic, and how close is the mic to the nose and mouth?

## 4. Prompt for a local Claude Code session in the game repo

Open Claude Code in `vr-app-historical-fencing` and paste:

> Read `../KanKyouKen/breath-lab/docs/HANDOFF.md`, `docs/PROTOCOL.md` and `docs/CAMPUS_TEST.md` (adjust the path to wherever breath-lab is). The goal for tomorrow is a hardware test on campus. Breath detection must be visible and logged in this game. No finished mechanic is needed yet.
>
> 1. Do the HANDOFF step 0 survey: engine/version, XR stack, build target (PC VR vs standalone), how sword strikes are detected and timestamped, game states, and any existing mic or audio use. Report it to me before changing code, and especially say whether the bridge can reach the game (CAMPUS_TEST §1 table).
> 2. Then, on a new branch: add `BreathReceiver.cs` (from breath-lab `integration/unity/`, fix compile issues) behind a small breath-source interface. Add a debug source (hold a controller button = exhale) and an in-VR debug overlay: phase, phase elapsed, rate, level_db, lost messages, the detector name from `hello`, and a 10 s phase strip. Add session logging (strikes with Unix time, every phase/breath message, game state changes) to a file in the persistent data path.
> 3. Test it against `python scripts/serve.py --source fake --print` in the editor before building.
> 4. Make no gameplay changes driven by breath unless I ask. If it's cheap, add one toggleable, clearly experimental hook: log for each strike the breath phase at the strike time (`PhaseAt(strikeTime)`). That is the kendo question (strike on exhale) as data only.
>
> Ask me before anything that changes the build target, project settings, or packages.

## 5. If something fails

| Symptom | Likely cause / fix |
|---|---|
| `models/v2_transformer.onnx not found` | run the export (§1), or use a YAMNet head where LiteRT installs |
| no messages in Unity | firewall prompt for Python/Unity, wrong port (game listens 9763, bridge listens 9764), standalone build still on 127.0.0.1 |
| mic_check `level` stays near -70 dB | wrong `--device`, or Windows privacy setting "let desktop apps access your microphone" |
| `Invalid sample rate` from sounddevice | the device doesn't offer 44.1 kHz (v2) or 16 kHz (YAMNet). Workaround for now: pick the same device's WASAPI/MME variant from `--list`. Opening at the native rate and resampling isn't built yet; tell me if you hit this |
| phases flicker | raise `--min-dwell` (0.3–0.4) |
| everything is `exhale` during sword swings | that is the movement-noise case; record it (§2.3), it is exactly the data we need |
