from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT, run_runtime

VALID_CAPTURE = """---
memory_schema: 1
id: test.capture
title: Test capture
memory_type: semantic
scope: global
status: active
stability: stable
importance: high
confidence: confirmed
captured_at: 2026-08-24
source_of_truth: user-confirmation
decision_use: Route a future test decision.
---
# Test capture

## 决策

Publish only after deterministic validation.
"""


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


def test_sync_rejects_explicit_compiler_owned_state_without_commit_or_push(
    memory_env: dict[str, Any],
    tmp_path: Path,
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
    initial_head = git(data, "rev-parse", "HEAD").stdout.strip()
    page = data / "wiki" / "Bad.md"
    page.write_text("# Ungated Wiki change\n", encoding="utf-8")

    rejected = run_runtime(
        "memory_sync.py",
        "publish",
        "--path",
        str(page),
        "--message",
        "must not bypass compiler gates",
        env=memory_env["env"],
    )

    assert rejected.returncode == 2
    assert "compiler-owned durable state requires --all-durable" in rejected.stderr
    assert git(data, "rev-parse", "HEAD").stdout.strip() == initial_head
    assert git(data, "diff", "--cached", "--name-only").stdout == ""
    remote_head = subprocess.run(
        ["git", "--git-dir", str(remote), "rev-parse", "main"],
        check=False,
        text=True,
        capture_output=True,
    )
    assert remote_head.returncode == 0
    assert remote_head.stdout.strip() == initial_head


def test_sync_blocks_invalid_new_capture_before_staging(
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

    capture = data / "captures" / "new-capture.md"
    capture.write_text("# Unstructured transcript\n", encoding="utf-8")
    rejected = run_runtime(
        "memory_sync.py",
        "publish",
        "--path",
        str(capture),
        "--message",
        "publish invalid capture",
        env=memory_env["env"],
    )

    assert rejected.returncode == 2
    assert "capture validation failed" in rejected.stderr
    assert git(data, "diff", "--cached", "--name-only").stdout == ""
    assert git(data, "log", "-1", "--pretty=%s").stdout.strip() == "initial memory state"

    capture.write_text(VALID_CAPTURE, encoding="utf-8")
    accepted = run_runtime(
        "memory_sync.py",
        "publish",
        "--path",
        str(capture),
        "--message",
        "publish valid capture",
        env=memory_env["env"],
    )
    assert accepted.returncode == 0, accepted.stderr
    assert "memory_sync=published" in accepted.stdout
    published = subprocess.run(
        ["git", "--git-dir", str(remote), "show", "main:captures/new-capture.md"],
        check=False,
        text=True,
        capture_output=True,
    )
    assert published.returncode == 0, published.stderr
    assert published.stdout == VALID_CAPTURE


def test_full_durable_publish_requires_live_private_quality_suite(
    memory_env: dict[str, Any],
) -> None:
    data = memory_env["data"]
    assert git(data, "init", "-b", "main").returncode == 0
    assert git(data, "config", "user.name", "Memory Test").returncode == 0
    assert git(data, "config", "user.email", "memory-test@example.invalid").returncode == 0
    assert git(data, "add", ".").returncode == 0
    assert git(data, "commit", "-m", "initial memory state").returncode == 0
    initial_head = git(data, "rev-parse", "HEAD").stdout.strip()
    (data / "CHECKPOINT.json").write_text('{"changed": true}\n', encoding="utf-8")

    rejected = run_runtime(
        "memory_sync.py",
        "publish",
        "--all-durable",
        "--message",
        "must pass private quality gates",
        env=memory_env["env"],
    )

    assert rejected.returncode == 2
    assert "compiler quality gate failed: memory-eval-tune" in rejected.stderr
    assert git(data, "rev-parse", "HEAD").stdout.strip() == initial_head
    assert git(data, "diff", "--cached", "--name-only").stdout == ""


def test_full_durable_publish_runs_quality_gates_before_push(
    memory_env: dict[str, Any],
    tmp_path: Path,
) -> None:
    data = memory_env["data"]
    remote = tmp_path / "memory-remote.git"
    page = data / "wiki" / "Quality.md"
    page.write_text("# Quality\n\n极光质量锚点来自真实 Markdown 页面。\n", encoding="utf-8")
    suite = data / "extensions" / "memory-quality" / "retrieval-eval.json"
    suite.parent.mkdir(parents=True)
    suite.write_text(
        json.dumps(
            {
                "thresholds": {
                    "hit_at_1": 1.0,
                    "hit_at_5": 1.0,
                    "mrr": 1.0,
                    "abstention_accuracy": 1.0,
                    "excluded_leak_rate": 0.0,
                },
                "cases": [
                    {
                        "id": "tune-positive",
                        "split": "tune",
                        "query": "极光质量锚点来自哪里?",
                        "expected_top": page.name,
                    },
                    {
                        "id": "tune-negative",
                        "split": "tune",
                        "query": "海王星幼儿园老师姓名是什么?",
                        "abstained": True,
                    },
                    {
                        "id": "holdout-positive",
                        "split": "holdout",
                        "query": "真实 Markdown 里的极光质量锚点",
                        "expected_top": page.name,
                    },
                    {
                        "id": "holdout-negative",
                        "split": "holdout",
                        "query": "火星早餐店今日菜单是什么?",
                        "abstained": True,
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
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
    checkpoint = data / "CHECKPOINT.json"
    checkpoint.write_text('{"quality_gated": true}\n', encoding="utf-8")

    published = run_runtime(
        "memory_sync.py",
        "publish",
        "--all-durable",
        "--message",
        "publish quality-gated state",
        env=memory_env["env"],
    )

    assert published.returncode == 0, published.stderr
    assert "memory_quality_gates=passed" in published.stdout
    assert "memory_sync=published" in published.stdout
    assert git(data, "status", "--porcelain=v1").stdout == ""
    remote_checkpoint = subprocess.run(
        ["git", "--git-dir", str(remote), "show", "main:CHECKPOINT.json"],
        check=False,
        text=True,
        capture_output=True,
    )
    assert remote_checkpoint.returncode == 0, remote_checkpoint.stderr
    assert json.loads(remote_checkpoint.stdout) == {"quality_gated": True}


@pytest.mark.parametrize(
    ("relative_path", "content"),
    (
        ("captures/prestaged-invalid.md", "# Invalid unstructured capture\n"),
        (
            "wiki/prestaged-secret.md",
            "credential: " + "ghp_" + "abcdefghijklmnopqrstuvwxyz123456\n",
        ),
        ("outside-allowlist.txt", "not an allowlisted durable path\n"),
    ),
)
def test_sync_refuses_every_preexisting_staged_change_without_commit_or_push(
    memory_env: dict[str, Any],
    tmp_path: Path,
    relative_path: str,
    content: str,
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
    initial_head = git(data, "rev-parse", "HEAD").stdout.strip()

    prestaged = data / relative_path
    prestaged.parent.mkdir(parents=True, exist_ok=True)
    prestaged.write_text(content, encoding="utf-8")
    assert git(data, "add", "--", relative_path).returncode == 0
    selected = data / "extensions" / "demo" / "resource.md"
    selected.parent.mkdir(parents=True)
    selected.write_text("# Selected extension\n", encoding="utf-8")

    rejected = run_runtime(
        "memory_sync.py",
        "publish",
        "--path",
        str(selected),
        "--message",
        "must not publish staged content",
        env=memory_env["env"],
    )

    assert rejected.returncode == 2
    assert "pre-existing staged changes" in rejected.stderr
    assert git(data, "rev-parse", "HEAD").stdout.strip() == initial_head
    assert git(data, "diff", "--cached", "--name-only").stdout.strip() == relative_path
    remote_head = subprocess.run(
        ["git", "--git-dir", str(remote), "rev-parse", "main"],
        check=False,
        text=True,
        capture_output=True,
    )
    assert remote_head.returncode == 0
    assert remote_head.stdout.strip() == initial_head
    assert (
        subprocess.run(
            ["git", "--git-dir", str(remote), "cat-file", "-e", f"main:{relative_path}"],
            check=False,
            capture_output=True,
        ).returncode
        != 0
    )
    assert (
        subprocess.run(
            [
                "git",
                "--git-dir",
                str(remote),
                "cat-file",
                "-e",
                "main:extensions/demo/resource.md",
            ],
            check=False,
            capture_output=True,
        ).returncode
        != 0
    )


def test_maintenance_publishes_extension_before_clean_pull(tmp_path: Path) -> None:
    codex = tmp_path / "codex"
    data = codex / "memory-vault"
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


def test_secret_scanner_ignores_local_test_cache(tmp_path: Path) -> None:
    cache = tmp_path / ".pytest_cache" / "v" / "cache"
    cache.mkdir(parents=True)
    cache.joinpath("nodeids").write_text(
        "ghp_" + "abcdefghijklmnopqrstuvwxyz123456" + "\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        ["python3", str(REPO_ROOT / "runtime" / "secret_scan.py"), str(tmp_path)],
        check=False,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0, result.stdout
    assert "secret_scan_findings=0" in result.stdout


def test_handoff_check_requires_clean_fully_pushed_state(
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

    ready = run_runtime("memory_sync.py", "handoff-check", env=memory_env["env"])
    assert ready.returncode == 0, ready.stderr
    payload = json.loads(ready.stdout)
    assert payload["ready"] is True
    assert payload["head"] == payload["remote_head"]
    assert all(payload["checks"].values())

    (data / "unpublished.md").write_text("local only\n", encoding="utf-8")
    blocked = run_runtime("memory_sync.py", "handoff-check", env=memory_env["env"])
    assert blocked.returncode == 1, blocked.stderr
    payload = json.loads(blocked.stdout)
    assert payload["ready"] is False
    assert payload["dirty_count"] == 1
    assert payload["checks"]["worktree_clean"] is False


def test_handoff_check_rejects_unpushed_commit(memory_env: dict[str, Any], tmp_path: Path) -> None:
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
    (data / "CHECKPOINT.json").write_text('{"new": true}\n', encoding="utf-8")
    assert git(data, "add", "CHECKPOINT.json").returncode == 0
    assert git(data, "commit", "-m", "local only checkpoint").returncode == 0

    blocked = run_runtime("memory_sync.py", "handoff-check", env=memory_env["env"])
    assert blocked.returncode == 1, blocked.stderr
    payload = json.loads(blocked.stdout)
    assert payload["ready"] is False
    assert payload["checks"]["worktree_clean"] is True
    assert payload["checks"]["remote_matches"] is False


def test_handoff_check_requires_current_active_compiler(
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
    (memory_env["runtime"] / "device-id").write_text("replacement-device\n", encoding="utf-8")

    blocked = run_runtime("memory_sync.py", "handoff-check", env=memory_env["env"])
    assert blocked.returncode == 2
    assert "not the active compiler" in blocked.stderr


def test_handoff_check_rejects_open_job_and_wrong_branch(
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
    job = memory_env["runtime"] / "tmp" / "memory-compile-job-state.json"
    job.write_text('{"state": "in_progress"}\n', encoding="utf-8")

    open_job = run_runtime("memory_sync.py", "handoff-check", env=memory_env["env"])
    assert open_job.returncode == 1, open_job.stderr
    payload = json.loads(open_job.stdout)
    assert payload["checks"]["compile_job_closed"] is False

    job.write_text('{"state": "complete"}\n', encoding="utf-8")
    assert git(data, "switch", "-c", "not-main").returncode == 0
    wrong_branch = run_runtime("memory_sync.py", "handoff-check", env=memory_env["env"])
    assert wrong_branch.returncode == 1, wrong_branch.stderr
    payload = json.loads(wrong_branch.stdout)
    assert payload["checks"]["branch_matches"] is False
    assert payload["checks"]["compile_job_closed"] is True


def test_query_returns_relevant_page(memory_env: dict[str, Any]) -> None:
    page = memory_env["data"] / "wiki" / "Memory portability.md"
    page.write_text("# Memory portability\n\n跨电脑同步需要私有仓库。\n", encoding="utf-8")
    result = run_runtime("query.py", "跨电脑同步", env=memory_env["env"])
    assert result.returncode == 0, result.stderr
    assert str(page) in result.stdout
