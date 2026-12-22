"""Shared code of scripts/run_eval.py (the benchmark) and scripts/labels.py (the labels)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = ROOT / "eval"

# So that bench modules can import the app's own pipeline as `app`.
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))
