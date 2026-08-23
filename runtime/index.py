#!/usr/bin/env python3
"""Inspect, update, or rebuild the disposable local Markdown search index."""

from __future__ import annotations

import argparse
import json
import os
from typing import Any

from memory_paths import INDEX_DIR, SEARCH_INDEX, WIKI_DIR
from search_index import MarkdownSearchIndex


def manage(command: str) -> dict[str, Any]:
    """Synchronize the index and return a machine-readable status snapshot."""
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(INDEX_DIR, 0o700)
    with MarkdownSearchIndex(
        WIKI_DIR,
        SEARCH_INDEX,
        force_rebuild=command == "rebuild",
    ) as index:
        payload = index.status()
    if SEARCH_INDEX.is_file():
        os.chmod(SEARCH_INDEX, 0o600)
        payload["size_bytes"] = SEARCH_INDEX.stat().st_size
        payload["file_mode"] = oct(SEARCH_INDEX.stat().st_mode & 0o777)
    payload["command"] = command
    payload["canonical_source"] = "markdown"
    payload["derived"] = True
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage the local memory search index.")
    parser.add_argument("command", choices=("status", "update", "rebuild"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if not WIKI_DIR.is_dir():
        parser.error(f"wiki not found: {WIKI_DIR}")
    payload = manage(args.command)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    else:
        for key, value in payload.items():
            print(f"{key}={json.dumps(value, ensure_ascii=False, sort_keys=True)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
