"""Windowless launcher for FinanceTracker (runs via pythonw.exe with no console window)."""

import sys
from pathlib import Path

_APP_DIR = str(Path(__file__).resolve().parent)
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

from main import main

if __name__ == "__main__":
    raise SystemExit(main())
