"""YAMNet embeddings from breathing-classification-v2 continuous recordings, in the npz layout of
build_embeddings.py, so train_head.py can train on them (e.g. --all --tag ...).

  python scripts/build_embeddings_v2.py --v2 /path/to/breathing-classification-v2 \
      --split train --input-s 0.975 --out data/emb_v2train_w975.npz

One window per 0.2 s chunk (the window ending at that chunk), labelled with the chunk truth at
the window's centre, i.e. what the detector is scored against in eval_continuous.py ("aligned").
groups = speaker name, so the training data can be checked for people overlap.
"""

import argparse
import os

import numpy as np
import soundfile as sf
from _common import DATA
from breathlab.audio import SR, to_yamnet_input
from breathlab.yamnet import YamnetEmbedder
from eval_continuous import CHUNK44, CHUNK_S, SR44, chunk_truth, load_pairs, speaker_of
from scipy.signal import resample_poly


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v2", required=True)
    ap.add_argument("--split", default="train")
    ap.add_argument("--input-s", type=float, default=0.975)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--out", default=str(DATA / "emb_v2train_w975.npz"))
    a = ap.parse_args()
    emb = YamnetEmbedder()
    win = int(round(a.input_s * SR))
    shift = int(round(a.input_s / 2 / CHUNK_S))
    X, y, g, clips = [], [], [], []
    pairs = load_pairs(os.path.join(a.v2, "breathing_model", "data", a.split), a.limit)
    for i, (wav, csv) in enumerate(pairs):
        x44, sr = sf.read(wav, dtype="float32", always_2d=True)
        assert sr == SR44, (wav, sr)
        x16 = resample_poly(x44.mean(1), 160, 441).astype(np.float32)
        n = len(x44) // CHUNK44
        truth = chunk_truth(csv, n)
        for k in range(int(round(a.input_s / CHUNK_S)), n):
            end = (k + 1) * int(CHUNK_S * SR)
            X.append(emb.embed_window(to_yamnet_input(x16[end - win:end])))
            y.append(int(truth[k - shift]))
            g.append(speaker_of(wav))
            clips.append(os.path.basename(wav))
        print(f"[{i + 1}/{len(pairs)}] {os.path.basename(wav)}", flush=True)
    np.savez(a.out, X=np.array(X, np.float32), y=np.array(y), groups=np.array(g),
             sources=np.array(["v2"] * len(y)), clips=np.array(clips), hop=CHUNK_S, input_s=a.input_s)
    print("wrote", a.out, "windows:", len(y), "class counts:", np.bincount(y, minlength=3).tolist(),
          "speakers:", sorted(set(g)))


if __name__ == "__main__":
    main()
