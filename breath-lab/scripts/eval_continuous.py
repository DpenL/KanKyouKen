"""Evaluate detectors on continuous, frame-labelled recordings (real breathing, not stitched clips).

Data: breathing-classification-v2 (Szymanski, Sankowski, Sulewski, Czartowski, Medina Quero,
arXiv:2611.16710; MIT licence): 60 s recordings at 44.1 kHz with inhale/exhale/silence labels
in samples, derived from a strain-gauge (tensometer) belt. Its `eval_unseen_people` split comes
from 13 people that the v2 model never saw, and that our YAMNet heads never saw either.

  python scripts/eval_continuous.py --v2 /path/to/breathing-classification-v2 [--limit 10] \
      [--detectors v2 yamnet:w975_botb py:my.module:MyDetector] [--rules argmax thr03 breeze]

Any detector spec works (docs/DETECTORS.md). Every detector is streamed the same way: the
recording is fed in 0.2 s chunks at the detector's own sample rate; it emits Decisions with
the time they describe (t) and the time they became available (t_emit). Each rule
(breathlab/pipeline.py) turns the probabilities into phases; method id = "<detector>:<rule>".

Protocol (as in the v2 authors' offline script): ground truth per 0.2 s chunk is the majority
label in it. Decisions use only past audio.
  * causal:  decision vs truth of the chunk holding its newest audio (what a game sees "now"),
  * aligned: decision vs truth at the time it describes (t = t_emit - lag; YAMNet windows
             describe their centre, v2 the middle of its last 0.2 s), i.e. ignoring the lag.
Breath counts: both prediction and truth go through the same BreathTracker (0.2 s debounce);
we compare confirmed inhale onsets per recording.
Chunks before 1.0 s are skipped for every method, so all have some context.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import time
from collections import defaultdict

import numpy as np
import soundfile as sf
from _common import ARTIFACTS, MODELS
from breathlab.events import BreathTracker, TrackerConfig
from breathlab.phases import Phase
from sklearn.metrics import balanced_accuracy_score, confusion_matrix

SR44 = 44100
CHUNK_S = 0.2
CHUNK44 = int(CHUNK_S * SR44)
START_S = 1.0
LABEL = {"inhale": Phase.INHALE, "exhale": Phase.EXHALE, "silence": Phase.NONE}


def load_pairs(split_dir, limit=None):
    wavs = sorted(glob.glob(os.path.join(split_dir, "raw", "*.wav")))
    pairs = [(w, os.path.join(split_dir, "label", os.path.basename(w)[:-4] + ".csv")) for w in wavs]
    pairs = [p for p in pairs if os.path.exists(p[1])]
    return pairs[:limit] if limit else pairs


def speaker_of(path):
    return os.path.basename(path).split("_nose")[0]


def chunk_truth(csv_path, n_chunks):
    """Majority label per 0.2 s chunk (unlabelled samples count as silence), as in the v2 script."""
    counts = np.zeros((n_chunks, 3))
    counts[:, Phase.NONE] = CHUNK44
    for line in open(csv_path).read().strip().splitlines()[1:]:
        cls, s, e = line.split(",")[:3]
        ph, s, e = LABEL.get(cls.strip().lower(), Phase.NONE), int(s), int(e)
        for k in range(max(0, s // CHUNK44), min(n_chunks, e // CHUNK44 + 1)):
            ov = min(e, (k + 1) * CHUNK44) - max(s, k * CHUNK44)
            if ov > 0:
                counts[k, ph] += ov
                counts[k, Phase.NONE] -= ov
    return counts.argmax(1)


def tracker_onsets(pred, t0, dt):
    tr = BreathTracker(TrackerConfig(min_dwell_s=0.2))
    n = 0
    for i, p in enumerate(pred):
        for e in tr.update(t0 + i * dt, Phase(int(p))):
            n += e["type"] == "phase" and e["phase"] == "inhale"
    return n


def summarize(y, pred):
    cm = confusion_matrix(y, pred, labels=[0, 1, 2])
    rec = cm.diagonal() / np.maximum(cm.sum(1), 1)
    return {"accuracy": round(float((y == pred).mean()), 4),
            "balanced_accuracy": round(float(balanced_accuracy_score(y, pred)), 4),
            "recall_inhale": round(float(rec[0]), 4), "recall_exhale": round(float(rec[1]), 4),
            "recall_none": round(float(rec[2]), 4), "confusion": cm.tolist()}


DEFAULT_DETECTORS = ["yamnet:w975_botb", "yamnet:w975_breeze2", "yamnet:s195_botb", "yamnet:s195_breeze2", "v2"]


def stream(det, x, chunk_s=CHUNK_S):
    det.reset()
    step = int(round(chunk_s * det.sample_rate))
    out = []
    for i in range(0, len(x), step):
        out += det.push(x[i:i + step])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v2", required=True, help="path to a breathing-classification-v2 checkout (the data)")
    ap.add_argument("--split", default="eval_unseen_people")
    ap.add_argument("--detectors", nargs="+", default=None,
                    help=f"detector specs (default: {' '.join(DEFAULT_DETECTORS)}; v2 only if exported)")
    ap.add_argument("--rules", nargs="+", default=["argmax", "thr03"], choices=["argmax", "thr03", "breeze"])
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--out", default=str(ARTIFACTS / "continuous_eval.json"))
    a = ap.parse_args()

    from breathlab.audio import resample
    from breathlab.detectors import make_detector
    from breathlab.pipeline import make_post
    specs = a.detectors or [d for d in DEFAULT_DETECTORS if d != "v2" or (MODELS / "v2_transformer.onnx").exists()]
    dets = [make_detector(sp) for sp in specs]
    names = [d.name for d in dets]
    if len(set(names)) != len(names):
        raise SystemExit(f"detector names must be unique, got {names} (add name=... to a spec)")
    pairs = load_pairs(os.path.join(a.v2, "breathing_model", "data", a.split), a.limit)
    methods = [f"{d.name}:{r}" for d in dets for r in a.rules]
    lag = {f"{d.name}:{r}": d.lag_s for d in dets for r in a.rules}
    rows = defaultdict(lambda: {"y_causal": [], "y_aligned": [], "pred": [], "spk": []})
    counts, secs, ndec = [], defaultdict(float), defaultdict(int)
    t_start = time.time()
    for i, (wav, csv) in enumerate(pairs):
        x44, sr = sf.read(wav, dtype="float32", always_2d=True)
        assert sr == SR44, (wav, sr)
        x44 = x44.mean(1)
        n = len(x44) // CHUNK44
        y = chunk_truth(csv, n)
        x_at = {}
        gt_on = tracker_onsets(y[int(START_S / CHUNK_S) - 1:], 0, CHUNK_S)
        cnt = {"file": os.path.basename(wav), "speaker": speaker_of(wav), "gt_inhale_onsets": gt_on}
        for d in dets:
            if d.sample_rate not in x_at:
                x_at[d.sample_rate] = resample(x44, SR44, d.sample_rate)
            t0 = time.perf_counter()
            decs = [dc for dc in stream(d, x_at[d.sample_rate][:n * int(round(CHUNK_S * d.sample_rate))])
                    if dc.t_emit >= START_S - 1e-6]
            secs[d.name] += time.perf_counter() - t0
            ndec[d.name] += len(decs)
            kc = [min(n - 1, int(np.ceil(dc.t_emit / CHUNK_S - 1e-6)) - 1) for dc in decs]
            ka = [min(n - 1, max(0, int(np.floor(dc.t / CHUNK_S + 1e-6)))) for dc in decs]
            for r in a.rules:
                post = make_post(r)
                pred = np.array([dc.raw if post is None else post.step(dc.p, None, dc.t) for dc in decs], int)
                m = f"{d.name}:{r}"
                row = rows[m]
                row["pred"] += pred.tolist()
                row["y_causal"] += y[kc].tolist()
                row["y_aligned"] += y[ka].tolist()
                row["spk"] += [speaker_of(wav)] * len(pred)
                cnt[m] = tracker_onsets(pred, 0, d.hop_s)
        counts.append(cnt)
        print(f"[{i + 1}/{len(pairs)}] {os.path.basename(wav)}  {time.time() - t_start:.0f}s", flush=True)

    dur_min = (n * CHUNK_S - (START_S - CHUNK_S)) / 60  # scored span of the last file; all are 60 s
    results = []
    for m in methods:
        r = rows[m]
        pred, yc, ya, spk = map(np.array, (r["pred"], r["y_causal"], r["y_aligned"], r["spk"]))
        err = np.array([c[m] - c["gt_inhale_onsets"] for c in counts])
        res = {"method": m, "detector": next(d.describe() for d in dets if m.startswith(d.name + ":")),
               "lag_s": round(lag[m], 4), "chunks": int(len(pred)),
               "causal": summarize(yc, pred), "aligned": summarize(ya, pred),
               "per_speaker_aligned_accuracy": {s: round(float((pred[spk == s] == ya[spk == s]).mean()), 4)
                                                for s in sorted(set(spk))},
               "breath_count_error_mean": round(float(err.mean()), 2),
               "breath_rate_mae_bpm": round(float(np.abs(err).mean() / dur_min), 2)}
        results.append(res)
        print(f"{m:24s} aligned acc {res['aligned']['accuracy']:.3f} BA {res['aligned']['balanced_accuracy']:.3f} "
              f"| causal acc {res['causal']['accuracy']:.3f} | rate MAE {res['breath_rate_mae_bpm']:.2f} bpm")
    out = {"split": a.split, "files": len(pairs), "speakers": len({c["speaker"] for c in counts}),
           "chunk_s": CHUNK_S, "detectors": specs, "rules": a.rules,
           "compute_seconds": {k: round(v, 1) for k, v in secs.items()},
           "ms_per_decision": {k: round(1000 * secs[k] / max(ndec[k], 1), 2) for k in secs},
           "results": results, "per_file_counts": counts}
    with open(a.out, "w") as fh:
        json.dump(out, fh, indent=1)
    print("wrote", a.out, "| ms per decision:", out["ms_per_decision"])


if __name__ == "__main__":
    main()
