#!/usr/bin/env python3
"""Evidence-oriented installation and runtime checks for Codex Memory 2.0."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from memory_paths import (
    CAPTURES_DIR,
    COMPILER_CONFIG,
    DATA_ROOT,
    DEVICE_ID,
    JOB_STATE,
    LEDGER_DIR,
    ROLE_CONFIG,
    RUNTIME_ROOT,
    WIKI_DIR,
)


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_output(arguments: list[str]) -> str | None:
    process = subprocess.run(
        ["git", "-C", str(DATA_ROOT), *arguments],
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    return process.stdout.strip() if process.returncode == 0 else None


def check(mode: str, require_clean_data: bool) -> dict[str, Any]:
    checks: list[dict[str, str]] = []

    def record(name: str, level: str, detail: str) -> None:
        checks.append({"name": name, "level": level, "detail": detail})

    for name, path in (
        ("data_root", DATA_ROOT),
        ("captures", CAPTURES_DIR),
        ("wiki", WIKI_DIR),
        ("ledger", LEDGER_DIR),
        ("runtime", RUNTIME_ROOT),
    ):
        record(name, "ok" if path.is_dir() else "error", str(path))

    schema = DATA_ROOT / "SCHEMA_VERSION"
    schema_value = schema.read_text(encoding="utf-8").strip() if schema.is_file() else ""
    record("schema_version", "ok" if schema_value == "1" else "error", schema_value or "missing")

    inbox = RUNTIME_ROOT / "inbox"
    expected = CAPTURES_DIR.resolve()
    actual = inbox.resolve() if inbox.exists() else None
    record(
        "compatibility_inbox",
        "ok" if inbox.is_symlink() and actual == expected else "error",
        f"{inbox} -> {actual}",
    )

    scripts = RUNTIME_ROOT / "scripts"
    for filename in (
        "capture_validate.py",
        "compile.py",
        "doctor.py",
        "evaluate.py",
        "health_check.py",
        "index.py",
        "memory_schema.py",
        "memory_paths.py",
        "memory_sync.py",
        "query.py",
        "restic_backup.py",
        "search_index.py",
        "secret_scan.py",
        "run_memory_maintenance.sh",
    ):
        path = scripts / filename
        record(f"runtime_script:{filename}", "ok" if path.is_file() else "error", str(path))

    role = read_json(ROLE_CONFIG) or {}
    configured_role = str(role.get("role", ""))
    record("local_role", "ok" if configured_role == mode else "error", configured_role or "missing")

    compiler = read_json(COMPILER_CONFIG) or {}
    active_id = str(compiler.get("active_compiler_id", ""))
    local_id = DEVICE_ID.read_text(encoding="utf-8").strip() if DEVICE_ID.is_file() else ""
    if mode == "compiler":
        level = "ok" if local_id and local_id == active_id else "error"
    else:
        level = "ok" if local_id and local_id != active_id else "warning"
    record("single_writer", level, f"local={local_id or 'missing'} active={active_id or 'missing'}")

    is_repo = (DATA_ROOT / ".git").is_dir()
    record("data_git_repository", "ok" if is_repo else "error", str(DATA_ROOT / ".git"))
    if is_repo:
        dirty = git_output(["status", "--porcelain=v1"])
        dirty_level = "error" if require_clean_data and dirty else ("warning" if dirty else "ok")
        record("data_git_clean", dirty_level, "dirty" if dirty else "clean")
        remote = git_output(["remote", "get-url", "origin"])
        record("data_git_remote", "ok" if remote else "error", remote or "missing")

    deployment = read_json(RUNTIME_ROOT / "deployment.json") or {}
    deployed_hashes = deployment.get("sha256", {})
    if isinstance(deployed_hashes, dict):
        for filename, expected_hash in deployed_hashes.items():
            path = scripts / str(filename)
            actual_hash = sha256(path) if path.is_file() else "missing"
            record(
                f"deployment_hash:{filename}",
                "ok" if actual_hash == expected_hash else "error",
                actual_hash,
            )
    else:
        record("deployment_manifest", "error", "invalid sha256 map")

    job = read_json(JOB_STATE) or {}
    state = str(job.get("state", "none"))
    record(
        "compile_job",
        "warning" if state in {"pending_agent", "in_progress"} else "ok",
        state,
    )

    counts = {
        level: sum(1 for item in checks if item["level"] == level)
        for level in ("ok", "warning", "error")
    }
    return {"mode": mode, "checks": checks, "counts": counts}


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Codex Memory 2.0 installation and state.")
    parser.add_argument("--mode", choices=("compiler", "reader"), default="compiler")
    parser.add_argument("--require-clean-data", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = check(args.mode, args.require_clean_data)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        for item in report["checks"]:
            print(f"{item['level']} {item['name']}: {item['detail']}")
        print(
            "doctor_summary="
            + " ".join(f"{key}={value}" for key, value in report["counts"].items())
        )
    return 1 if report["counts"]["error"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
