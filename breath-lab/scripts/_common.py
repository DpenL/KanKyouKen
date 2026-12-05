import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DATA = ROOT / "data"
MODELS = ROOT / "models"
ARTIFACTS = ROOT / "artifacts"
for d in (DATA, MODELS, ARTIFACTS):
    d.mkdir(exist_ok=True)
