"""Train the dense(32)->dense(3) head on YAMNet embeddings.

Modes
  default : train on everything except the held-out TEST groups, report test metrics,
            save models/head.json + models/split.json (used by evaluate_stream.py)
  --cv    : leave-one-session-out CV over the breath recording sessions (honest estimate
            of generalisation to an unseen session; there are only ~8 sessions, likely
            1-3 speakers, so expect variance)
  --all   : train on all data -> models/head_all.json (use for live demos)

Class imbalance (ESC-50 makes NONE ~16x larger) is handled with balanced sample weights.
"""

import argparse
import json

import numpy as np
from _common import ARTIFACTS, DATA, MODELS
from breathlab.head import DenseHead
from sklearn.metrics import balanced_accuracy_score, confusion_matrix
from sklearn.neural_network import MLPClassifier
from sklearn.utils.class_weight import compute_sample_weight

DEFAULT_TEST = ["breath:2024-05-12_15", "breath:2024-05-27_01", "esc:fold5"]


def fit(X, y, seed=0):
    mlp = MLPClassifier(hidden_layer_sizes=(32,), activation="relu", alpha=1e-3,
                        learning_rate_init=1e-3, max_iter=300, early_stopping=True,
                        validation_fraction=0.15, n_iter_no_change=15, random_state=seed)
    mlp.fit(X, y, sample_weight=compute_sample_weight("balanced", y))
    return DenseHead.from_sklearn(mlp)


def report(name, head, X, y, src, out=None):
    pred = head.predict_proba(X).argmax(1)
    ba = balanced_accuracy_score(y, pred)
    esc = np.char.startswith(src.astype(str), "esc50")
    if out is not None:
        out.append({"name": name, "windows": int(len(y)), "balanced_accuracy": round(float(ba), 4),
                    "esc_false_breath_rate": round(float((pred[esc] != 2).mean()), 4) if esc.any() else None,
                    "confusion": confusion_matrix(y, pred, labels=[0, 1, 2]).tolist()})
    print(f"\n[{name}] windows={len(y)} balanced accuracy={ba:.3f}")
    print("confusion (rows=true inhale/exhale/none, cols=pred):")
    print(confusion_matrix(y, pred, labels=[0, 1, 2]))
    if esc.any():
        print(f"  ESC-50 negatives wrongly called breath: {(pred[esc] != 2).mean():.3%}")
    return ba


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cv", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--test-groups", nargs="*", default=DEFAULT_TEST)
    a = ap.parse_args()

    d = np.load(DATA / "embeddings.npz")
    X, y, g, src, clips = d["X"], d["y"], d["groups"], d["sources"], d["clips"]

    if a.cv:
        sessions = sorted({s for s, yy in zip(g, y) if s.startswith("breath") and yy != 2})
        scores, out = [], []
        for k, s in enumerate(sessions):
            esc_fold = f"esc:fold{k % 5 + 1}"
            te = (g == s) | (g == esc_fold)
            head = fit(X[~te], y[~te])
            scores.append(report(f"hold out {s} + {esc_fold}", head, X[te], y[te], src[te], out))
            out[-1].update(session=s, esc_fold=esc_fold)
        print(f"\nLOSO balanced accuracy: mean={np.mean(scores):.3f} sd={np.std(scores):.3f} "
              f"min={np.min(scores):.3f} max={np.max(scores):.3f}")
        (ARTIFACTS / "loso.json").write_text(json.dumps(out, indent=1))
        return

    if a.all:
        head = fit(X, y)
        head.save(MODELS / "head_all.json")
        print("saved models/head_all.json (trained on all data; no held-out score)")
        return

    te = np.isin(g, a.test_groups)
    head = fit(X[~te], y[~te])
    out = []
    report("train", head, X[~te], y[~te], src[~te], out)
    report("TEST (held-out sessions)", head, X[te], y[te], src[te], out)
    (ARTIFACTS / "train_report.json").write_text(json.dumps({"test_groups": a.test_groups, "reports": out}, indent=1))
    head.save(MODELS / "head.json")
    (MODELS / "split.json").write_text(json.dumps({
        "test_groups": a.test_groups,
        "test_clips": sorted(set(clips[te].tolist())),
    }, indent=1))
    print("saved models/head.json, models/split.json")


if __name__ == "__main__":
    main()
