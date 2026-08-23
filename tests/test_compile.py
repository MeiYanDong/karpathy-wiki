from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from conftest import run_runtime


def capture(data: Path, name: str, text: str = "# Capture\n") -> Path:
    path = data / "captures" / name
    path.write_text(text, encoding="utf-8")
    return path


def prepare(context: dict[str, Any], limit: int = 10) -> None:
    result = run_runtime(
        "compile.py",
        "prepare",
        "--limit",
        str(limit),
        env=context["env"],
    )
    assert result.returncode == 0, result.stderr


def test_arbitrary_external_file_is_never_moved(memory_env: dict[str, Any], tmp_path: Path) -> None:
    selected = capture(memory_env["data"], "selected.md")
    outside = tmp_path / "outside.md"
    outside.write_text("private", encoding="utf-8")
    prepare(memory_env)

    result = run_runtime(
        "compile.py",
        "mark-processed",
        str(outside),
        "--decision",
        "skip",
        "--summary",
        "not eligible",
        env=memory_env["env"],
    )

    assert result.returncode == 2
    assert outside.read_text(encoding="utf-8") == "private"
    assert selected.exists()
    assert not (memory_env["data"] / "ledger" / "compile-actions.jsonl").exists()


def test_unselected_capture_is_never_moved(memory_env: dict[str, Any]) -> None:
    first = capture(memory_env["data"], "a.md")
    second = capture(memory_env["data"], "b.md")
    prepare(memory_env, limit=1)

    result = run_runtime(
        "compile.py",
        "mark-processed",
        str(second),
        "--decision",
        "skip",
        "--summary",
        "not selected",
        env=memory_env["env"],
    )

    assert result.returncode == 2
    assert first.exists() and second.exists()


def test_skip_records_hash_and_completes_job(memory_env: dict[str, Any]) -> None:
    raw = capture(memory_env["data"], "decision.md", "stable decision\n")
    expected_hash = hashlib.sha256(raw.read_bytes()).hexdigest()
    prepare(memory_env)

    result = run_runtime(
        "compile.py",
        "mark-processed",
        str(raw),
        "--decision",
        "skip",
        "--summary",
        "duplicate of existing durable rule",
        env=memory_env["env"],
    )

    assert result.returncode == 0, result.stderr
    assert not raw.exists()
    assert (memory_env["data"] / "captures" / "processed" / raw.name).is_file()
    ledger = memory_env["data"] / "ledger" / "compile-actions.jsonl"
    action = json.loads(ledger.read_text(encoding="utf-8").splitlines()[-1])
    assert action["source_sha256"] == expected_hash
    assert action["decision"] == "skip"
    assert action["target_pages"] == []
    state = json.loads(
        (memory_env["runtime"] / "tmp" / "memory-compile-job-state.json").read_text(
            encoding="utf-8"
        )
    )
    assert state["state"] == "complete"
    checkpoint_text = (memory_env["data"] / "CHECKPOINT.json").read_text(encoding="utf-8")
    checkpoint = json.loads(checkpoint_text)
    assert checkpoint["processed"] == 1
    assert checkpoint["ledger_actions"] == 1
    assert str(memory_env["data"]) not in checkpoint_text


def test_merge_requires_existing_wiki_target(memory_env: dict[str, Any]) -> None:
    raw = capture(memory_env["data"], "merge.md")
    prepare(memory_env)

    missing = run_runtime(
        "compile.py",
        "mark-processed",
        str(raw),
        "--decision",
        "merge",
        "--summary",
        "merge decision",
        "--target-page",
        "missing.md",
        env=memory_env["env"],
    )
    assert missing.returncode == 2
    assert raw.exists()

    target = memory_env["data"] / "wiki" / "Existing.md"
    target.write_text("# Existing\n", encoding="utf-8")
    success = run_runtime(
        "compile.py",
        "mark-processed",
        str(raw),
        "--decision",
        "merge",
        "--summary",
        "merged durable decision",
        "--target-page",
        target.name,
        env=memory_env["env"],
    )
    assert success.returncode == 0, success.stderr
    action = json.loads(
        (memory_env["data"] / "ledger" / "compile-actions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()[-1]
    )
    assert action["target_pages"] == [str(target.resolve())]


def test_isolate_selected_capture_to_retry(memory_env: dict[str, Any]) -> None:
    raw = capture(memory_env["data"], "retry.md")
    prepare(memory_env)
    result = run_runtime(
        "compile.py",
        "isolate",
        str(raw),
        "--to",
        "retry",
        "--reason",
        "source requires verification",
        env=memory_env["env"],
    )
    assert result.returncode == 0, result.stderr
    retry = memory_env["data"] / "captures" / "retry" / raw.name
    assert retry.is_file()
    failure = memory_env["data"] / "captures" / ".failures" / f"{raw.name}.json"
    assert json.loads(failure.read_text(encoding="utf-8"))["failure_count"] == 1


def test_non_active_compiler_fails_closed(memory_env: dict[str, Any]) -> None:
    capture(memory_env["data"], "blocked.md")
    (memory_env["runtime"] / "device-id").write_text("device-b\n", encoding="utf-8")
    result = run_runtime("compile.py", "prepare", env=memory_env["env"])
    assert result.returncode == 2
    assert "not the active compiler" in result.stderr


def test_structured_create_and_merge_require_valid_structured_wiki_target(
    memory_env: dict[str, Any],
) -> None:
    raw = capture(
        memory_env["data"],
        "structured.md",
        """---
memory_schema: 1
id: structured.capture
title: Structured capture
memory_type: semantic
scope: global
status: active
stability: stable
importance: high
confidence: confirmed
captured_at: 2026-08-24
source_of_truth: user-confirmation
decision_use: Route future structured memory.
---
# Structured capture

## 决策

Keep the target machine-valid.
""",
    )
    target = memory_env["data"] / "wiki" / "Structured.md"
    target.write_text("# Structured\n", encoding="utf-8")
    prepare(memory_env)

    for decision in ("create", "merge"):
        rejected = run_runtime(
            "compile.py",
            "mark-processed",
            str(raw),
            "--decision",
            decision,
            "--summary",
            f"{decision} structured memory",
            "--target-page",
            target.name,
            env=memory_env["env"],
        )
        assert rejected.returncode == 2
        assert "requires a structured Wiki target" in rejected.stderr
        assert raw.exists()

    target.write_text(
        """---
memory_schema: 1
id: structured.memory
title: Structured
memory_type: semantic
scope: global
status: active
stability: stable
importance: high
confidence: confirmed
captured_at: 2026-08-24
source_of_truth: user-confirmation
---
# Structured

## 当前有效结论

The target is machine-valid.
""",
        encoding="utf-8",
    )
    accepted = run_runtime(
        "compile.py",
        "mark-processed",
        str(raw),
        "--decision",
        "create",
        "--summary",
        "created structured memory",
        "--target-page",
        target.name,
        env=memory_env["env"],
    )
    assert accepted.returncode == 0, accepted.stderr
    assert not raw.exists()
