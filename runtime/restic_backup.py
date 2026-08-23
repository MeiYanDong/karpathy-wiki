#!/usr/bin/env python3
"""Provider-agnostic encrypted backup and restore wrapper for restic."""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import subprocess
from collections.abc import Sequence
from pathlib import Path

from memory_paths import CODEX_HOME, DATA_ROOT, RUNTIME_ROOT


def require_restic() -> str:
    binary = shutil.which("restic")
    if not binary:
        raise RuntimeError("restic is not installed")
    repository = os.environ.get("RESTIC_REPOSITORY", "").strip()
    password_file = os.environ.get("RESTIC_PASSWORD_FILE", "").strip()
    if not repository:
        raise RuntimeError("RESTIC_REPOSITORY is required")
    if not password_file:
        raise RuntimeError("RESTIC_PASSWORD_FILE is required; inline passwords are not supported")
    password_path = Path(password_file).expanduser().resolve(strict=True)
    mode = stat.S_IMODE(password_path.stat().st_mode)
    if mode & 0o077:
        raise RuntimeError(
            f"restic password file must not be group/world accessible: {password_path}"
        )
    return binary


def run(arguments: Sequence[str]) -> int:
    binary = require_restic()
    process = subprocess.run([binary, *arguments], check=False)
    if process.returncode:
        raise RuntimeError(f"restic exited with status {process.returncode}")
    return 0


def safe_restore_target(raw: str) -> Path:
    target = Path(raw).expanduser().resolve()
    forbidden = {
        Path("/").resolve(),
        Path.home().resolve(),
        CODEX_HOME.resolve(),
        DATA_ROOT.resolve(),
    }
    if target in forbidden:
        raise ValueError(f"refusing broad or in-place restore target: {target}")
    target.mkdir(parents=True, exist_ok=True)
    if any(target.iterdir()):
        raise ValueError(f"restore target must be empty: {target}")
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="Encrypted restic backup for Codex memory data.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("check")
    commands.add_parser("snapshots")
    backup = commands.add_parser("backup")
    backup.add_argument("--tag", default="codex-memory-v1")
    restore = commands.add_parser("restore")
    restore.add_argument("--snapshot", default="latest")
    restore.add_argument("--target", required=True)
    args = parser.parse_args()
    try:
        if args.command in {"init", "check", "snapshots"}:
            return run([args.command])
        if args.command == "backup":
            return run(
                [
                    "backup",
                    str(DATA_ROOT),
                    str(RUNTIME_ROOT),
                    "--tag",
                    args.tag,
                    "--exclude",
                    "*.pre-portable-*",
                ]
            )
        target = safe_restore_target(args.target)
        return run(["restore", args.snapshot, "--target", str(target)])
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
