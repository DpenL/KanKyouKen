"""Check a microphone + detectors before a session: level, live phases, speed. Optional recording.

  python scripts/mic_check.py --list                                   # input devices
  python scripts/mic_check.py --device 3 --seconds 30                  # default detector, live
  python scripts/mic_check.py --detectors v2 yamnet:s195_breeze2 --record runs/quest_mic1
  python scripts/mic_check.py --wav runs/quest_mic1.wav --detectors v2  # replay a recording

One line per decision of the first detector: time, input level, each detector's phase (argmax).
At the end: phase shares per detector and compute time per decision vs. the hop (if compute is
above ~50% of the hop on this machine, the bridge will fall behind once a game also runs).
--record saves 44.1 kHz mono WAV (+ a .json with device and detectors), for later evaluation.
"""

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import soundfile as sf
from _common import MODELS
from breathlab.audio import load_wav_at, resample
from breathlab.detectors import make_detector

REC_SR = 44_100
SYM = {"INHALE": "IN ", "EXHALE": "OUT", "NONE": " - "}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--device", default=None, help="sounddevice id or name substring")
    ap.add_argument("--detectors", nargs="*", default=None)
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--wav", help="use a file instead of the microphone")
    ap.add_argument("--record", help="path prefix: writes <prefix>.wav and <prefix>.json")
    a = ap.parse_args()
    if a.list:
        import sounddevice as sd
        print(sd.query_devices())
        return 0
    specs = a.detectors or ["v2" if (MODELS / "v2_transformer.onnx").exists() else "yamnet:w975_botb"]
    dets = [make_detector(s) for s in specs]
    cost = {d.name: [0.0, 0] for d in dets}
    shares = {d.name: Counter() for d in dets}
    pending = {d.name: [] for d in dets}
    rec = []
    print("detectors:", ", ".join(f"{d.name} (lag {d.lag_s:.2f}s, hop {d.hop_s}s)" for d in dets))

    def handle(x44):
        rec.append(x44)
        level = 20 * np.log10(np.sqrt(np.mean(np.square(x44)) + 1e-12))
        for d in dets:
            t0 = time.perf_counter()
            out = d.push(resample(x44, REC_SR, d.sample_rate))
            cost[d.name][0] += time.perf_counter() - t0
            cost[d.name][1] += len(out)
            for o in out:
                shares[d.name][o.raw.name] += 1
                pending[d.name].append(o)
        lead = dets[0].name
        while pending[lead]:
            o = pending[lead].pop(0)
            cols = []
            for d in dets:
                q = pending[d.name] if d.name != lead else [o]
                cols.append(f"{d.name}={SYM[q[-1].raw.name]}" if q else f"{d.name}=...")
                if d.name != lead:
                    pending[d.name].clear()
            bar = "#" * int(max(0, min(30, (level + 70) / 2)))
            print(f"t={o.t_emit:6.1f}s level {level:6.1f} dB {bar:30s} " + "  ".join(cols), flush=True)

    step = int(0.1 * REC_SR)
    if a.wav:
        x = load_wav_at(a.wav, REC_SR)
        for i in range(0, len(x), step):
            handle(x[i:i + step])
        dev_name = a.wav
    else:
        from breathlab.mic import MicStream
        t_end = time.time() + a.seconds
        with MicStream(REC_SR, a.device, block_s=0.1) as mic:
            dev_name = mic.describe()
            print("input:", dev_name, "| breathe normally, then try talking / silence")
            try:
                while time.time() < t_end:
                    handle(mic.read())
            except KeyboardInterrupt:
                pass
    print("\nsummary")
    for d in dets:
        s, n = cost[d.name]
        tot = sum(shares[d.name].values()) or 1
        ms = 1000 * s / max(n, 1)
        warn = "  <-- slow for real time" if ms > 500 * d.hop_s else ""
        print(f"  {d.name:16s} {ms:6.1f} ms/decision (hop {1000 * d.hop_s:.0f} ms){warn}  "
              + " ".join(f"{k.lower()} {v / tot:.0%}" for k, v in sorted(shares[d.name].items())))
    if a.record and rec:
        Path(a.record).parent.mkdir(parents=True, exist_ok=True)
        sf.write(a.record + ".wav", np.concatenate(rec), REC_SR)
        Path(a.record + ".json").write_text(json.dumps({"device": dev_name, "sample_rate": REC_SR,
                                                        "detectors": [d.describe() for d in dets],
                                                        "recorded_at": time.strftime("%Y-%m-%d %H:%M:%S")},
                                                       indent=1))
        print("recorded", a.record + ".wav")
    return 0


if __name__ == "__main__":
    sys.exit(main())
