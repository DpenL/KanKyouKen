"""Package bench results (artifacts/*.json, data/embeddings.npz) as {rows, meta} JSON files
for the status dashboard -> artifacts/dashboard/*.json. Run after train_head.py (default and
--cv) and evaluate_stream.py --out artifacts/ablation_{lag0,lag1,nocomp}.json."""

import json
import subprocess
import wave
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from _common import ARTIFACTS, DATA

OUT = ARTIFACTS / "dashboard"
OUT.mkdir(exist_ok=True)
CODE = Path(__file__).read_text()
COMMIT = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                        cwd=Path(__file__).parent).stdout.strip()
NOW = datetime.now(timezone.utc).isoformat(timespec="seconds")


def write(name, rows, made_by):
    meta = [{"label": "Made by", "value": made_by},
            {"label": "breath-lab commit", "value": COMMIT},
            {"label": "Generated", "value": NOW},
            {"label": "export_dashboard_data.py", "value": CODE, "type": "code", "lang": "python"}]
    (OUT / f"{name}.json").write_text(json.dumps({"rows": rows, "meta": meta}, indent=1))
    print(name, len(rows), "rows")


CLASSES = ["inhale", "exhale", "none"]
VARIANTS = {  # tag -> (label, seconds of audio per decision, training recipe)
    "w975_botb": ("0.975 s windows, balanced, ReLU (BotB as written)", 0.975, "botb"),
    "w975_breeze2": ("0.975 s windows, unbalanced, swish", 0.975, "breeze2"),
    "s195_botb": ("0.195 s snippets, balanced, ReLU", 0.195, "botb"),
    "s195_breeze2": ("0.195 s snippets, unbalanced, swish (Breeze 2 recipe)", 0.195, "breeze2"),
}

rows = []
for tag, (label, inp, recipe) in VARIANTS.items():
    for r in json.loads((ARTIFACTS / f"loso_{tag}.json").read_text()):
        rows.append({"variant": tag, "variant_label": label, "session": r["session"].removeprefix("breath:"),
                     "esc_fold": r["esc_fold"], "windows": r["windows"],
                     "balanced_accuracy": r["balanced_accuracy"],
                     "balanced_accuracy_thr03": r["balanced_accuracy_thr03"],
                     "esc_false_breath_rate": r["esc_false_breath_rate"]})
write("loso", rows, "scripts/train_head.py --cv --recipe <recipe> --emb <file> --tag <variant>")

rows = []
for tag, (label, inp, recipe) in VARIANTS.items():
    tr = json.loads((ARTIFACTS / f"train_report_{tag}.json").read_text())
    t = next(r for r in tr["reports"] if r["name"].startswith("TEST"))
    rows.append({"variant": tag, "variant_label": label, "input_s": inp, "recipe": recipe,
                 "test_balanced_accuracy": t["balanced_accuracy"],
                 "test_balanced_accuracy_thr03": t["balanced_accuracy_thr03"],
                 "test_esc_false_breath_rate": t["esc_false_breath_rate"], "test_windows": t["windows"]})
write("variants", rows, "scripts/train_head.py --recipe <recipe> --emb <file> --tag <variant> (held-out groups: "
      + ", ".join(tr["test_groups"]) + ")")

tr = json.loads((ARTIFACTS / "train_report_w975_botb.json").read_text())
test = next(r for r in tr["reports"] if r["name"].startswith("TEST"))
write("test_confusion", [{"true_class": c, **{f"pred_{p}": test["confusion"][i][j] for j, p in enumerate(CLASSES)}}
                         for i, c in enumerate(CLASSES)],
      "scripts/train_head.py --tag w975_botb (held-out test set)")

SCEN = {"w975_botb": "0.975 s windows (BotB as written), player on time",
        "w975_botb_lag1": "0.975 s windows, player 1 s late",
        "s195_botb": "0.195 s snippets, balanced head",
        "s195_breeze2": "0.195 s snippets, Breeze 2 recipe"}
rows = []
for key, label in SCEN.items():
    d = json.loads((ARTIFACTS / f"stream_{key}.json").read_text())
    for r in d["rows"]:
        rows.append({"scenario_id": key, "scenario": label, "sessions": d["args"]["sessions"],
                     "decision_every_s": d["args"]["hop"], **r})
write("ablation", rows, "scripts/evaluate_stream.py --tag <variant> [--lag 1.0] [--input-s 0.195 --hop 0.195] --out ...")

e = np.load(DATA / "embeddings.npz")
win = Counter(zip(np.where(np.char.startswith(e["sources"].astype(str), "esc50"), "ESC-50", "Breathing-Classification"),
                  [CLASSES[i] for i in e["y"]]))
agg = defaultdict(lambda: {"clips": 0, "seconds": 0.0, "sessions": set()})
bdir = DATA / "Breathing-Classification" / "data"
for folder, cls in (("inhale", "inhale"), ("exhale", "exhale"), ("silence", "none")):
    for f in bdir.joinpath(folder).glob("*.wav"):
        with wave.open(str(f)) as w:
            a = agg[("Breathing-Classification", cls)]
            a["clips"] += 1
            a["seconds"] += w.getnframes() / w.getframerate()
            a["sessions"].add(f.stem[:13])
esc_clips = len({c for c, s in zip(e["clips"], e["sources"]) if str(s).startswith("esc50")})
agg[("ESC-50", "none")].update(clips=esc_clips, seconds=esc_clips * 5.0)
write("dataset", [{"source": s, "class": c, "clips": v["clips"], "minutes": round(v["seconds"] / 60, 1),
                   "windows": win[(s, c)], "recording_sessions": len(v["sessions"]) or None}
                  for (s, c), v in sorted(agg.items())],
      "scripts/build_embeddings.py output + wav headers (ESC-50 minus 'breathing'; clips are 5 s)")

# continuous, belt-labelled recordings of unseen people (scripts/eval_continuous.py)
cont_path = ARTIFACTS / "continuous_eval.json"
if cont_path.exists():
    cont = json.loads(cont_path.read_text())
    TRAIN = {"desktop": "v1 desktop clips (Sankowski)", "v2": "v2 recordings (3 people)"}
    rows = []
    for r in cont["results"]:
        tag, rule = r["method"].split(":")
        if tag == "v2":
            label, train, inp = "v2 transformer (authors' model)", TRAIN["v2"], 3.5
        else:
            inp = 0.195 if tag.startswith("s195") else 0.975
            train = TRAIN["v2"] if "_v2_" in tag else TRAIN["desktop"]
            recipe = "Breeze 2 recipe" if tag.endswith("breeze2") else "BotB recipe"
            label = f"YAMNet {inp} s, {recipe}" + (", threshold 0.3" if rule == "thr03" else "")
        a = r["aligned"]
        rows.append({"method_id": r["method"], "method": label, "trained_on": train, "audio_s": inp,
                     "lag_s": r["lag_s"], "accuracy": a["accuracy"], "balanced_accuracy": a["balanced_accuracy"],
                     "causal_accuracy": r["causal"]["accuracy"], "recall_inhale": a["recall_inhale"],
                     "recall_exhale": a["recall_exhale"], "recall_none": a["recall_none"],
                     "breath_rate_mae_bpm": r["breath_rate_mae_bpm"]})
    write("continuous", rows, f"scripts/eval_continuous.py --v2 <repo> ({cont['files']} recordings, "
          f"{cont['speakers']} unseen speakers, split {cont['split']})")
