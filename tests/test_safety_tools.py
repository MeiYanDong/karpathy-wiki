from __future__ import annotations

import os
import subprocess
import sys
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


def test_sync_publishes_allowlisted_extension_resource(
    memory_env: dict[str, Any], tmp_path: Path
) -> None:
    data = memory_env["data"]
    remote = tmp_path / "memory-remote.git"
    assert git(data, "init", "-b", "main").returncode == 0
    assert git(data, "config", "user.name", "Memory Test").returncode == 0
    assert git(data, "config", "user.email", "memory-test@example.invalid").returncode == 0
    assert git(data, "add", ".").returncode == 0
    assert git(data, "commit", "-m", "initial memory state").returncode == 0
    assert (
        subprocess.run(
            ["git", "init", "--bare", str(remote)], check=False, capture_output=True
        ).returncode
        == 0
    )
    assert git(data, "remote", "add", "origin", str(remote)).returncode == 0
    assert git(data, "push", "-u", "origin", "main").returncode == 0

    resource = data / "extensions" / "skysight" / "resources" / "summary.md"
    resource.parent.mkdir(parents=True)
    resource.write_text("# Private observation summary\n", encoding="utf-8")

    result = run_runtime(
        "memory_sync.py",
        "publish",
        "--path",
        str(resource),
        "--require-active-compiler",
        "--message",
        "sync extension resource",
        env=memory_env["env"],
    )

    assert result.returncode == 0, result.stderr
    assert "memory_sync=published" in result.stdout
    assert git(data, "status", "--porcelain=v1").stdout == ""
    published = subprocess.run(
        ["git", "--git-dir", str(remote), "show", "main:extensions/skysight/resources/summary.md"],
        check=False,
        text=True,
        capture_output=True,
    )
    assert published.returncode == 0, published.stderr
    assert published.stdout == "# Private observation summary\n"


def test_maintenance_publishes_extension_before_clean_pull(tmp_path: Path) -> None:
    codex = tmp_path / "codex"
    data = codex / "memories"
    agents = tmp_path / "agents"
    remote = tmp_path / "memory-remote.git"
    data.mkdir(parents=True)
    assert git(data, "init", "-b", "main").returncode == 0
    assert git(data, "config", "user.name", "Memory Test").returncode == 0
    assert git(data, "config", "user.email", "memory-test@example.invalid").returncode == 0

    bootstrap = subprocess.run(
        [
            "python3",
            str(REPO_ROOT / "scripts" / "bootstrap.py"),
            "--codex-home",
            str(codex),
            "--agents-home",
            str(agents),
            "--data-root",
            str(data),
            "--mode",
            "compiler",
        ],
        check=False,
        text=True,
        capture_output=True,
    )
    assert bootstrap.returncode == 0, bootstrap.stderr
    assert git(data, "add", ".").returncode == 0
    assert git(data, "commit", "-m", "initial memory state").returncode == 0
    assert (
        subprocess.run(
            ["git", "init", "--bare", str(remote)], check=False, capture_output=True
        ).returncode
        == 0
    )
    assert git(data, "remote", "add", "origin", str(remote)).returncode == 0
    assert git(data, "push", "-u", "origin", "main").returncode == 0

    resource = data / "extensions" / "skysight" / "resources" / "summary.md"
    resource.parent.mkdir(parents=True)
    resource.write_text("# Generated before maintenance\n", encoding="utf-8")
    env = os.environ.copy()
    env.update(
        {
            "MEMORY_DATA_ROOT": str(data),
            "MEMORY_RUNTIME_ROOT": str(codex / "llm-wiki"),
            "MEMORY_PYTHON": sys.executable,
        }
    )

    maintenance = subprocess.run(
        ["/bin/zsh", str(codex / "llm-wiki" / "scripts" / "run_memory_maintenance.sh")],
        check=False,
        text=True,
        capture_output=True,
        env=env,
    )

    assert maintenance.returncode == 0, maintenance.stderr
    assert "memory_sync=published" in maintenance.stdout
    assert "memory_sync=pulled_ff_only" in maintenance.stdout
    assert git(data, "status", "--porcelain=v1").stdout == ""
    published = subprocess.run(
        ["git", "--git-dir", str(remote), "show", "main:extensions/skysight/resources/summary.md"],
        check=False,
        text=True,
        capture_output=True,
    )
    assert published.returncode == 0, published.stderr
    assert published.stdout == "# Generated before maintenance\n"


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
