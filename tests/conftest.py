from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNTIME = REPO_ROOT / "runtime"


@pytest.fixture
def memory_env(tmp_path: Path) -> dict[str, Any]:
    codex_home = tmp_path / "codex"
    data_root = codex_home / "memory-vault"
    runtime_root = codex_home / "llm-wiki"
    for path in (
        data_root / "captures",
        data_root / "wiki",
        data_root / "ledger",
        runtime_root / "tmp",
        runtime_root / "logs",
    ):
        path.mkdir(parents=True, exist_ok=True)
    (data_root / "SCHEMA_VERSION").write_text("1\n", encoding="utf-8")
    (data_root / "compiler.json").write_text(
        json.dumps({"schema_version": 1, "active_compiler_id": "device-a"}) + "\n",
        encoding="utf-8",
    )
    (runtime_root / "device-id").write_text("device-a\n", encoding="utf-8")
    env = os.environ.copy()
    env.update(
        {
            "CODEX_HOME": str(codex_home),
            "MEMORY_DATA_ROOT": str(data_root),
            "MEMORY_RUNTIME_ROOT": str(runtime_root),
        }
    )
    return {"env": env, "codex": codex_home, "data": data_root, "runtime": runtime_root}


def run_runtime(
    name: str,
    *arguments: str,
    env: dict[str, str],
    check: bool = False,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", str(RUNTIME / name), *arguments],
        check=check,
        text=True,
        capture_output=True,
        env=env,
    )
