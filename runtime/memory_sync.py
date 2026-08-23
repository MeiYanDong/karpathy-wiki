#!/usr/bin/env python3
"""Safe Git synchronization for the private Codex memory data repository."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from memory_paths import DATA_ROOT, durable_paths, is_within


def run_git(arguments: Sequence[str], *, capture: bool = False) -> str:
    process = subprocess.run(
        ["git", "-C", str(DATA_ROOT), *arguments],
        check=False,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    if process.returncode:
        detail = (process.stderr or process.stdout or "git command failed").strip()
        raise RuntimeError(detail)
    return (process.stdout or "").strip()


def require_repository() -> None:
    if not (DATA_ROOT / ".git").is_dir():
        raise RuntimeError(f"memory data root is not a Git repository: {DATA_ROOT}")


def require_active_compiler() -> None:
    # Import lazily so read-only/secondary status remains available.
    from compile import assert_active_compiler

    assert_active_compiler()


def porcelain() -> str:
    return run_git(["status", "--porcelain=v1"], capture=True)


def validate_path(raw: str) -> Path:
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = DATA_ROOT / candidate
    candidate = candidate.resolve()
    root = DATA_ROOT.resolve()
    if not is_within(candidate, root) or candidate == root:
        raise ValueError(f"sync path must be inside the memory data repository: {raw}")
    allowed = [path.resolve() for path in durable_paths()]
    if not any(candidate == path or is_within(candidate, path) for path in allowed):
        raise ValueError(f"path is outside the durable-memory allowlist: {raw}")
    return candidate


def relative(path: Path) -> str:
    return str(path.relative_to(DATA_ROOT.resolve()))


def command_status(args: argparse.Namespace) -> int:
    require_repository()
    payload = {
        "data_root": str(DATA_ROOT),
        "branch": run_git(["branch", "--show-current"], capture=True),
        "head": run_git(["rev-parse", "HEAD"], capture=True),
        "dirty": bool(porcelain()),
        "remote": run_git(["remote", "get-url", "origin"], capture=True),
    }
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0


def command_pull(args: argparse.Namespace) -> int:
    require_repository()
    if args.require_active_compiler:
        require_active_compiler()
    if porcelain():
        raise RuntimeError("data repository has local changes; publish or inspect them before pull")
    run_git(["pull", "--ff-only", "origin", args.branch])
    print("memory_sync=pulled_ff_only")
    return 0


def run_secret_scan(paths: list[Path]) -> None:
    scanner = Path(__file__).resolve().parent / "secret_scan.py"
    process = subprocess.run(
        [sys.executable, str(scanner), *[str(path) for path in paths]],
        check=False,
    )
    if process.returncode:
        raise RuntimeError("secret scan failed; no memory data was committed")


def command_publish(args: argparse.Namespace) -> int:
    require_repository()
    if args.require_active_compiler:
        require_active_compiler()
    if args.all_durable:
        paths = [path.resolve() for path in durable_paths() if path.exists()]
    else:
        paths = [validate_path(value) for value in args.path]
    if not paths:
        raise ValueError("publish requires --all-durable or at least one --path")
    run_secret_scan(paths)
    run_git(["add", "--", *[relative(path) for path in paths]])
    if not run_git(["diff", "--cached", "--name-only"], capture=True):
        print("memory_sync=no_changes")
        return 0
    run_git(["diff", "--cached", "--check"])
    run_git(["commit", "-m", args.message])
    run_git(["pull", "--rebase", "origin", args.branch])
    run_git(["push", "origin", f"HEAD:{args.branch}"])
    print("memory_sync=published")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Synchronize the private memory data repository.")
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status")
    status.set_defaults(func=command_status)

    pull = commands.add_parser("pull")
    pull.add_argument("--branch", default="main")
    pull.add_argument("--require-active-compiler", action="store_true")
    pull.set_defaults(func=command_pull)

    publish = commands.add_parser("publish")
    publish.add_argument("--branch", default="main")
    publish.add_argument("--path", action="append", default=[])
    publish.add_argument("--all-durable", action="store_true")
    publish.add_argument("--require-active-compiler", action="store_true")
    publish.add_argument("--message", required=True)
    publish.set_defaults(func=command_publish)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return int(args.func(args))
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
