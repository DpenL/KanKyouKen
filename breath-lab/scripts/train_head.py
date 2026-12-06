"""Train the dense(32)->dense(3) head on YAMNet embeddings.

Modes
  default : train on everything except the held-out TEST groups, report test metrics,
            save models/head.json + models/split.json (used by evaluate_stream.py)
  --cv    : leave-one-session-out CV over the breath recording sessions (honest estimate
            of generalisation to an unseen session; there are only ~8 sessions, likely
            1-3 speakers, so expect variance)
  --all   : train on all data -> models/head_all.json (use for live demos)

Recipes (--recipe):
  botb    : relu hidden layer, balanced class weights (our default reading of Breath of the Bow)
  breeze2 : swish hidden layer, NO class balancing (Breeze 2 full text, "Training")
Both use the same numpy trainer: Adam, batch 32, early stopping (patience 10, restore best) on a
random stratified 15% validation split of the training data.
--emb picks the embedding file (e.g. data/embeddings_snip195.npz for 0.195 s tiled snippets);
--tag names the outputs (models/head_<tag>.json, artifacts/loso_<tag>.json ...).
"""

import argparse
import json

import numpy as np
from _common import ARTIFACTS, DATA, MODELS
from breathlab.head import train_head
from sklearn.metrics import balanced_accuracy_score, confusion_matrix
from sklearn.model_selection import train_test_split
from sklearn.utils.class_weight import compute_class_weight

DEFAULT_TEST = ["breath:2024-05-12_15", "breath:2024-05-27_01", "esc:fold5"]


RECIPES = {"botb": {"activation": "relu", "balance": True},
           "breeze2": {"activation": "swish", "balance": False}}
RECIPE = RECIPES["botb"]


def fit(X, y, seed=0):
    Xt, Xv, yt, yv = train_test_split(X, y, test_size=0.15, stratify=y, random_state=seed)
    cw = compute_class_weight("balanced", classes=np.arange(3), y=yt) if RECIPE["balance"] else None
    return train_head(Xt, yt, Xv, yv, activation=RECIPE["activation"], class_weight=cw, seed=seed)


def thr_decision(P, thr=0.3):
    """Breeze 2 rule: exhale if p_exhale>=thr, else inhale if p_inhale>=thr, else none."""
    return np.where(P[:, 1] >= thr, 1, np.where(P[:, 0] >= thr, 0, 2))


def report(name, head, X, y, src, out=None):
    P = head.predict_proba(X)
    pred = P.argmax(1)
    ba = balanced_accuracy_score(y, pred)
    pt = thr_decision(P)
    esc = np.char.startswith(src.astype(str), "esc50")
    if out is not None:
        out.append({"name": name, "windows": int(len(y)), "balanced_accuracy": round(float(ba), 4),
                    "balanced_accuracy_thr03": round(float(balanced_accuracy_score(y, pt)), 4),
                    "esc_false_breath_rate_thr03": round(float((pt[esc] != 2).mean()), 4) if esc.any() else None,
                    "esc_false_breath_rate": round(float((pred[esc] != 2).mean()), 4) if esc.any() else None,
                    "confusion": confusion_matrix(y, pred, labels=[0, 1, 2]).tolist()})
    print(f"\n[{name}] windows={len(y)} balanced accuracy={ba:.3f} (argmax), "
          f"{balanced_accuracy_score(y, pt):.3f} (Breeze-2 threshold 0.3 rule)")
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
    ap.add_argument("--recipe", choices=list(RECIPES), default="botb")
    ap.add_argument("--emb", default=str(DATA / "embeddings.npz"))
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    RECIPE.update(RECIPES[a.recipe])
    sfx = f"_{a.tag}" if a.tag else ""

    d = np.load(a.emb)
    X, y, g, src, clips = d["X"], d["y"], d["groups"], d["sources"], d["clips"]
    # audio per YAMNet input, stored in the head so detectors configure themselves
    input_s = float(d["input_s"]) if "input_s" in d.files else (
        float(d["snippet"]) if "snippet" in d.files and float(d["snippet"]) > 0 else 0.975)

    if a.cv:
        sessions = sorted({s for s, yy in zip(g, y) if s.startswith("breath") and yy != 2})
        scores, out = [], []
        for k, s in enumerate(sessions):
            esc_fold = f"esc:fold{k % 5 + 1}"
            te = (g == s) | (g == esc_fold)
            head = fit(X[~te], y[~te])
            scores.append(report(f"hold out {s} + {esc_fold}", head, X[te], y[te], src[te], out))
            out[-1].update(session=s, esc_fold=esc_fold)
        thr = [o["balanced_accuracy_thr03"] for o in out]
        print(f"LOSO balanced accuracy with threshold-0.3 rule: mean={np.mean(thr):.3f} sd={np.std(thr):.3f}")
        print(f"\nLOSO balanced accuracy: mean={np.mean(scores):.3f} sd={np.std(scores):.3f} "
              f"min={np.min(scores):.3f} max={np.max(scores):.3f}")
        (ARTIFACTS / f"loso{sfx}.json").write_text(json.dumps(out, indent=1))
        return

    if a.all:
        head = fit(X, y)
        head.input_s = input_s
        head.save(MODELS / f"head_all{sfx}.json")
        print(f"saved models/head_all{sfx}.json (trained on all data; no held-out score)")
        return

    te = np.isin(g, a.test_groups)
    head = fit(X[~te], y[~te])
    head.input_s = input_s
    out = []
    report("train", head, X[~te], y[~te], src[~te], out)
    report("TEST (held-out sessions)", head, X[te], y[te], src[te], out)
    (ARTIFACTS / f"train_report{sfx}.json").write_text(json.dumps({"test_groups": a.test_groups, "reports": out}, indent=1))
    head.save(MODELS / f"head{sfx}.json")
    (MODELS / f"split{sfx}.json").write_text(json.dumps({
        "test_groups": a.test_groups,
        "test_clips": sorted(set(clips[te].tolist())),
    }, indent=1))
    print(f"saved models/head{sfx}.json, models/split{sfx}.json")


if __name__ == "__main__":
    main()
