"""Summarise a session recorded with play.py --record: how often detection matched the pacer.

  python scripts/summarize_recording.py runs/me1.csv [--skip 0.5]

NOTE: the pacer is not ground truth. It says what the player was asked to do, so a low match
rate can mean the detector failed or the player did not follow. To get real ground
truth, annotate the .wav (e.g. Audacity label track) and compare with that instead.
"""

import argparse
import csv
from collections import Counter

ap = argparse.ArgumentParser()
ap.add_argument("csv")
a = ap.parse_args()
rows = list(csv.DictReader(open(a.csv)))
names = ["INHALE", "EXHALE", "NONE"]
for col in ("raw", "detected"):
    c = Counter((r["expected"], r[col]) for r in rows)
    print(f"\n[{col}] rows = pacer expected, cols = {col}")
    print(f"{'':8s}" + "".join(f"{n:>8s}" for n in names) + "   match")
    for e in names:
        tot = sum(c[(e, d)] for d in names)
        if tot:
            print(f"{e:8s}" + "".join(f"{c[(e, d)]:8d}" for d in names) + f"   {c[(e, e)] / tot:.1%}")
    breath = [r for r in rows if r["expected"] != "NONE"]
    if breath:
        print(f"match on inhale/exhale frames: {sum(r[col] == r['expected'] for r in breath) / len(breath):.1%}")
