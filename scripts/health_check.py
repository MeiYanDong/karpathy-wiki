#!/usr/bin/env python3
"""Run the versioned health check directly from this checkout."""

import os
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "runtime" / "health_check.py"
os.execv(sys.executable, [sys.executable, str(SCRIPT), *sys.argv[1:]])
