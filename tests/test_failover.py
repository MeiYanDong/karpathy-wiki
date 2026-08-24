from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from conftest import REPO_ROOT


def run(command: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, check=False, text=True, capture_output=True)


def git(path: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return run(["git", "-C", str(path), *arguments])


def prepare_clone(tmp_path: Path) -> tuple[Path, Path]:
    old_data = tmp_path / "old-memory"
    remote = tmp_path / "memory-remote.git"
    replacement_data = tmp_path / "replacement-memory"
    (old_data / "wiki").mkdir(parents=True)
    (old_data / "SCHEMA_VERSION").write_text("1\n", encoding="utf-8")
    (old_data / "compiler.json").write_text(
        json.dumps({"schema_version": 1, "active_compiler_id": "old-device"}) + "\n",
        encoding="utf-8",
    )
    (old_data / "wiki" / "Migration.md").write_text(
        "# Migration\n\n旧电脑停止后,新电脑从私有 Git 恢复 Markdown 记忆。\n",
        encoding="utf-8",
    )
    assert git(old_data, "init", "-b", "main").returncode == 0
    assert git(old_data, "config", "user.name", "Memory Test").returncode == 0
    assert git(old_data, "config", "user.email", "memory-test@example.invalid").returncode == 0
    assert git(old_data, "add", ".").returncode == 0
    assert git(old_data, "commit", "-m", "old computer memory").returncode == 0
    assert run(["git", "init", "--bare", str(remote)]).returncode == 0
    assert git(old_data, "remote", "add", "origin", str(remote)).returncode == 0
    assert git(old_data, "push", "-u", "origin", "main").returncode == 0
    assert (
        run(["git", "clone", "--branch", "main", str(remote), str(replacement_data)]).returncode
        == 0
    )
    assert git(replacement_data, "config", "user.name", "Memory Test").returncode == 0
    assert (
        git(replacement_data, "config", "user.email", "memory-test@example.invalid").returncode == 0
    )
    return replacement_data, remote


def test_replacement_reads_old_memory_then_pushes_compiler_takeover(tmp_path: Path) -> None:
    data, remote = prepare_clone(tmp_path)
    codex = tmp_path / "replacement-codex"
    agents = tmp_path / "replacement-agents"
    bootstrap = run(
        [
            "python3",
            str(REPO_ROOT / "scripts" / "bootstrap.py"),
            "--codex-home",
            str(codex),
            "--data-root",
            str(data),
            "--agents-home",
            str(agents),
            "--mode",
            "reader",
            "--replace-managed",
        ]
    )
    assert bootstrap.returncode == 0, bootstrap.stderr
    role = json.loads((codex / "llm-wiki" / "role.json").read_text(encoding="utf-8"))
    assert role["role"] == "reader"

    env = os.environ.copy()
    env.update(
        {
            "CODEX_HOME": str(codex),
            "MEMORY_DATA_ROOT": str(data),
            "MEMORY_RUNTIME_ROOT": str(codex / "llm-wiki"),
        }
    )
    query = subprocess.run(
        [
            "python3",
            str(codex / "llm-wiki" / "scripts" / "query.py"),
            "旧电脑停止后怎样恢复 Markdown 记忆?",
            "--json",
        ],
        check=False,
        text=True,
        capture_output=True,
        env=env,
    )
    assert query.returncode == 0, query.stderr
    assert json.loads(query.stdout)["results"][0]["title"] == "Migration"

    takeover = run(
        [
            "python3",
            str(REPO_ROOT / "scripts" / "failover.py"),
            "--codex-home",
            str(codex),
            "--data-root",
            str(data),
            "--confirm",
            "TAKEOVER",
            "--reason",
            "old computer retired",
        ]
    )
    assert takeover.returncode == 0, takeover.stderr
    replacement_id = (codex / "llm-wiki" / "device-id").read_text(encoding="utf-8").strip()
    published = run(["git", "--git-dir", str(remote), "show", "main:compiler.json"])
    assert published.returncode == 0, published.stderr
    compiler = json.loads(published.stdout)
    assert compiler["active_compiler_id"] == replacement_id
    assert compiler["previous_compiler_id"] == "old-device"
    assert compiler["reason"] == "old computer retired"
    assert json.loads((codex / "llm-wiki" / "role.json").read_text())["role"] == "compiler"
    assert git(data, "status", "--porcelain=v1").stdout == ""


def test_replacement_takeover_refuses_dirty_private_clone(tmp_path: Path) -> None:
    data, _remote = prepare_clone(tmp_path)
    codex = tmp_path / "replacement-codex"
    agents = tmp_path / "replacement-agents"
    bootstrap = run(
        [
            "python3",
            str(REPO_ROOT / "scripts" / "bootstrap.py"),
            "--codex-home",
            str(codex),
            "--data-root",
            str(data),
            "--agents-home",
            str(agents),
            "--mode",
            "reader",
            "--replace-managed",
        ]
    )
    assert bootstrap.returncode == 0, bootstrap.stderr
    (data / "local-only.md").write_text("not synchronized\n", encoding="utf-8")

    takeover = run(
        [
            "python3",
            str(REPO_ROOT / "scripts" / "failover.py"),
            "--codex-home",
            str(codex),
            "--data-root",
            str(data),
            "--confirm",
            "TAKEOVER",
            "--reason",
            "old computer retired",
        ]
    )
    assert takeover.returncode == 2
    assert "data repository must be clean before failover" in takeover.stderr
