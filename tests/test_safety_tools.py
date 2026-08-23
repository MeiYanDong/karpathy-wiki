from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from conftest import REPO_ROOT, run_runtime


def git(path: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(path), *arguments],
        check=False,
        text=True,
        capture_output=True,
    )


def test_sync_rejects_paths_outside_data_root(memory_env: dict[str, Any], tmp_path: Path) -> None:
    data = memory_env["data"]
    assert git(data, "init", "-b", "main").returncode == 0
    outside = tmp_path / "outside.md"
    outside.write_text("not memory data", encoding="utf-8")
    result = run_runtime(
        "memory_sync.py",
        "publish",
        "--path",
        str(outside),
        "--message",
        "test",
        env=memory_env["env"],
    )
    assert result.returncode == 2
    assert "inside the memory data repository" in result.stderr
    assert not git(data, "status", "--porcelain=v1").stdout.startswith("A  ../")


def test_secret_scanner_reports_rule_but_not_value(tmp_path: Path) -> None:
    secret = "ghp_" + "abcdefghijklmnopqrstuvwxyz123456"
    path = tmp_path / "note.md"
    path.write_text(f"credential: {secret}\n", encoding="utf-8")
    result = subprocess.run(
        ["python3", str(REPO_ROOT / "runtime" / "secret_scan.py"), str(path)],
        check=False,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 1
    assert "rule=github-token" in result.stdout
    assert secret not in result.stdout


def test_restic_restore_refuses_active_data_root(memory_env: dict[str, Any]) -> None:
    result = run_runtime(
        "restic_backup.py",
        "restore",
        "--target",
        str(memory_env["data"]),
        env=memory_env["env"],
    )
    assert result.returncode == 2
    assert "refusing broad or in-place restore target" in result.stderr


def test_query_returns_relevant_page(memory_env: dict[str, Any]) -> None:
    page = memory_env["data"] / "wiki" / "Memory portability.md"
    page.write_text("# Memory portability\n\n跨电脑同步需要私有仓库。\n", encoding="utf-8")
    result = run_runtime("query.py", "跨电脑同步", env=memory_env["env"])
    assert result.returncode == 0, result.stderr
    assert str(page) in result.stdout
