"""Simulated play sessions on HELD-OUT clips -> ablation of the post-processing.

Streams (built from models/split.json test clips, never seen in training):
  follower : inhale clip, [hold = silence], exhale clip, [hold] ... ; the 'player' follows
             the pacer, so expected phase = ground truth (optionally lagging by --lag s).
  exploit  : non-breathing ESC-50 sounds while the pacer cycles 4-4 (paper: "a player
             actively exploiting the game by talking or screaming still fails").
             ESC-50 has no speech class -> proxy only; record real talking to test properly.
  silent   : background/silence clips while the pacer cycles 4-4.

LIMITATION: dataset clips are ~2-2.5 s, so simulated breaths are shorter than real paced
breaths (4-8 s). Use scripts/live_mic.py --record + detect_file.py for realistic data.
"""

import argparse
import json
from pathlib import Path

import numpy as np
from _common import DATA, MODELS
from breathlab.audio import SR, load_wav
from breathlab.detector import BreathDetector
from breathlab.focus import FocusCircle, FocusConfig
from breathlab.head import DenseHead
from breathlab.pacer import BreathPattern
from breathlab.phases import Phase
from breathlab.postprocess import PhasePostProcessor, PostProcConfig
from breathlab.yamnet import YamnetEmbedder

CONDITIONS = {  # id -> (label, config); None = plain argmax of the head
    "raw": ("raw argmax (no game context)", None),
    "breeze_thr": ("Breeze 2 rule: threshold 0.3", PostProcConfig(use_bias=False, use_prototypes=False,
                                                                    decision="threshold")),
    "breeze_full": ("Breeze 2 rule + 300 ms exhale hold", PostProcConfig(use_bias=False, use_prototypes=False,
                                                                         decision="threshold", exhale_hold_s=0.3)),
    "bias": ("bias only (x1.3/x0.85, argmax)", PostProcConfig(use_prototypes=False)),
    "proto_assigned": ("bias + prototypes, store=assigned", PostProcConfig(store="assigned")),
    "proto_expected": ("bias + prototypes, store=expected", PostProcConfig(store="expected")),
}


def load_clips(split):
    root = DATA / "Breathing-Classification" / "data"
    out = {"inhale": [], "exhale": [], "silence": [], "esc": []}
    for c in split["test_clips"]:
        kind, name = c.split("/", 1)
        path = (DATA / "ESC-50" / "audio" / name) if kind == "esc" else root / kind / name
        out[kind].append(load_wav(path))
    return out


def fit_len(x, n, rng):
    if len(x) >= n:
        s = rng.integers(0, len(x) - n + 1)
        return x[s:s + n]
    return np.tile(x, int(np.ceil(n / len(x))))[:n]


def follower_stream(clips, rng, cycles, pattern):
    audio, lab = [], []
    for _ in range(cycles):
        for name, ph, dur in pattern.segments:
            if name == "inhale":
                x = clips["inhale"][rng.integers(len(clips["inhale"]))]
            elif name == "exhale":
                x = clips["exhale"][rng.integers(len(clips["exhale"]))]
            else:
                x = fit_len(clips["silence"][rng.integers(len(clips["silence"]))], int(dur * SR), rng)
            audio.append(x)
            lab.append(np.full(len(x), int(ph)))
    return np.concatenate(audio), np.concatenate(lab)


def background_stream(pool, rng, seconds):
    audio = []
    while sum(map(len, audio)) < seconds * SR:
        audio.append(pool[rng.integers(len(pool))])
    a = np.concatenate(audio)[: int(seconds * SR)]
    return a, np.full(len(a), int(Phase.NONE))


def probs(det, audio):
    det.reset()
    fr = det.push(audio)
    return np.array([f.t for f in fr]), np.array([f.p_raw for f in fr])


def replay(cfg, ts, P, expected):
    if cfg is None:
        return P.argmax(1)
    pp = PhasePostProcessor(cfg)
    return np.array([int(pp.step(p, Phase(e), t)) for t, p, e in zip(ts, P, expected)])


def focus_time(pred, expected, hop):
    fc = FocusCircle(FocusConfig())
    for i, (d, e) in enumerate(zip(pred, expected)):
        fc.update(hop, Phase(d), Phase(e))
        if fc.focused:
            return (i + 1) * hop
    return float("inf")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", type=int, default=12)
    ap.add_argument("--cycles", type=int, default=10)
    ap.add_argument("--hop", type=float, default=0.25)
    ap.add_argument("--input-s", type=float, default=0.975, help="audio per decision; 0.195 = Breeze 2 snippets")
    ap.add_argument("--tag", default="w975_botb", help="use models/head_<tag>.json + split_<tag>.json")
    ap.add_argument("--lag", type=float, default=0.0, help="player lags the pacer by this (s)")
    ap.add_argument("--no-latency-comp", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", help="write the results table as JSON")
    a = ap.parse_args()

    rng = np.random.default_rng(a.seed)
    sfx = f"_{a.tag}" if a.tag else ""
    split = json.loads((MODELS / f"split{sfx}.json").read_text())
    clips = load_clips(split)
    print({k: len(v) for k, v in clips.items()}, "held-out clips")
    det = BreathDetector(YamnetEmbedder(), DenseHead.load(MODELS / f"head{sfx}.json"), PhasePostProcessor(),
                         hop_s=a.hop, latency_compensation=not a.no_latency_comp, input_s=a.input_s)
    pacer44 = BreathPattern.parse("4-4")
    lagN = int(a.lag * SR)

    def truth_at(lab, ts):
        idx = np.clip((ts * SR).astype(int), 0, len(lab) - 1)
        return lab[idx]

    runs = {"follower": [], "exploit": [], "silent": []}
    for s in range(a.sessions):
        pat = BreathPattern.parse(["4-4", "4-4-4-4"][s % 2])
        audio, lab = follower_stream(clips, rng, a.cycles, pat)
        ts, P = probs(det, audio)
        truth = truth_at(lab, ts)
        # expected = what the pacer asked for; a lagging player does it `lag` seconds later
        expected = truth_at(np.concatenate([lab[lagN:], np.full(lagN, lab[-1])]), ts)
        runs["follower"].append((ts, P, truth, expected))
        for kind, pool in (("exploit", clips["esc"]), ("silent", clips["silence"])):
            audio, lab = background_stream(pool, rng, 60)
            ts, P = probs(det, audio)
            expected = np.array([int(pacer44.at(t)[1]) for t in ts])
            runs[kind].append((ts, P, truth_at(lab, ts), expected))

    hdr = f"{'condition':42s} {'follower acc':>12s} {'follower match':>14s} {'t_focus fol.':>12s} " \
          f"{'exploit match':>13s} {'t_focus expl.':>13s} {'silent match':>12s}"
    print("\n" + hdr + "\n" + "-" * len(hdr))
    table = []
    for cid, (name, cfg) in CONDITIONS.items():
        row = {}
        for kind, rs in runs.items():
            acc, match, tf = [], [], []
            for ts, P, truth, expected in rs:
                pred = replay(cfg, ts, P, expected)
                acc.append((pred == truth).mean())
                breath = expected != int(Phase.NONE)
                match.append((pred[breath] == expected[breath]).mean())
                tf.append(focus_time(pred, expected, a.hop))
            row[kind] = (np.mean(acc), np.mean(match), np.median(tf))
        f, e, si = row["follower"], row["exploit"], row["silent"]
        table.append({"condition_id": cid, "condition": name, "follower_acc": f[0], "follower_match": f[1], "t_focus_follower_s": f[2],
                      "exploit_match": e[1], "t_focus_exploit_s": e[2], "silent_match": si[1]})
        print(f"{name:42s} {f[0]:12.3f} {f[1]:14.3f} {f[2]:11.1f}s {e[1]:13.3f} {e[2]:12.1f}s {si[1]:12.3f}")
    if a.out:
        def clean(v):
            return None if isinstance(v, float) and not np.isfinite(v) else round(float(v), 4)
        rows = [{k: (v if k.startswith("condition") else clean(v)) for k, v in r.items()} for r in table]
        Path(a.out).write_text(json.dumps({"args": vars(a), "rows": rows}, indent=1))
    print("\nfollower acc   = frame accuracy vs ground truth (all 3 classes)")
    print("match          = share of inhale/exhale pacer frames where detection == pacer (higher is better "
          "for follower, LOWER is better for exploit/silent)")
    print("t_focus        = median seconds until the focus circle is fully contracted (FocusConfig defaults; "
          "inf = never in session)")


if __name__ == "__main__":
    main()
