from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

from conftest import REPO_ROOT


def run(command: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        check=False,
        text=True,
        capture_output=True,
    )


def test_bootstrap_migrates_without_deleting_legacy_data(tmp_path: Path) -> None:
    codex = tmp_path / "codex"
    data = codex / "memory-vault"
    native_memories = codex / "memories"
    agents = tmp_path / "agents"
    inbox = codex / "llm-wiki" / "inbox"
    inbox.mkdir(parents=True)
    (inbox / "capture.md").write_text("important\n", encoding="utf-8")
    retired = codex / "llm-wiki" / "scripts" / "restic_backup.py"
    retired.parent.mkdir(parents=True)
    retired.write_text("obsolete\n", encoding="utf-8")
    native_memories.mkdir(parents=True)
    (native_memories / "native-sentinel.md").write_text("Codex owns this\n", encoding="utf-8")
    data.mkdir(parents=True)
    assert run(["git", "init", "-b", "main"], cwd=data).returncode == 0

    command = [
        "python3",
        str(REPO_ROOT / "scripts" / "bootstrap.py"),
        "--codex-home",
        str(codex),
        "--agents-home",
        str(agents),
        "--mode",
        "compiler",
        "--migrate-existing-inbox",
        "--replace-managed",
    ]
    result = run(command)
    assert result.returncode == 0, result.stderr
    assert inbox.is_symlink()
    assert inbox.resolve() == (data / "captures").resolve()
    assert (data / "captures" / "capture.md").read_text(encoding="utf-8") == "important\n"
    backups = list((codex / "llm-wiki").glob("inbox.pre-portable-*"))
    assert len(backups) == 1
    assert (backups[0] / "capture.md").read_text(encoding="utf-8") == "important\n"

    deployment = json.loads((codex / "llm-wiki" / "deployment.json").read_text())
    for filename, expected in deployment["sha256"].items():
        actual = hashlib.sha256(
            (codex / "llm-wiki" / "scripts" / filename).read_bytes()
        ).hexdigest()
        assert actual == expected
    assert (agents / "skills" / "llm-wiki").resolve() == REPO_ROOT.resolve()
    assert (agents / "skills" / "personal-memory").is_symlink()
    assert "持久记忆协议 4.0" in (codex / "AGENTS.md").read_text(encoding="utf-8")
    assert not retired.exists()
    assert (native_memories / "native-sentinel.md").read_text() == "Codex owns this\n"
    compiler = json.loads((data / "compiler.json").read_text(encoding="utf-8"))
    device = (codex / "llm-wiki" / "device-id").read_text(encoding="utf-8").strip()
    assert compiler["active_compiler_id"] == device

    second = run(command)
    assert second.returncode == 0, second.stderr
    assert len(list((codex / "llm-wiki").glob("inbox.pre-portable-*"))) == 1


def test_bootstrap_refuses_implicit_compiler_takeover(tmp_path: Path) -> None:
    codex = tmp_path / "codex"
    data = codex / "memory-vault"
    agents = tmp_path / "agents"
    data.mkdir(parents=True)
    assert run(["git", "init", "-b", "main"], cwd=data).returncode == 0
    (data / "compiler.json").write_text(
        json.dumps({"schema_version": 1, "active_compiler_id": "another-device"}),
        encoding="utf-8",
    )
    result = run(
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
            "compiler",
        ]
    )
    assert result.returncode != 0
    assert "explicit takeover" in result.stderr


def test_bootstrap_refuses_codex_native_memory_directory(tmp_path: Path) -> None:
    codex = tmp_path / "codex"
    native_memories = codex / "memories"
    native_memories.mkdir(parents=True)
    assert run(["git", "init", "-b", "main"], cwd=native_memories).returncode == 0

    result = run(
        [
            "python3",
            str(REPO_ROOT / "scripts" / "bootstrap.py"),
            "--codex-home",
            str(codex),
            "--data-root",
            str(native_memories),
            "--agents-home",
            str(tmp_path / "agents"),
            "--mode",
            "reader",
        ]
    )

    assert result.returncode != 0
    assert "refusing Codex-native memory directory" in result.stderr
    assert "memory-vault" in result.stderr


def test_bootstrap_replaces_stale_inbox_symlink_without_touching_old_target(
    tmp_path: Path,
) -> None:
    codex = tmp_path / "codex"
    data = codex / "memory-vault"
    old_captures = codex / "memories" / "captures"
    inbox = codex / "llm-wiki" / "inbox"
    old_captures.mkdir(parents=True)
    data.mkdir(parents=True)
    (old_captures / "native-sentinel.md").write_text("keep native data\n", encoding="utf-8")
    inbox.parent.mkdir(parents=True)
    inbox.symlink_to(old_captures, target_is_directory=True)
    assert run(["git", "init", "-b", "main"], cwd=data).returncode == 0

    result = run(
        [
            "python3",
            str(REPO_ROOT / "scripts" / "bootstrap.py"),
            "--codex-home",
            str(codex),
            "--agents-home",
            str(tmp_path / "agents"),
            "--mode",
            "reader",
            "--replace-managed",
        ]
    )

    assert result.returncode == 0, result.stderr
    assert inbox.is_symlink()
    assert inbox.resolve() == (data / "captures").resolve()
    assert (old_captures / "native-sentinel.md").read_text() == "keep native data\n"
