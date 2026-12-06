"""Terminal prototype of the Breath-of-the-Bow loop: pacer -> detection -> focus circle -> shot.

  python scripts/play.py                       # live microphone (needs: pip install sounddevice)
  python scripts/play.py --pattern 4-7-8 --targets 3
  python scripts/play.py --from-wav some.wav   # same loop fed from a file (headless testing)
  python scripts/play.py --record runs/me1     # also save me1.wav + me1.csv (per-frame pacer
                                               # phase, detection, probabilities) for evaluation

  python scripts/play.py --detector yamnet:s195_breeze2 --rule breeze

Any detector (docs/DETECTORS.md); default: v2 if models/v2_transformer.onnx exists, else
yamnet:w975_botb. --record saves audio at the detector's sample rate.
"""

import argparse
import csv
import sys
import time

import numpy as np
import soundfile as sf
from _common import MODELS
from breathlab.audio import load_wav_at
from breathlab.detectors import make_detector
from breathlab.focus import FocusCircle, FocusConfig
from breathlab.pacer import BreathPattern
from breathlab.phases import Phase
from breathlab.pipeline import BreathPipeline, make_post

SYM = {Phase.INHALE: "IN ", Phase.EXHALE: "OUT", Phase.NONE: " - "}


def bar(v, n=20):
    k = int(round(v * n))
    return "#" * k + "." * (n - k)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pattern", default="4-4")
    ap.add_argument("--targets", type=int, default=3)
    ap.add_argument("--store", default="assigned", choices=["assigned", "expected"])
    ap.add_argument("--exhale-hold", type=float, default=0.0)
    ap.add_argument("--focus-seconds", type=float, default=FocusConfig.match_seconds_to_min)
    ap.add_argument("--detector", default=None, help="detector spec, e.g. v2, yamnet:w975_botb (docs/DETECTORS.md)")
    ap.add_argument("--rule", default="botb", choices=["argmax", "thr03", "breeze", "botb"],
                    help="post-processing; botb = expected-phase bias + prototypes (--store, --exhale-hold)")
    ap.add_argument("--breeze-rule", action="store_true", help="same as --rule breeze")
    ap.add_argument("--from-wav")
    ap.add_argument("--realtime", action="store_true", help="with --from-wav: play at real speed")
    ap.add_argument("--record")
    ap.add_argument("--device", default=None, help="sounddevice input device id/name")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    spec = a.detector or ("v2" if (MODELS / "v2_transformer.onnx").exists() else "yamnet:w975_botb")
    pattern = BreathPattern.parse(a.pattern)
    rule = "breeze" if a.breeze_rule else a.rule
    post = make_post(rule, store=a.store, exhale_hold_s=a.exhale_hold) if rule == "botb" else make_post(rule)
    pipe = BreathPipeline(make_detector(spec), post, expected_fn=lambda t: pattern.at(t)[1])
    det = pipe.detector
    SR = det.sample_rate
    rng = np.random.default_rng(a.seed)
    focus = FocusCircle(FocusConfig(match_seconds_to_min=a.focus_seconds))
    hits, shots = 0, 0
    rec_audio, rec_rows = [], []
    print(f"detector={det.name} rule={rule} pattern={a.pattern} cycle={pattern.cycle}s  (Ctrl+C to stop)")

    def handle(chunk):
        nonlocal focus, hits, shots
        if a.record:
            rec_audio.append(chunk.copy())
        for st in pipe.push(chunk):
            f = st.decision
            seg, exp, _ = pattern.at(f.t)
            r = focus.update(det.hop_s, st.phase, exp)
            rec_rows.append([f"{f.t:.3f}", seg, exp.name, f.raw.name, st.phase.name, *np.round(f.p, 4)])
            sys.stdout.write(f"\rt={f.t:6.1f}s pacer {seg:8s} bubble[{bar(pattern.bubble_size(f.t), 10)}] "
                             f"heard {SYM[st.phase]} (raw {SYM[f.raw]}) focus r={r:4.2f} "
                             f"[{bar(1 - r)}] hits {hits}/{a.targets}   ")
            sys.stdout.flush()
            if focus.focused:
                _, hit = focus.shoot(rng)
                shots += 1
                hits += hit
                print(f"\n>>> release! {'HIT' if hit else 'miss'} ({focus.matched_s:.1f}s matched "
                      f"of {focus.total_s:.1f}s)")
                focus = FocusCircle(focus.cfg)
                if hits >= a.targets:
                    return True
        return False

    try:
        if a.from_wav:
            x = load_wav_at(a.from_wav, SR)
            step = int(0.05 * SR)
            for i in range(0, len(x), step):
                if handle(x[i:i + step]):
                    break
                if a.realtime:
                    time.sleep(0.05)
        else:
            from breathlab.mic import MicStream
            with MicStream(SR, a.device) as mic:
                print("input:", mic.describe())
                while not handle(mic.read()):
                    pass
    except KeyboardInterrupt:
        pass
    print(f"\nlevel {'complete' if hits >= a.targets else 'stopped'}: {hits} hits / {shots} shots")
    if a.record:
        sf.write(a.record + ".wav", np.concatenate(rec_audio), SR)
        with open(a.record + ".csv", "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["t", "pacer_segment", "expected", "raw", "detected", "p_inhale", "p_exhale", "p_none"])
            w.writerows(rec_rows)
        print("recorded", a.record + ".wav/.csv")


if __name__ == "__main__":
    main()
