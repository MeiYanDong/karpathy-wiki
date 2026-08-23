#!/usr/bin/env python3
"""Manage the derived local memory index from this checkout."""

import os
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "runtime" / "index.py"
os.execv(sys.executable, [sys.executable, str(SCRIPT), *sys.argv[1:]])
