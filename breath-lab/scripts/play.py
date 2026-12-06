"""Terminal prototype of the Breath-of-the-Bow loop: pacer -> detection -> focus circle -> shot.

  python scripts/play.py                       # live microphone (needs: pip install sounddevice)
  python scripts/play.py --pattern 4-7-8 --targets 3
  python scripts/play.py --from-wav some.wav   # same loop fed from a file (headless testing)
  python scripts/play.py --record runs/me1     # also save me1.wav + me1.csv (per-frame pacer
                                               # phase, detection, probabilities) for evaluation

Uses models/head_all.json if present (train_head.py --all), else models/head.json.
"""

import argparse
import csv
import queue
import sys
import time

import numpy as np
import soundfile as sf
from _common import MODELS
from breathlab.audio import SR, load_wav
from breathlab.detector import BreathDetector
from breathlab.focus import FocusCircle, FocusConfig
from breathlab.head import DenseHead
from breathlab.pacer import BreathPattern
from breathlab.phases import Phase
from breathlab.postprocess import PhasePostProcessor, PostProcConfig
from breathlab.yamnet import YamnetEmbedder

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
    ap.add_argument("--hop", type=float, default=None, help="default: 0.25 s, or the snippet length")
    ap.add_argument("--input-s", type=float, default=0.975, help="0.195 = Breeze-2 snippets")
    ap.add_argument("--head", default=None, help="head JSON (default: head_all.json, else head_w975_botb.json)")
    ap.add_argument("--breeze-rule", action="store_true",
                    help="use Breeze 2's decision (threshold 0.3 + 300 ms exhale hold) instead of BotB's")
    ap.add_argument("--from-wav")
    ap.add_argument("--realtime", action="store_true", help="with --from-wav: play at real speed")
    ap.add_argument("--record")
    ap.add_argument("--device", default=None, help="sounddevice input device id/name")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    if a.head:
        from pathlib import Path
        head_path = Path(a.head)
    else:
        head_path = next(p for p in (MODELS / "head_all.json", MODELS / "head_w975_botb.json", MODELS / "head.json")
                         if p.exists())
    pattern = BreathPattern.parse(a.pattern)
    cfg = (PostProcConfig(use_bias=False, use_prototypes=False, decision="threshold", exhale_hold_s=0.3)
           if a.breeze_rule else PostProcConfig(store=a.store, exhale_hold_s=a.exhale_hold))
    hop = a.hop if a.hop is not None else (a.input_s if a.input_s < 0.975 else 0.25)
    det = BreathDetector(YamnetEmbedder(), DenseHead.load(head_path), PhasePostProcessor(cfg),
                         expected_fn=lambda t: pattern.at(t)[1], hop_s=hop, input_s=a.input_s)
    rng = np.random.default_rng(a.seed)
    focus = FocusCircle(FocusConfig(match_seconds_to_min=a.focus_seconds))
    hits, shots = 0, 0
    rec_audio, rec_rows = [], []
    print(f"head={head_path.name} pattern={a.pattern} cycle={pattern.cycle}s  (Ctrl+C to stop)")

    def handle(chunk):
        nonlocal focus, hits, shots
        if a.record:
            rec_audio.append(chunk.copy())
        for f in det.push(chunk):
            seg, exp, _ = pattern.at(f.t)
            r = focus.update(det.hop / SR, f.phase, exp)
            rec_rows.append([f"{f.t:.3f}", seg, exp.name, f.raw.name, f.phase.name, *np.round(f.p_raw, 4)])
            sys.stdout.write(f"\rt={f.t:6.1f}s pacer {seg:8s} bubble[{bar(pattern.bubble_size(f.t), 10)}] "
                             f"heard {SYM[f.phase]} (raw {SYM[f.raw]}) focus r={r:4.2f} "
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
            x = load_wav(a.from_wav)
            step = int(0.05 * SR)
            for i in range(0, len(x), step):
                if handle(x[i:i + step]):
                    break
                if a.realtime:
                    time.sleep(0.05)
        else:
            import sounddevice as sd
            q = queue.Queue()
            with sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=int(0.05 * SR),
                                device=a.device, callback=lambda d, *_: q.put(d[:, 0].copy())):
                while not handle(q.get()):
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
