#!/usr/bin/env python3
"""Local hybrid recall for the Codex Memory 2.0 Wiki."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from memory_paths import SEARCH_INDEX, WIKI_DIR
from search_index import MarkdownSearchIndex, SearchResult, result_payload, search_terms

INDEX_PATH = SEARCH_INDEX


def fts_enabled() -> bool:
    """Allow deterministic fallback testing and recovery on unusual Python builds."""
    return os.environ.get("MEMORY_SEARCH_DISABLE_FTS5") != "1"


def query_terms(question: str) -> list[str]:
    """Return mixed-language terms while preserving the legacy public helper."""
    return search_terms(question)


def matching_lines(content: str, terms: list[str]) -> list[str]:
    matches: list[str] = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        lowered = line.casefold()
        if line and any(term and term in lowered for term in terms):
            matches.append(line[:240])
        if len(matches) >= 3:
            break
    return matches


def recall(question: str, limit: int) -> list[tuple[int, Path, list[str]]]:
    """Return the historical tuple shape for callers that import ``recall``."""
    results, _status = search_with_fallback(question, limit=limit)
    return [
        (
            max(1, round(result.score)),
            result.path,
            [chunk.text[:240] for chunk in result.evidence],
        )
        for result in results
    ]


def search_with_fallback(
    question: str,
    *,
    limit: int,
    min_score: float = 16.0,
    include_inactive: bool = False,
    force_rebuild: bool = False,
) -> tuple[list[SearchResult], dict[str, Any]]:
    """Use the persistent index, or scan Markdown in memory if it is unavailable."""
    try:
        with MarkdownSearchIndex(
            WIKI_DIR,
            INDEX_PATH,
            force_rebuild=force_rebuild,
            enable_fts=fts_enabled(),
        ) as index:
            ranked = index.search(
                question,
                limit=limit,
                min_score=min_score,
                include_inactive=include_inactive,
            )
            status = index.status()
        if status.get("unreadable_paths"):
            status["index_state"] = "degraded"
            status["degraded_reason"] = "unreadable_markdown"
        else:
            status["index_state"] = "recovered" if status.get("recovered") else "ready"
        return ranked, status
    except (OSError, sqlite3.DatabaseError) as error:
        try:
            with MarkdownSearchIndex(WIKI_DIR, enable_fts=fts_enabled()) as fallback:
                ranked = fallback.search(
                    question,
                    limit=limit,
                    min_score=min_score,
                    include_inactive=include_inactive,
                )
                status = fallback.status()
            fallback_name = "in-memory-markdown-scan"
        except (OSError, sqlite3.DatabaseError) as fallback_error:
            ranked = []
            status = {
                "schema_version": 1,
                "wiki_dir": str(WIKI_DIR),
                "page_count": None,
                "engine": "unavailable",
                "retrieval_mode": "local-lexical-hybrid",
                "semantic_enabled": False,
                "recovered": False,
                "unreadable_paths": [str(WIKI_DIR)],
                "sync": {"added": 0, "updated": 0, "deleted": 0},
                "fallback_error": type(fallback_error).__name__,
            }
            fallback_name = "unavailable"
        status.update(
            {
                "index_path": str(INDEX_PATH),
                "index_state": "degraded",
                "degraded_reason": type(error).__name__,
                "fallback": fallback_name,
            }
        )
        return ranked, status


def main() -> int:
    parser = argparse.ArgumentParser(description="Recall local Wiki candidate pages.")
    parser.add_argument("question")
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit a stable JSON object with ranked evidence chunks",
    )
    parser.add_argument(
        "--include-inactive",
        action="store_true",
        help="include superseded, expired, and archived pages",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=16.0,
        help="minimum local relevance score (default: 16)",
    )
    parser.add_argument(
        "--rebuild-index",
        action="store_true",
        help="discard and rebuild the derived local SQLite index before recall",
    )
    args = parser.parse_args()
    if not WIKI_DIR.is_dir():
        parser.error(f"wiki not found: {WIKI_DIR}")
    ranked, index_status = search_with_fallback(
        args.question,
        limit=max(0, args.limit),
        min_score=args.min_score,
        include_inactive=args.include_inactive,
        force_rebuild=args.rebuild_index,
    )
    if args.json:
        print(
            json.dumps(
                result_payload(args.question, WIKI_DIR, ranked, index_status),
                ensure_ascii=False,
            )
        )
        return 0

    print(f"wiki_dir={WIKI_DIR}")
    print(f"candidates={len(ranked)}")
    print(
        f"index={index_status['index_path']} engine={index_status['engine']} "
        f"sync={json.dumps(index_status['sync'], sort_keys=True)}"
    )
    if not ranked:
        print("abstained=true")
    for result in ranked:
        print(f"\n[{round(result.score)}] {result.path}")
        print(f"  status={result.status} engine={result.engine}")
        for chunk in result.evidence:
            print(f"  L{chunk.line_start}-L{chunk.line_end} {chunk.text[:240]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
