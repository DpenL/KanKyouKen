"""Embed every training clip with YAMNet -> data/embeddings.npz

Labels: breath dataset folders inhale/exhale/silence -> INHALE/EXHALE/NONE;
ESC-50 clips -> NONE, EXCLUDING the ESC-50 'breathing' category (it would teach the
model that breathing is 'non-breathing').

Groups (for leakage-free splits): breath clips are grouped by recording session
(filename timestamp YYYY-MM-DD_HH); ESC-50 by its official fold.
"""

import argparse
import csv
import time

import numpy as np
from _common import DATA
from breathlab.audio import SR, frame, load_wav
from breathlab.phases import Phase
from breathlab.yamnet import YamnetEmbedder

FOLDERS = {"inhale": Phase.INHALE, "exhale": Phase.EXHALE, "silence": Phase.NONE}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hop", type=float, default=0.48, help="window hop within a clip (s)")
    ap.add_argument("--esc-exclude", nargs="*", default=["breathing"])
    ap.add_argument("--no-esc", action="store_true")
    ap.add_argument("--out", default=str(DATA / "embeddings.npz"))
    a = ap.parse_args()

    emb = YamnetEmbedder()
    hop = int(a.hop * SR)
    X, y, groups, clips, sources = [], [], [], [], []

    items = []
    bdir = DATA / "Breathing-Classification" / "data"
    for folder, ph in FOLDERS.items():
        for f in sorted((bdir / folder).glob("*.wav")):
            items.append((f, ph, "breath:" + f.stem[:13], f"{folder}/{f.name}", "breath"))
    if not a.no_esc:
        edir = DATA / "ESC-50"
        with open(edir / "meta" / "esc50.csv") as fh:
            for r in csv.DictReader(fh):
                if r["category"] in a.esc_exclude:
                    continue
                items.append((edir / "audio" / r["filename"], Phase.NONE, f"esc:fold{r['fold']}",
                              f"esc/{r['filename']}", "esc50:" + r["category"]))

    t0 = time.time()
    for i, (path, ph, g, cid, src) in enumerate(items):
        w = frame(load_wav(path), hop)
        e = emb.embed_windows(w)
        X.append(e)
        n = len(e)
        y += [int(ph)] * n
        groups += [g] * n
        clips += [cid] * n
        sources += [src] * n
        if i % 200 == 0:
            print(f"{i}/{len(items)} clips, {time.time() - t0:.0f}s")
    X = np.concatenate(X).astype(np.float32)
    np.savez_compressed(a.out, X=X, y=np.array(y), groups=np.array(groups), clips=np.array(clips),
                        sources=np.array(sources), hop=a.hop)
    print("saved", a.out, X.shape, "class counts", np.bincount(y))


if __name__ == "__main__":
    main()
