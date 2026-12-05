"""Download YAMNet (TFLite, with embedding output) and the two datasets.

  * YAMNet TFLite  - Google, Apache-2.0, via Kaggle Models (successor of tfhub.dev)
  * Breathing-Classification (Sankowski et al.) - inhale/exhale/silence wavs.
    NOTE: the repo has NO LICENSE file -> fine for internal experiments, do not redistribute.
    This is the dataset the Breath of the Bow authors used (their footnote 1).
  * ESC-50 (Piczak 2015) - environmental sounds, CC BY-NC 3.0, used as negatives
    (same as Breeze 2 / Breath of the Bow).

Usage: python scripts/fetch_assets.py [--skip-datasets]
"""

import argparse
import gzip
import io
import shutil
import subprocess
import tarfile
import urllib.request

from _common import DATA, MODELS

YAMNET_URL = "https://www.kaggle.com/api/v1/models/google/yamnet/tfLite/tflite/1/download"
REPOS = {
    "Breathing-Classification": "https://github.com/tomaszsankowski/Breathing-Classification",
    "ESC-50": "https://github.com/karolpiczak/ESC-50",
}


def fetch_yamnet():
    out = MODELS / "yamnet.tflite"
    if out.exists():
        print("yamnet.tflite present")
        return
    print("downloading YAMNet tflite ...")
    raw = urllib.request.urlopen(YAMNET_URL, timeout=300).read()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
        member = next(m for m in tf.getmembers() if m.name.endswith(".tflite"))
        with tf.extractfile(member) as f, open(out, "wb") as g:
            shutil.copyfileobj(f, g)
    print("->", out, out.stat().st_size, "bytes")


def fetch_repo(name, url):
    dst = DATA / name
    if dst.exists():
        print(name, "present")
        return
    print("cloning", url)
    subprocess.run(["git", "clone", "--depth", "1", url, str(dst)], check=True,
                   env={"GIT_LFS_SKIP_SMUDGE": "1", **__import__("os").environ})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-datasets", action="store_true")
    a = ap.parse_args()
    fetch_yamnet()
    if not a.skip_datasets:
        for n, u in REPOS.items():
            fetch_repo(n, u)
