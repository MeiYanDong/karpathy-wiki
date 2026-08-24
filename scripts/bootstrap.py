#!/usr/bin/env python3
"""Install a checked-out llm-wiki release into one Codex home."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_SOURCE = REPO_ROOT / "runtime"
RUNTIME_FILES = (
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
    "search_index.py",
    "secret_scan.py",
    "run_memory_maintenance.sh",
)
RETIRED_RUNTIME_FILES = ("restic_backup.py",)
MANAGED_START = "<!-- BEGIN MEMORY 2.0 -->"
MANAGED_END = "<!-- END MEMORY 2.0 -->"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: dict[str, Any], mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    os.chmod(temp, mode)
    os.replace(temp, path)


def tree_manifest(root: Path) -> dict[str, str]:
    manifest: dict[str, str] = {}
    if not root.exists():
        return manifest
    for path in sorted(root.rglob("*")):
        if path.is_file():
            manifest[str(path.relative_to(root))] = sha256(path)
    return manifest


def backup_name(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    candidate = path.with_name(f"{path.name}.pre-portable-{stamp}")
    if candidate.exists() or candidate.is_symlink():
        candidate = path.with_name(f"{path.name}.pre-portable-{stamp}-{uuid.uuid4().hex[:6]}")
    return candidate


def install_symlink(destination: Path, target: Path, replace: bool) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.resolve() == target.resolve():
        return
    if destination.is_symlink() and destination.resolve() == target.resolve():
        return
    if destination.exists() or destination.is_symlink():
        if not replace:
            raise RuntimeError(f"managed path exists; rerun with --replace-managed: {destination}")
        destination.rename(backup_name(destination))
    destination.symlink_to(target, target_is_directory=target.is_dir())


def migrate_inbox(runtime_root: Path, captures: Path, enabled: bool, replace: bool) -> None:
    inbox = runtime_root / "inbox"
    captures.mkdir(parents=True, exist_ok=True)
    if inbox.is_symlink() and inbox.resolve() == captures.resolve():
        return
    if inbox.is_symlink():
        previous_target = inbox.resolve()
        if not replace:
            raise RuntimeError(
                "managed inbox symlink points to a different data root; "
                f"rerun with --replace-managed: {inbox} -> {previous_target}"
            )
        inbox.unlink()
        inbox.symlink_to(captures, target_is_directory=True)
        return
    if inbox.exists() and not inbox.is_dir():
        raise RuntimeError(f"legacy inbox is not a directory: {inbox}")
    if inbox.is_dir():
        if not enabled:
            raise RuntimeError("legacy inbox exists; rerun with --migrate-existing-inbox")
        if not tree_manifest(captures):
            shutil.copytree(inbox, captures, dirs_exist_ok=True)
        source_manifest = tree_manifest(inbox)
        destination_manifest = tree_manifest(captures)
        if any(
            destination_manifest.get(name) != digest for name, digest in source_manifest.items()
        ):
            raise RuntimeError(
                "private captures do not contain an identical copy of every legacy inbox file"
            )
        inbox.rename(backup_name(inbox))
    inbox.symlink_to(captures, target_is_directory=True)


def install_agents_block(codex_home: Path) -> None:
    agents_path = codex_home / "AGENTS.md"
    block = (REPO_ROOT / "templates" / "AGENTS.memory.md").read_text(encoding="utf-8").strip()
    current = agents_path.read_text(encoding="utf-8") if agents_path.exists() else ""
    pattern = re.compile(
        re.escape(MANAGED_START) + r".*?" + re.escape(MANAGED_END),
        flags=re.DOTALL,
    )
    updated = (
        pattern.sub(block, current, count=1)
        if pattern.search(current)
        else f"{current.rstrip()}\n\n{block}\n"
    )
    agents_path.parent.mkdir(parents=True, exist_ok=True)
    agents_path.write_text(updated.lstrip(), encoding="utf-8")


def git_metadata() -> dict[str, Any]:
    head = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    status = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "status", "--porcelain=v1"],
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    return {
        "source_commit": head.stdout.strip() if head.returncode == 0 else None,
        "source_dirty": bool(status.stdout.strip()) if status.returncode == 0 else None,
    }


def copy_runtime(runtime_root: Path) -> dict[str, str]:
    scripts = runtime_root / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    for filename in RETIRED_RUNTIME_FILES:
        retired = scripts / filename
        if retired.is_file() or retired.is_symlink():
            retired.unlink()
        elif retired.exists():
            raise RuntimeError(f"retired runtime path is not a file: {retired}")
    hashes: dict[str, str] = {}
    for filename in RUNTIME_FILES:
        source = RUNTIME_SOURCE / filename
        if not source.is_file():
            raise RuntimeError(f"release is missing runtime file: {source}")
        destination = scripts / filename
        shutil.copy2(source, destination)
        os.chmod(destination, 0o755 if source.suffix in {".py", ".sh"} else 0o644)
        hashes[filename] = sha256(destination)
    write_json(
        runtime_root / "deployment.json",
        {"deployed_at": now_iso(), **git_metadata(), "sha256": hashes},
    )
    return hashes


def ensure_device(runtime_root: Path) -> str:
    path = runtime_root / "device-id"
    if path.is_file():
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return value
    value = str(uuid.uuid4())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value + "\n", encoding="utf-8")
    os.chmod(path, 0o600)
    return value


def claim_role(data_root: Path, runtime_root: Path, role: str) -> None:
    device_id = ensure_device(runtime_root)
    compiler_path = data_root / "compiler.json"
    compiler: dict[str, Any] = {}
    if compiler_path.is_file():
        value = json.loads(compiler_path.read_text(encoding="utf-8"))
        compiler = value if isinstance(value, dict) else {}
    active_id = str(compiler.get("active_compiler_id", ""))
    if role == "compiler":
        if active_id and active_id != device_id:
            raise RuntimeError(
                "another device is active; use scripts/failover.py for an explicit takeover"
            )
        if not active_id:
            write_json(
                compiler_path,
                {
                    "schema_version": 1,
                    "active_compiler_id": device_id,
                    "assigned_at": now_iso(),
                    "assignment": "initial-bootstrap",
                },
            )
    write_json(
        runtime_root / "role.json", {"schema_version": 1, "role": role, "device_id": device_id}
    )


def require_data_repository(data_root: Path) -> None:
    if not (data_root / ".git").is_dir():
        raise RuntimeError(f"clone the private data repository before bootstrap: {data_root}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap Codex Memory 2.0 on this computer.")
    parser.add_argument("--codex-home", type=Path)
    parser.add_argument("--agents-home", type=Path)
    parser.add_argument("--data-root", type=Path)
    parser.add_argument("--mode", choices=("compiler", "reader"), required=True)
    parser.add_argument("--migrate-existing-inbox", action="store_true")
    parser.add_argument("--replace-managed", action="store_true")
    args = parser.parse_args()

    codex_home = (
        (args.codex_home or Path(os.environ.get("CODEX_HOME", "~/.codex"))).expanduser().resolve()
    )
    data_root = (args.data_root or codex_home / "memory-vault").expanduser().resolve()
    native_memories = (codex_home / "memories").resolve()
    if data_root == native_memories:
        raise RuntimeError(
            f"refusing Codex-native memory directory as llm-wiki data root: {native_memories}; "
            f"clone the private vault to {codex_home / 'memory-vault'}"
        )
    runtime_root = codex_home / "llm-wiki"
    require_data_repository(data_root)
    for directory in (data_root / "captures", data_root / "wiki", data_root / "ledger"):
        directory.mkdir(parents=True, exist_ok=True)
    schema = data_root / "SCHEMA_VERSION"
    if not schema.exists():
        schema.write_text("1\n", encoding="utf-8")

    copy_runtime(runtime_root)
    migrate_inbox(
        runtime_root,
        data_root / "captures",
        args.migrate_existing_inbox,
        args.replace_managed,
    )
    claim_role(data_root, runtime_root, args.mode)
    install_agents_block(codex_home)

    agents_home = (args.agents_home or Path("~/.agents")).expanduser().resolve()
    agents_skills = agents_home / "skills"
    codex_skills = codex_home / "skills"
    install_symlink(agents_skills / "llm-wiki", REPO_ROOT, args.replace_managed)
    personal_source = REPO_ROOT / "skills" / "personal-memory"
    install_symlink(agents_skills / "personal-memory", personal_source, args.replace_managed)
    install_symlink(codex_skills / "personal-memory", personal_source, args.replace_managed)
    print(f"bootstrap=complete mode={args.mode} data_root={data_root} runtime_root={runtime_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
