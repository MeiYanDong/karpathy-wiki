#!/usr/bin/env python3
"""Safe Git synchronization for the private Codex memory data repository."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from memory_paths import (
    CAPTURES_DIR,
    DATA_ROOT,
    EXTENSIONS_DIR,
    JOB_STATE,
    durable_paths,
    is_within,
)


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


def require_empty_staging_area() -> None:
    """Refuse to publish an index assembled outside this command."""
    staged = run_git(["diff", "--cached", "--name-only"], capture=True).splitlines()
    if staged:
        raise RuntimeError(
            "memory data repository has pre-existing staged changes; "
            "inspect and unstage them before publish"
        )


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


def command_handoff_check(args: argparse.Namespace) -> int:
    """Prove that this compiler's durable state is safe to restore elsewhere."""
    require_repository()
    require_active_compiler()
    run_git(["fetch", "--quiet", "origin", args.branch])
    branch = run_git(["branch", "--show-current"], capture=True)
    head = run_git(["rev-parse", "HEAD"], capture=True)
    remote_head = run_git(["rev-parse", f"origin/{args.branch}"], capture=True)
    dirty = porcelain().splitlines()
    job_state = "none"
    if JOB_STATE.is_file():
        try:
            value = json.loads(JOB_STATE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            value = None
        job_state = str(value.get("state", "none")) if isinstance(value, dict) else "invalid"

    checks = {
        "active_compiler": True,
        "branch_matches": branch == args.branch,
        "compile_job_closed": job_state not in {"pending_agent", "in_progress", "invalid"},
        "remote_matches": head == remote_head,
        "worktree_clean": not dirty,
    }
    payload = {
        "branch": branch,
        "checks": checks,
        "dirty_count": len(dirty),
        "head": head,
        "job_state": job_state,
        "ready": all(checks.values()),
        "remote_head": remote_head,
    }
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0 if payload["ready"] else 1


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


def run_compiler_quality_gates() -> None:
    """Block a full durable publish unless current Markdown health and recall pass."""
    scripts = Path(__file__).resolve().parent
    gates = (
        ("memory-health", "health_check.py", "--dry-run", "--json"),
        (
            "memory-eval-tune",
            "evaluate.py",
            "--require-suite",
            "--require-live-wiki",
            "--split",
            "tune",
            "--json",
        ),
        (
            "memory-eval-holdout",
            "evaluate.py",
            "--require-suite",
            "--require-live-wiki",
            "--split",
            "holdout",
            "--json",
        ),
    )
    for label, filename, *arguments in gates:
        process = subprocess.run(
            [sys.executable, str(scripts / filename), *arguments],
            check=False,
            text=True,
            capture_output=True,
        )
        if process.returncode:
            raise RuntimeError(
                f"compiler quality gate failed: {label}; run {filename} separately for details"
            )
    print("memory_quality_gates=passed")


def changed_top_level_captures(selected_paths: list[Path]) -> list[Path]:
    """Return changed pending captures covered by this publication request."""
    names: set[str] = set()
    for arguments in (
        ["diff", "--name-only", "--", "captures"],
        ["diff", "--cached", "--name-only", "--", "captures"],
        ["ls-files", "--others", "--exclude-standard", "--", "captures"],
    ):
        names.update(line for line in run_git(arguments, capture=True).splitlines() if line)
    captures_root = CAPTURES_DIR.resolve()
    selected = [path.resolve() for path in selected_paths]
    changed: list[Path] = []
    for name in sorted(names):
        candidate = (DATA_ROOT / name).resolve()
        if (
            candidate.is_file()
            and candidate.parent == captures_root
            and candidate.suffix.casefold() == ".md"
            and any(candidate == path or is_within(candidate, path) for path in selected)
        ):
            changed.append(candidate)
    return changed


def validate_changed_captures(paths: list[Path]) -> None:
    """Block new schema debt before Git stages or publishes durable captures."""
    from memory_schema import MemorySchemaError, validate_capture

    for path in changed_top_level_captures(paths):
        try:
            validate_capture(path, strict=True)
        except MemorySchemaError as error:
            raise RuntimeError(
                f"capture validation failed; no memory data was committed: {error}"
            ) from error


def validate_explicit_publish_scope(paths: list[Path]) -> None:
    """Keep multi-writer publication away from compiler-owned state.

    Explicit publication is reserved for one pending capture or extension data.
    Wiki, processed captures, ledger and checkpoint state are one atomic compiler
    product and may only leave the machine through the fully gated durable path.
    """
    captures_root = CAPTURES_DIR.resolve()
    extensions_root = EXTENSIONS_DIR.resolve()
    for path in paths:
        candidate = path.resolve()
        pending_capture = (
            candidate.parent == captures_root
            and candidate.suffix.casefold() == ".md"
            and candidate.is_file()
        )
        extension_data = candidate == extensions_root or is_within(candidate, extensions_root)
        if not pending_capture and not extension_data:
            raise ValueError(
                "compiler-owned durable state requires --all-durable; explicit --path is "
                "limited to one pending capture or extensions"
            )


def command_publish(args: argparse.Namespace) -> int:
    require_repository()
    if args.require_active_compiler or args.all_durable:
        require_active_compiler()
    require_empty_staging_area()
    if args.all_durable:
        paths = [path.resolve() for path in durable_paths() if path.exists()]
    else:
        paths = [validate_path(value) for value in args.path]
        validate_explicit_publish_scope(paths)
    if not paths:
        raise ValueError("publish requires --all-durable or at least one --path")
    validate_changed_captures(paths)
    if args.all_durable:
        run_compiler_quality_gates()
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

    handoff = commands.add_parser(
        "handoff-check",
        help="verify that the active compiler is clean, idle and fully pushed before replacement",
    )
    handoff.add_argument("--branch", default="main")
    handoff.set_defaults(func=command_handoff_check)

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
