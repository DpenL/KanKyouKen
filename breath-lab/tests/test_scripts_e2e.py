"""End-to-end tests of the scripts that produce the reported numbers and the live/bridge loops.

Synthetic-data tests always run. Tests on real audio need the YAMNet model, the trained heads
(train_head.py) and the Breathing-Classification clips (fetch_assets.py); they skip otherwise.
Outputs written into models/ and artifacts/ use a `pytest_tmp` tag and are removed afterwards.
"""

import json
import socket
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
MODELS, ARTIFACTS = ROOT / "models", ROOT / "artifacts"
CLIPS = ROOT / "data" / "Breathing-Classification" / "data"
HEAD = MODELS / "head_w975_botb.json"
real_audio = pytest.mark.skipif(
    not ((MODELS / "yamnet.tflite").exists() and HEAD.exists() and CLIPS.exists()),
    reason="needs fetch_assets.py + train_head.py outputs")


def run(*args, timeout=300):
    r = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, timeout=timeout,
                       cwd=ROOT)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return r.stdout


@pytest.fixture
def tagged_outputs():
    made = []
    yield made
    for p in [*MODELS.glob("*pytest_tmp*"), *ARTIFACTS.glob("*pytest_tmp*")]:
        p.unlink()


def synthetic_embeddings(path, n_per=40, seed=0):
    """Separable 3-class data in the npz layout of build_embeddings.py."""
    rng = np.random.default_rng(seed)
    X, y, g, src, clips = [], [], [], [], []
    for s in range(4):
        for c in range(3):
            for i in range(n_per):
                v = rng.normal(0, 1, 1024)
                v[c * 10:(c + 1) * 10] += 3
                X.append(v), y.append(c)
                g.append(f"breath:s{s}" if c < 2 or s < 2 else f"esc:fold{s + 1}")
                src.append("breath" if c < 2 or s < 2 else "esc50")
                clips.append(f"clip{s}_{c}_{i // 4}")
    for k in range(1, 6):  # ESC folds used as CV / test negatives
        for i in range(n_per):
            v = rng.normal(0, 1, 1024)
            v[20:30] += 3
            X.append(v), y.append(2), g.append(f"esc:fold{k}"), src.append("esc50"), clips.append(f"esc{k}_{i}")
    np.savez(path, X=np.array(X, np.float32), y=np.array(y), groups=np.array(g), sources=np.array(src),
             clips=np.array(clips), hop=0.48)


def test_train_head_modes_on_synthetic(tmp_path, tagged_outputs):
    emb = tmp_path / "emb.npz"
    synthetic_embeddings(emb)
    for recipe in ("botb", "breeze2"):
        run(SCRIPTS / "train_head.py", "--emb", emb, "--recipe", recipe, "--tag", "pytest_tmp",
            "--test-groups", "breath:s3", "esc:fold5")
        rep = json.loads((ARTIFACTS / "train_report_pytest_tmp.json").read_text())
        assert rep["reports"][1]["balanced_accuracy"] > 0.9
    run(SCRIPTS / "train_head.py", "--emb", emb, "--cv", "--tag", "pytest_tmp")
    loso = json.loads((ARTIFACTS / "loso_pytest_tmp.json").read_text())
    assert len(loso) == 4 and all(r["balanced_accuracy"] > 0.9 for r in loso)
    run(SCRIPTS / "train_head.py", "--emb", emb, "--all", "--tag", "pytest_tmp")
    assert (MODELS / "head_all_pytest_tmp.json").exists()


def test_chunk_truth_majority(tmp_path):
    sys.path.insert(0, str(SCRIPTS))
    from eval_continuous import CHUNK44, chunk_truth
    csv = tmp_path / "l.csv"
    # chunk 0: silence; chunk 1: 60% inhale; chunk 2: exhale; chunk 3: unlabelled -> silence
    csv.write_text(f"class,start_sample,end_sample\ninhale,{int(1.4 * CHUNK44)},{2 * CHUNK44}\n"
                   f"exhale,{2 * CHUNK44},{3 * CHUNK44}\n")
    assert chunk_truth(csv, 4).tolist() == [2, 0, 1, 2]


@pytest.fixture(scope="module")
def breath_wav(tmp_path_factory):
    """~20 s of real inhale/exhale/silence clips with sample labels, at 16 kHz and 44.1 kHz."""
    from scipy.signal import resample_poly
    d = tmp_path_factory.mktemp("audio")
    parts, labels, pos = [], [], 0
    for i in range(4):
        for cls in ("inhale", "exhale", "silence"):
            f = sorted((CLIPS / cls).glob("*.wav"))[i * 7]
            x, sr = sf.read(f, dtype="float32", always_2d=True)
            x = resample_poly(x.mean(1), 441, sr // 100).astype(np.float32) if sr != 44100 else x.mean(1)
            parts.append(x)
            labels.append((cls, pos, pos + len(x)))
            pos += len(x)
    x44 = np.concatenate(parts)
    split = d / "split"
    (split / "raw").mkdir(parents=True)
    (split / "label").mkdir()
    sf.write(split / "raw" / "Test_nose_x.wav", x44, 44100)
    (split / "label" / "Test_nose_x.csv").write_text(
        "class,start_sample,end_sample\n" + "".join(f"{c},{s},{e}\n" for c, s, e in labels))
    wav16 = d / "breath16.wav"
    sf.write(wav16, resample_poly(x44, 160, 441).astype(np.float32), 16000)
    return {"wav16": wav16, "split": split, "seconds": len(x44) / 44100}


@real_audio
def test_play_from_wav_records_and_summarizes(breath_wav, tmp_path):
    rec = tmp_path / "run1"
    out = run(SCRIPTS / "play.py", "--from-wav", breath_wav["wav16"], "--detector", "yamnet:w975_botb", "--record", rec,
              "--targets", "99")
    assert "level stopped" in out or "level complete" in out
    rows = (rec.with_suffix(".csv")).read_text().strip().splitlines()
    assert rows[0].startswith("t,pacer_segment") and len(rows) > 40
    assert abs(sf.info(rec.with_suffix(".wav")).duration - sf.info(breath_wav["wav16"]).duration) < 0.1
    summary = run(SCRIPTS / "summarize_recording.py", rec.with_suffix(".csv"))
    assert "[detected]" in summary and "match on inhale/exhale frames" in summary


@real_audio
def test_serve_wav_streams_classifier_frames(breath_wav):
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 22)
    rx.bind(("127.0.0.1", 0))
    run(SCRIPTS / "serve.py", "--source", "wav", "--wav", breath_wav["wav16"], "--detector", "yamnet:w975_botb",
        "--port", rx.getsockname()[1], "--listen-port", "0")
    rx.settimeout(0.5)
    msgs = []
    try:
        while True:
            msgs.append(json.loads(rx.recvfrom(65536)[0]))
    except socket.timeout:
        pass
    frames = [m for m in msgs if m["type"] == "frame"]
    assert msgs[0]["type"] == "hello" and msgs[-1]["type"] == "bye"
    assert msgs[0]["detector"]["name"] == "w975_botb" and msgs[0]["detector"]["sample_rate"] == 16000
    assert len(frames) > 40 and all(len(f["p"]) == 3 and "level_db" in f for f in frames)
    assert {m["phase"] for m in msgs if m["type"] == "phase"} & {"inhale", "exhale"}


@real_audio
def test_evaluate_stream_small(tmp_path):
    out = tmp_path / "s.json"
    run(SCRIPTS / "evaluate_stream.py", "--tag", "w975_botb", "--sessions", "1", "--cycles", "2", "--out", out)
    res = json.loads(out.read_text())
    rows = res["rows"] if isinstance(res, dict) and "rows" in res else res
    assert len(rows) >= 4


@real_audio
def test_eval_continuous_on_labelled_recording(breath_wav, tmp_path):
    v2 = tmp_path / "v2"
    (v2 / "breathing_model" / "data").mkdir(parents=True)
    (v2 / "breathing_model" / "data" / "split").symlink_to(breath_wav["split"])
    out = tmp_path / "c.json"
    run(SCRIPTS / "eval_continuous.py", "--v2", v2, "--split", "split", "--detectors", "yamnet:w975_botb",
        "yamnet:s195_breeze2", "--rules", "argmax", "thr03", "breeze", "--out", out)
    res = json.loads(out.read_text())
    r = {x["method"]: x for x in res["results"]}["w975_botb:argmax"]
    assert r["chunks"] == int(breath_wav["seconds"] / 0.2) - 4
    assert r["aligned"]["balanced_accuracy"] > 0.4   # real breath clips the head was trained on
    assert len(res["results"]) == 6 and res["ms_per_decision"]["w975_botb"] > 0
    s195 = {x["method"]: x for x in res["results"]}["s195_breeze2:thr03"]
    assert s195["chunks"] == r["chunks"] and abs(s195["lag_s"] - 0.0975) < 1e-6


@real_audio
def test_build_embeddings_v2_layout(breath_wav, tmp_path):
    v2 = tmp_path / "v2"
    (v2 / "breathing_model" / "data").mkdir(parents=True)
    (v2 / "breathing_model" / "data" / "split").symlink_to(breath_wav["split"])
    out = tmp_path / "e.npz"
    run(SCRIPTS / "build_embeddings_v2.py", "--v2", v2, "--split", "split", "--input-s", "0.975", "--out", out)
    d = np.load(out)
    assert d["X"].shape[1] == 1024 and len(d["X"]) == len(d["y"]) == len(d["groups"])
    assert set(d["y"].tolist()) == {0, 1, 2} and set(d["groups"].tolist()) == {"Test"}
