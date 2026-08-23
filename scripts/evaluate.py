#!/usr/bin/env python3
"""Evaluate local memory retrieval from this checkout."""

import os
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "runtime" / "evaluate.py"
os.execv(sys.executable, [sys.executable, str(SCRIPT), *sys.argv[1:]])
