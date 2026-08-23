#!/usr/bin/env python3
"""Prepare and track bounded Codex Memory 2.0 compile jobs.

The utility never calls an LLM API. The Codex automation reads each selected
capture and edits Wiki pages; this script enforces the raw-file state machine
and writes an auditable action ledger.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from memory_paths import (
    ACTION_LOG,
    CAPTURES_DIR,
    CHECKPOINT,
    COMPILER_CONFIG,
    DEVICE_ID,
    FAILED_DIR,
    FAILURE_STATE_DIR,
    JOB_STATE,
    LATEST_MANIFEST,
    LEDGER_DIR,
    LOG_DIR,
    PROCESSED_DIR,
    RETRY_DIR,
    TMP_DIR,
    WIKI_DIR,
    is_within,
)
from memory_schema import parse_document

ACTIVE_JOB_STATES = {"pending_agent", "in_progress"}
ALLOWED_SOURCE_DIRS = (CAPTURES_DIR, RETRY_DIR)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def ensure_dirs() -> None:
    for directory in (
        CAPTURES_DIR,
        PROCESSED_DIR,
        RETRY_DIR,
        FAILED_DIR,
        FAILURE_STATE_DIR,
        WIKI_DIR,
        LEDGER_DIR,
        TMP_DIR,
        LOG_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, path)


def read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def assert_active_compiler() -> str:
    """Fail closed when this machine is not the private repo's active writer."""
    config = read_json(COMPILER_CONFIG)
    if not config:
        raise RuntimeError(f"active compiler is unclaimed; run bootstrap first ({COMPILER_CONFIG})")
    if not DEVICE_ID.is_file():
        raise RuntimeError(f"device id is missing: {DEVICE_ID}")
    local_id = DEVICE_ID.read_text(encoding="utf-8").strip()
    active_id = str(config.get("active_compiler_id", "")).strip()
    if not local_id or local_id != active_id:
        raise RuntimeError(
            "this machine is not the active compiler; use the explicit failover flow"
        )
    return local_id


def count_md(directory: Path, recursive: bool = False) -> int:
    if not directory.exists():
        return 0
    pattern = "**/*.md" if recursive else "*.md"
    return sum(1 for path in directory.glob(pattern) if path.is_file())


def unique_dest(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    for index in range(1, 1000):
        next_candidate = directory / f"{candidate.stem}.{index}{candidate.suffix}"
        if not next_candidate.exists():
            return next_candidate
    raise RuntimeError(f"unable to find unique destination for {candidate}")


def state_path(filename: str) -> Path:
    return FAILURE_STATE_DIR / f"{filename}.json"


def load_failure_state(filename: str) -> dict[str, Any]:
    return read_json(state_path(filename)) or {}


def clear_failure_state(filename: str) -> None:
    path = state_path(filename)
    if path.exists():
        path.unlink()


def append_action(action: dict[str, Any]) -> None:
    ensure_dirs()
    payload = {"at": now_iso(), **action}
    with ACTION_LOG.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")


def selected_files(limit: int, include_retry: bool) -> list[Path]:
    files = sorted(CAPTURES_DIR.glob("*.md"))
    if include_retry:
        files.extend(sorted(RETRY_DIR.glob("*.md")))
    return files[:limit] if limit > 0 else files


def wiki_pages_summary() -> list[dict[str, str]]:
    pages: list[dict[str, str]] = []
    for path in sorted(WIKI_DIR.glob("*.md")):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            title = path.stem
        else:
            title = next(
                (line[2:].strip() for line in lines if line.startswith("# ")),
                path.stem,
            )
        pages.append({"filename": path.name, "title": title})
    return pages


def canonical_string(path: Path) -> str:
    return str(path.expanduser().resolve())


def active_job() -> dict[str, Any] | None:
    state = read_json(JOB_STATE)
    if not state or state.get("state") not in ACTIVE_JOB_STATES:
        return None
    selected = state.get("selected_files", [])
    handled = state.get("handled_files", [])
    if not isinstance(selected, list) or not isinstance(handled, list):
        raise RuntimeError(f"invalid job state: {JOB_STATE}")
    if not selected or len(handled) >= len(selected):
        state["state"] = "complete"
        state["completed_at"] = state.get("completed_at") or now_iso()
        write_json(JOB_STATE, state)
        return None
    return state


def job_summary(state: dict[str, Any]) -> str:
    selected = state.get("selected_files", [])
    handled = state.get("handled_files", [])
    return (
        f"job_id={state.get('job_id')} state={state.get('state')} "
        f"selected={len(selected)} handled={len(handled)} "
        f"manifest={state.get('manifest_path')}"
    )


def require_selected_source(raw: str) -> Path:
    source = Path(raw).expanduser().resolve(strict=True)
    if source.suffix.lower() != ".md" or source.parent not in ALLOWED_SOURCE_DIRS:
        raise ValueError(
            f"source must be a Markdown capture directly under an active capture queue: {source}"
        )
    state = active_job()
    if not state:
        raise RuntimeError("no active compile job; refusing to move an unselected file")
    selected = {canonical_string(Path(item)) for item in state.get("selected_files", [])}
    handled = {canonical_string(Path(item)) for item in state.get("handled_files", [])}
    source_key = canonical_string(source)
    if source_key not in selected or source_key in handled:
        raise ValueError(f"capture is not an unhandled selected file: {source}")
    return source


def validate_targets(decision: str, targets: Iterable[str]) -> list[str]:
    values = list(targets)
    if decision == "skip":
        if values:
            raise ValueError("skip decisions must not name target pages")
        return []
    if not values:
        raise ValueError(f"{decision} decisions require at least one --target-page")
    validated: list[str] = []
    for value in values:
        candidate = Path(value).expanduser()
        if not candidate.is_absolute():
            candidate = WIKI_DIR / candidate
        candidate = candidate.resolve()
        if not is_within(candidate, WIKI_DIR.resolve()) or candidate.suffix != ".md":
            raise ValueError(f"target page must be a Markdown file under {WIKI_DIR}: {value}")
        if not candidate.is_file():
            raise FileNotFoundError(f"target page does not exist after the Wiki edit: {candidate}")
        validated.append(str(candidate))
    return validated


def validate_compilation_output(
    sources: Iterable[Path], decision: str, targets: Iterable[str]
) -> None:
    """Fail closed when structured capture output would create invalid Wiki state."""
    if decision == "skip":
        return
    structured_source = False
    for source in sources:
        document = parse_document(path=source, expected_document_type="capture")
        if not document.has_frontmatter:
            continue
        structured_source = True
        if document.issues:
            codes = ", ".join(issue.code for issue in document.issues)
            raise ValueError(f"structured capture failed validation ({source.name}): {codes}")
    for target in targets:
        path = Path(target)
        document = parse_document(path=path, expected_document_type="wiki")
        if document.has_frontmatter and document.issues:
            codes = ", ".join(issue.code for issue in document.issues)
            raise ValueError(f"structured Wiki target failed validation ({path.name}): {codes}")
        if decision in {"create", "merge"} and structured_source and not document.has_frontmatter:
            raise ValueError(
                "a structured capture create/merge decision requires a structured Wiki target: "
                f"{path.name}"
            )


def move_capture(raw_path: Path, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    destination = unique_dest(directory, raw_path.name)
    shutil.move(str(raw_path), str(destination))
    return destination


def update_job_for_handled(
    source: Path,
    action: str,
    destination: Path,
    *,
    summary: str = "",
    reason: str = "",
    decision: str = "",
    target_pages: list[str] | None = None,
) -> None:
    state = read_json(JOB_STATE)
    if not state or state.get("state") not in ACTIVE_JOB_STATES:
        raise RuntimeError("active job disappeared before state update")
    selected = [canonical_string(Path(item)) for item in state.get("selected_files", [])]
    handled = [canonical_string(Path(item)) for item in state.get("handled_files", [])]
    source_key = canonical_string(source)
    if source_key not in selected or source_key in handled:
        raise RuntimeError(f"selected capture state changed unexpectedly: {source}")
    state.setdefault("handled_files", []).append(source_key)
    state.setdefault("handled_actions", []).append(
        {
            "source": source_key,
            "action": action,
            "dest": str(destination),
            "summary": summary,
            "reason": reason,
            "decision": decision,
            "target_pages": target_pages or [],
            "at": now_iso(),
        }
    )
    state["state"] = (
        "complete"
        if len(state["handled_files"]) >= len(state.get("selected_files", []))
        else "in_progress"
    )
    state["updated_at"] = now_iso()
    if state["state"] == "complete":
        state["completed_at"] = state["updated_at"]
    write_json(JOB_STATE, state)


def status_payload() -> dict[str, Any]:
    state = read_json(JOB_STATE)
    return {
        "captures_dir": str(CAPTURES_DIR),
        "processed_dir": str(PROCESSED_DIR),
        "retry_dir": str(RETRY_DIR),
        "failed_dir": str(FAILED_DIR),
        "wiki_dir": str(WIKI_DIR),
        "action_log": str(ACTION_LOG),
        "pending": count_md(CAPTURES_DIR),
        "processed": count_md(PROCESSED_DIR, recursive=True),
        "retry": count_md(RETRY_DIR),
        "failed": count_md(FAILED_DIR),
        "wiki_pages": count_md(WIKI_DIR),
        "job_state_path": str(JOB_STATE),
        "open_job": state if state and state.get("state") in ACTIVE_JOB_STATES else None,
    }


def command_prepare(args: argparse.Namespace) -> int:
    ensure_dirs()
    compiler_id = assert_active_compiler()
    existing_job = active_job()
    if existing_job:
        print("pending_agent_job=1")
        print(job_summary(existing_job))
        print("next_action=read manifest and finish selected_files")
        return 0

    files = selected_files(args.limit, args.include_retry)
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    payload: dict[str, Any] = {
        "schema_version": 1,
        "job_id": stamp,
        "created_at": now_iso(),
        "compiler_id": compiler_id,
        "mode": "codex-agent",
        "uses_external_llm_api": False,
        "limit": args.limit,
        "include_retry": args.include_retry,
        "selected_count": len(files),
        "selected_files": [canonical_string(path) for path in files],
        "paths": {
            "captures_dir": str(CAPTURES_DIR),
            "processed_dir": str(PROCESSED_DIR),
            "retry_dir": str(RETRY_DIR),
            "failed_dir": str(FAILED_DIR),
            "wiki_dir": str(WIKI_DIR),
            "action_log": str(ACTION_LOG),
        },
        "status": status_payload(),
        "existing_pages": wiki_pages_summary(),
        "agent_instructions": [
            "Do not call third-party LLM/provider APIs.",
            "For each selected capture, decide skip, create, or merge.",
            "Edit target Wiki pages before marking the capture processed.",
            "Structured create/merge targets must pass the controlled Wiki schema.",
            "mark-processed requires --decision, --summary, and target pages for create/merge.",
            "Use isolate for captures which cannot be handled safely.",
        ],
    }
    print(f"selected_count={len(files)}")
    for path in files:
        print(f"selected={path}")
    if args.dry_run:
        print("dry_run=1 manifest=not_written")
    else:
        manifest_path = TMP_DIR / f"codex-compile-manifest-{stamp}.json"
        write_json(manifest_path, payload)
        write_json(LATEST_MANIFEST, payload)
        job = {
            "job_id": stamp,
            "state": "pending_agent" if files else "complete",
            "created_at": payload["created_at"],
            "updated_at": payload["created_at"],
            "manifest_path": str(manifest_path),
            "selected_files": payload["selected_files"],
            "handled_files": [],
            "handled_actions": [],
            "uses_external_llm_api": False,
        }
        if not files:
            job["completed_at"] = payload["created_at"]
        write_json(JOB_STATE, job)
        print(f"manifest={manifest_path}")
        print(f"job_state={JOB_STATE}")
        print(f"agent_required={int(bool(files))}")
    if args.status_json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0


def command_mark_processed(args: argparse.Namespace) -> int:
    ensure_dirs()
    assert_active_compiler()
    sources = [require_selected_source(raw) for raw in args.files]
    targets = validate_targets(args.decision, args.target_page)
    validate_compilation_output(sources, args.decision, targets)
    for source in sources:
        digest = sha256_file(source)
        destination = move_capture(source, PROCESSED_DIR)
        clear_failure_state(source.name)
        clear_failure_state(destination.name)
        append_action(
            {
                "action": "processed",
                "source": str(source),
                "dest": str(destination),
                "source_sha256": digest,
                "decision": args.decision,
                "summary": args.summary,
                "target_pages": targets,
            }
        )
        update_job_for_handled(
            source,
            "processed",
            destination,
            summary=args.summary,
            decision=args.decision,
            target_pages=targets,
        )
        print(f"processed: {source} -> {destination}")
    write_checkpoint()
    return 0


def command_isolate(args: argparse.Namespace) -> int:
    ensure_dirs()
    assert_active_compiler()
    sources = [require_selected_source(raw) for raw in args.files]
    target_dir = RETRY_DIR if args.to == "retry" else FAILED_DIR
    for source in sources:
        digest = sha256_file(source)
        existing_state = load_failure_state(source.name)
        failure_count = int(existing_state.get("failure_count", 0)) + 1
        destination = move_capture(source, target_dir)
        write_json(
            state_path(destination.name),
            {
                "source_filename": source.name,
                "current_path": str(destination),
                "source_sha256": digest,
                "failure_count": failure_count,
                "last_failed_at": now_iso(),
                "reason": args.reason,
                "next_action": (
                    "manual_review" if args.to == "failed" else "retry_with_codex_automation"
                ),
            },
        )
        if destination.name != source.name:
            clear_failure_state(source.name)
        append_action(
            {
                "action": args.to,
                "source": str(source),
                "dest": str(destination),
                "source_sha256": digest,
                "reason": args.reason,
            }
        )
        update_job_for_handled(source, args.to, destination, reason=args.reason)
        print(f"{args.to}: {source} -> {destination}")
    write_checkpoint()
    return 0


def write_checkpoint() -> None:
    status = status_payload()
    payload = {
        "schema_version": 1,
        "updated_at": now_iso(),
        "pending": status["pending"],
        "processed": status["processed"],
        "retry": status["retry"],
        "failed": status["failed"],
        "wiki_pages": status["wiki_pages"],
        "ledger_actions": (
            len(ACTION_LOG.read_text(encoding="utf-8").splitlines()) if ACTION_LOG.is_file() else 0
        ),
    }
    write_json(CHECKPOINT, payload)


def command_status(args: argparse.Namespace) -> int:
    ensure_dirs()
    payload = status_payload()
    if args.status_json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    else:
        for key, value in payload.items():
            print(f"{key}={value}")
    return 0


def command_job_status(args: argparse.Namespace) -> int:
    ensure_dirs()
    state = read_json(JOB_STATE) or {"state": "none", "job_state_path": str(JOB_STATE)}
    if args.status_json:
        print(json.dumps(state, ensure_ascii=False, sort_keys=True))
    else:
        print(
            job_summary(state)
            if state.get("state") in ACTIVE_JOB_STATES
            else f"state={state.get('state')}"
        )
        if state.get("manifest_path"):
            print(f"manifest={state.get('manifest_path')}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Prepare and track Codex Memory 2.0 jobs without external LLM APIs."
    )
    commands = parser.add_subparsers(dest="command")
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--limit", type=int, default=env_int("MEMORY_COMPILE_LIMIT", 10))
    prepare.add_argument("--include-retry", action="store_true")
    prepare.add_argument("--dry-run", action="store_true")
    prepare.add_argument("--status-json", action="store_true")
    prepare.set_defaults(func=command_prepare)

    processed = commands.add_parser("mark-processed")
    processed.add_argument("files", nargs="+")
    processed.add_argument("--decision", choices=("skip", "create", "merge"), required=True)
    processed.add_argument("--summary", required=True)
    processed.add_argument("--target-page", action="append", default=[])
    processed.set_defaults(func=command_mark_processed)

    isolate = commands.add_parser("isolate")
    isolate.add_argument("files", nargs="+")
    isolate.add_argument("--to", choices=("retry", "failed"), required=True)
    isolate.add_argument("--reason", required=True)
    isolate.set_defaults(func=command_isolate)

    status = commands.add_parser("status")
    status.add_argument("--status-json", action="store_true")
    status.set_defaults(func=command_status)

    job_status = commands.add_parser("job-status")
    job_status.add_argument("--status-json", action="store_true")
    job_status.set_defaults(func=command_job_status)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.command is None:
        args = parser.parse_args(["prepare"])
    try:
        return int(args.func(args))
    except (FileNotFoundError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
