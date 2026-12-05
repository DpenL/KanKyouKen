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

loso = json.loads((ARTIFACTS / "loso.json").read_text())
write("loso", [{"session": r["session"].removeprefix("breath:"), "esc_fold": r["esc_fold"],
                "windows": r["windows"], "balanced_accuracy": r["balanced_accuracy"],
                "esc_false_breath_rate": r["esc_false_breath_rate"]} for r in loso],
      "scripts/train_head.py --cv (leave-one-session-out)")

tr = json.loads((ARTIFACTS / "train_report.json").read_text())
test = next(r for r in tr["reports"] if r["name"].startswith("TEST"))
write("test_confusion", [{"true_class": c, **{f"pred_{p}": test["confusion"][i][j] for j, p in enumerate(CLASSES)}}
                         for i, c in enumerate(CLASSES)],
      f"scripts/train_head.py (held-out groups: {', '.join(tr['test_groups'])})")

COND_IDS = ["raw", "bias", "proto_assigned", "proto_expected", "proto_assigned_hold"]  # CONDITIONS order
SCEN = {"lag0": "Player on time", "lag1": "Player 1 s late", "nocomp": "On time, no latency compensation"}
rows = []
for key, label in SCEN.items():
    d = json.loads((ARTIFACTS / f"ablation_{key}.json").read_text())
    for cid, r in zip(COND_IDS, d["rows"]):
        rows.append({"scenario_id": key, "scenario": label, "condition_id": cid,
                     "sessions": d["args"]["sessions"], **r})
write("ablation", rows, "scripts/evaluate_stream.py --out ... (default, --lag 1.0, --no-latency-comp)")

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
