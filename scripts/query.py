#!/usr/bin/env python3
"""Run local Wiki recall directly from this checkout."""

import os
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "runtime" / "query.py"
os.execv(sys.executable, [sys.executable, str(SCRIPT), *sys.argv[1:]])
