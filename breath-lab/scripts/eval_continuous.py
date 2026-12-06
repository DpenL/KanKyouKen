"""Evaluate detectors on continuous, frame-labelled recordings (real breathing, not stitched clips).

Data: breathing-classification-v2 (Szymanski, Sankowski, Sulewski, Czartowski, Medina Quero,
arXiv:2611.16710; MIT licence): 60 s recordings at 44.1 kHz with inhale/exhale/silence labels
in samples, derived from a strain-gauge (tensometer) belt. Its `eval_unseen_people` split comes
from 13 people that the v2 model never saw, and that our YAMNet heads never saw either.

  python scripts/eval_continuous.py --v2 /path/to/breathing-classification-v2 [--limit 10]

Protocol (same as the v2 authors' offline script): stream 0.2 s chunks; ground truth per chunk
is the majority label in it. Each method decides once per chunk, using only past audio.
  * v2 transformer: last 3.5 s of audio -> mel -> model, mean of the last 0.2 s of frame probs.
  * ours: the last 0.975 s (or 0.195 s, tiled) of audio -> YAMNet -> head.
Two scorings:
  * causal:  decision at chunk k vs truth of chunk k (what a game sees "now"),
  * aligned: decision vs truth at the time it describes (our windows describe their centre,
             0.49 s / 0.1 s back), i.e. accuracy ignoring the detector's lag.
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
from breathlab.audio import SR, to_yamnet_input
from breathlab.events import BreathTracker, TrackerConfig
from breathlab.head import DenseHead
from breathlab.phases import Phase
from scipy.signal import resample_poly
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


def thr_rule(P, thr=0.3):
    return np.where(P[:, 1] >= thr, 1, np.where(P[:, 0] >= thr, 0, 2))


def summarize(y, pred):
    cm = confusion_matrix(y, pred, labels=[0, 1, 2])
    rec = cm.diagonal() / np.maximum(cm.sum(1), 1)
    return {"accuracy": round(float((y == pred).mean()), 4),
            "balanced_accuracy": round(float(balanced_accuracy_score(y, pred)), 4),
            "recall_inhale": round(float(rec[0]), 4), "recall_exhale": round(float(rec[1]), 4),
            "recall_none": round(float(rec[2]), 4), "confusion": cm.tolist()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v2", required=True, help="path to a breathing-classification-v2 checkout")
    ap.add_argument("--split", default="eval_unseen_people")
    ap.add_argument("--heads", nargs="*", default=["w975_botb", "w975_breeze2", "s195_botb", "s195_breeze2"])
    ap.add_argument("--no-v2", action="store_true")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--out", default=str(ARTIFACTS / "continuous_eval.json"))
    a = ap.parse_args()

    from breathlab.yamnet import YamnetEmbedder
    pairs = load_pairs(os.path.join(a.v2, "breathing_model", "data", a.split), a.limit)
    heads = {t: DenseHead.load(next(p for p in (MODELS / f"head_{t}.json", MODELS / f"head_all_{t}.json")
                                    if p.exists())) for t in a.heads}
    input_s = {t: (0.195 if t.startswith("s195") else 0.975) for t in a.heads}  # tags start with s195/w975
    emb = YamnetEmbedder()
    v2 = None
    if not a.no_v2:
        from breathlab.v2_transformer import V2Detector
        v2 = V2Detector(os.path.join(a.v2, "breathing_model", "model", "transformer", "best_models",
                                     "best_model_epoch_31.pth"))
    methods = [f"{t}:{r}" for t in a.heads for r in ("argmax", "thr03")] + ([] if v2 is None else ["v2:argmax"])
    lag = {m: (input_s[m.split(":")[0]] / 2 if not m.startswith("v2") else CHUNK_S / 2) for m in methods}
    rows = defaultdict(lambda: {"y_causal": [], "y_aligned": [], "pred": [], "spk": []})
    counts, secs = [], defaultdict(float)
    t_start = time.time()
    for i, (wav, csv) in enumerate(pairs):
        x44, sr = sf.read(wav, dtype="float32", always_2d=True)
        assert sr == SR44, (wav, sr)
        x44 = x44.mean(1)
        x16 = resample_poly(x44, 160, 441).astype(np.float32)
        n = len(x44) // CHUNK44
        y = chunk_truth(csv, n)
        ks = range(int(START_S / CHUNK_S) - 1, n)
        per = {}
        for s_in in sorted(set(input_s.values())):
            t0 = time.perf_counter()
            win = int(round(s_in * SR))
            E = np.stack([emb.embed_window(to_yamnet_input(x16[max(0, (k + 1) * 3200 - win):(k + 1) * 3200]))
                          for k in ks])
            secs[f"yamnet_{s_in}"] += time.perf_counter() - t0
            for t, h in heads.items():
                if input_s[t] == s_in:
                    P = h.predict_proba(E)
                    per[f"{t}:argmax"], per[f"{t}:thr03"] = P.argmax(1), thr_rule(P)
        if v2 is not None:
            t0 = time.perf_counter()
            per["v2:argmax"] = np.array([v2.probs(x44[:(k + 1) * CHUNK44]).argmax() for k in ks])
            secs["v2"] += time.perf_counter() - t0
        gt_on = tracker_onsets(y[list(ks)], 0, CHUNK_S)
        cnt = {"file": os.path.basename(wav), "speaker": speaker_of(wav), "gt_inhale_onsets": gt_on}
        for m, pred in per.items():
            shift = int(round(lag[m] / CHUNK_S))
            r = rows[m]
            r["pred"] += pred.tolist()
            r["y_causal"] += y[list(ks)].tolist()
            r["y_aligned"] += [y[max(0, k - shift)] for k in ks]
            r["spk"] += [speaker_of(wav)] * len(pred)
            cnt[m] = tracker_onsets(pred, 0, CHUNK_S)
        counts.append(cnt)
        print(f"[{i + 1}/{len(pairs)}] {os.path.basename(wav)}  {time.time() - t_start:.0f}s", flush=True)

    dur_min = (n - len(range(0, int(START_S / CHUNK_S) - 1))) * CHUNK_S / 60  # last file; all are 60 s
    results = []
    for m in methods:
        r = rows[m]
        pred, yc, ya, spk = map(np.array, (r["pred"], r["y_causal"], r["y_aligned"], r["spk"]))
        err = np.array([c[m] - c["gt_inhale_onsets"] for c in counts])
        res = {"method": m, "lag_s": lag[m], "chunks": int(len(pred)),
               "causal": summarize(yc, pred), "aligned": summarize(ya, pred),
               "per_speaker_aligned_accuracy": {s: round(float((pred[spk == s] == ya[spk == s]).mean()), 4)
                                                for s in sorted(set(spk))},
               "breath_count_error_mean": round(float(err.mean()), 2),
               "breath_rate_mae_bpm": round(float(np.abs(err).mean() / dur_min), 2)}
        results.append(res)
        print(f"{m:22s} aligned acc {res['aligned']['accuracy']:.3f} BA {res['aligned']['balanced_accuracy']:.3f} "
              f"| causal acc {res['causal']['accuracy']:.3f} | rate MAE {res['breath_rate_mae_bpm']:.2f} bpm")
    out = {"split": a.split, "files": len(pairs), "speakers": len({c["speaker"] for c in counts}),
           "chunk_s": CHUNK_S, "compute_seconds": {k: round(v, 1) for k, v in secs.items()},
           "results": results, "per_file_counts": counts}
    with open(a.out, "w") as fh:
        json.dump(out, fh, indent=1)
    print("wrote", a.out, "| compute s:", out["compute_seconds"])


if __name__ == "__main__":
    main()
