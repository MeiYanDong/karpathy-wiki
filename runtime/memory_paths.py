"""Filesystem layout shared by the Codex Memory 2.0 runtime."""

from __future__ import annotations

import os
from pathlib import Path


def env_path(name: str, default: Path) -> Path:
    """Resolve a configurable path without baking in a user name."""
    raw = os.environ.get(name)
    return Path(raw).expanduser().resolve() if raw else default.expanduser().resolve()


CODEX_HOME = env_path("CODEX_HOME", Path("~/.codex"))
DATA_ROOT = env_path("MEMORY_DATA_ROOT", CODEX_HOME / "memory-vault")
RUNTIME_ROOT = env_path("MEMORY_RUNTIME_ROOT", CODEX_HOME / "llm-wiki")

CAPTURES_DIR = DATA_ROOT / "captures"
PROCESSED_DIR = CAPTURES_DIR / "processed"
RETRY_DIR = CAPTURES_DIR / "retry"
FAILED_DIR = CAPTURES_DIR / "failed"
FAILURE_STATE_DIR = CAPTURES_DIR / ".failures"
WIKI_DIR = DATA_ROOT / "wiki"
LEDGER_DIR = DATA_ROOT / "ledger"
EXTENSIONS_DIR = DATA_ROOT / "extensions"
ACTION_LOG = LEDGER_DIR / "compile-actions.jsonl"
CHECKPOINT = DATA_ROOT / "CHECKPOINT.json"
COMPILER_CONFIG = DATA_ROOT / "compiler.json"

TMP_DIR = RUNTIME_ROOT / "tmp"
LOG_DIR = RUNTIME_ROOT / "logs"
INDEX_DIR = RUNTIME_ROOT / "index"
SEARCH_INDEX = INDEX_DIR / "memory-search.sqlite3"
DEFAULT_EVAL_SUITE = EXTENSIONS_DIR / "memory-quality" / "retrieval-eval.json"
LATEST_MANIFEST = TMP_DIR / "latest-codex-compile-manifest.json"
JOB_STATE = TMP_DIR / "memory-compile-job-state.json"
DEVICE_ID = RUNTIME_ROOT / "device-id"
ROLE_CONFIG = RUNTIME_ROOT / "role.json"


def is_within(path: Path, root: Path) -> bool:
    """Return whether path is root or one of its descendants (Python 3.9)."""
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def durable_paths() -> tuple[Path, ...]:
    """Top-level data paths which may be committed by the sync helper."""
    return (
        DATA_ROOT / ".gitignore",
        DATA_ROOT / "README.md",
        DATA_ROOT / "SCHEMA_VERSION",
        CHECKPOINT,
        COMPILER_CONFIG,
        CAPTURES_DIR,
        WIKI_DIR,
        LEDGER_DIR,
        EXTENSIONS_DIR,
    )
