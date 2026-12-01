"""SageMaker Processing entry point (runnable locally). Reuses src.models.train with container paths."""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(os.getenv("SM_CODE", Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(ROOT))
from src import config as C  # noqa: E402

inp = Path(os.getenv("SM_INPUT", "/opt/ml/processing/input/features"))
out = Path(os.getenv("SM_OUTPUT", "/opt/ml/processing/output/model"))
out.mkdir(parents=True, exist_ok=True)

_orig = C.load_config


def patched(*a, **k):
    cfg = _orig(*a, **k)
    cfg["paths"].update(processed_dir=inp, models_dir=out, reports_dir=out)
    (out / "figures").mkdir(exist_ok=True)
    return cfg


C.load_config = patched
import src.models.train as T  # noqa: E402
T.load_config = patched
T.main()
shutil.copy(inp / "model_scores.csv", out / "model_scores.csv") if (inp / "model_scores.csv").exists() and inp != out else None
print("artifacts:", sorted(p.name for p in out.iterdir()))
