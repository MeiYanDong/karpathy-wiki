#!/usr/bin/env python3
"""Small, high-confidence secret scanner used before memory Git publication."""

from __future__ import annotations

import argparse
import re
from collections.abc import Iterable
from pathlib import Path

BLOCKED_NAMES = {
    ".env",
    "auth.json",
    "credentials.json",
    "id_rsa",
    "id_ed25519",
    "restic-password",
}
BLOCKED_SUFFIXES = {".pem", ".p12", ".pfx", ".key"}
IGNORED_DERIVED_DIRS = {".git", ".mypy_cache", ".pytest_cache", ".ruff_cache", "__pycache__"}
PATTERNS = {
    "private-key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "github-token": re.compile(r"\b(?:ghp|github_pat)_[A-Za-z0-9_]{20,}\b"),
    "openai-key": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b"),
    "aws-access-key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
}


def files_under(paths: Iterable[Path]) -> Iterable[Path]:
    for path in paths:
        if path.is_dir():
            for candidate in path.rglob("*"):
                if candidate.is_file() and not (set(candidate.parts) & IGNORED_DERIVED_DIRS):
                    yield candidate
        elif path.is_file():
            yield path


def findings(paths: Iterable[Path]) -> list[tuple[Path, int, str]]:
    results: list[tuple[Path, int, str]] = []
    for path in files_under(paths):
        if path.name in BLOCKED_NAMES or path.suffix.lower() in BLOCKED_SUFFIXES:
            results.append((path, 0, "blocked-filename"))
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for line_number, line in enumerate(text.splitlines(), start=1):
            for rule, pattern in PATTERNS.items():
                if pattern.search(line):
                    results.append((path, line_number, rule))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Scan paths for high-confidence secrets.")
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args()
    detected = findings(path.expanduser().resolve() for path in args.paths)
    for path, line, rule in detected:
        location = f"{path}:{line}" if line else str(path)
        print(f"secret_scan_finding={location} rule={rule}")
    print(f"secret_scan_findings={len(detected)}")
    return 1 if detected else 0


if __name__ == "__main__":
    raise SystemExit(main())
