#!/usr/bin/env python3
"""Explicitly transfer the single-writer compiler lease to this computer."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any


def run_git(data_root: Path, arguments: Sequence[str], capture: bool = False) -> str:
    process = subprocess.run(
        ["git", "-C", str(data_root), *arguments],
        check=False,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    if process.returncode:
        raise RuntimeError((process.stderr or process.stdout or "git failed").strip())
    return (process.stdout or "").strip()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    os.replace(temp, path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Transfer the active memory compiler lease.")
    parser.add_argument("--codex-home", type=Path)
    parser.add_argument("--data-root", type=Path)
    parser.add_argument("--branch", default="main")
    parser.add_argument("--reason", required=True)
    parser.add_argument("--confirm", choices=("TAKEOVER",), required=True)
    parser.add_argument("--abandon-open-job", action="store_true")
    args = parser.parse_args()
    codex_home = (
        (args.codex_home or Path(os.environ.get("CODEX_HOME", "~/.codex"))).expanduser().resolve()
    )
    data_root = (args.data_root or codex_home / "memory-vault").expanduser().resolve()
    runtime_root = codex_home / "llm-wiki"
    try:
        if run_git(data_root, ["status", "--porcelain=v1"], capture=True):
            raise RuntimeError("data repository must be clean before failover")
        run_git(data_root, ["pull", "--ff-only", "origin", args.branch])
        job_path = runtime_root / "tmp" / "memory-compile-job-state.json"
        job: dict[str, Any] = {}
        if job_path.is_file():
            value = json.loads(job_path.read_text(encoding="utf-8"))
            job = value if isinstance(value, dict) else {}
        if job.get("state") in {"pending_agent", "in_progress"}:
            if not args.abandon_open_job:
                raise RuntimeError("an open job exists; finish it or pass --abandon-open-job")
            backup = job_path.with_name(
                f"{job_path.stem}.abandoned-{datetime.now().strftime('%Y%m%dT%H%M%S')}.json"
            )
            job_path.rename(backup)

        device_path = runtime_root / "device-id"
        if not device_path.is_file():
            raise RuntimeError("device-id is missing; run bootstrap in reader mode first")
        device_id = device_path.read_text(encoding="utf-8").strip()
        compiler_path = data_root / "compiler.json"
        previous: dict[str, Any] = {}
        if compiler_path.is_file():
            value = json.loads(compiler_path.read_text(encoding="utf-8"))
            previous = value if isinstance(value, dict) else {}
        write_json(
            compiler_path,
            {
                "schema_version": 1,
                "active_compiler_id": device_id,
                "assigned_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "assignment": "explicit-failover",
                "reason": args.reason,
                "previous_compiler_id": previous.get("active_compiler_id"),
            },
        )
        write_json(
            runtime_root / "role.json",
            {"schema_version": 1, "role": "compiler", "device_id": device_id},
        )
        run_git(data_root, ["add", "--", "compiler.json"])
        run_git(data_root, ["commit", "-m", "ops: transfer active memory compiler"])
        run_git(data_root, ["pull", "--rebase", "origin", args.branch])
        run_git(data_root, ["push", "origin", f"HEAD:{args.branch}"])
        print(f"failover=complete active_compiler_id={device_id}")
        return 0
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as error:
        parser.error(str(error))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
