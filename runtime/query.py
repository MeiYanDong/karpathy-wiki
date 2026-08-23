#!/usr/bin/env python3
"""Local lexical recall for the Codex Memory 2.0 Wiki."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from memory_paths import WIKI_DIR


def query_terms(question: str) -> list[str]:
    lowered = question.casefold().strip()
    latin = re.findall(r"[a-z0-9_$.-]{2,}", lowered)
    chinese_runs = re.findall(r"[\u4e00-\u9fff]+", lowered)
    chinese = [
        run[index : index + 2] for run in chinese_runs for index in range(max(0, len(run) - 1))
    ]
    return list(dict.fromkeys([lowered, *latin, *chinese]))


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
    terms = query_terms(question)
    results: list[tuple[int, Path, list[str]]] = []
    for path in sorted(WIKI_DIR.glob("*.md")):
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        title = path.stem.casefold()
        body = content.casefold()
        score = 20 if question.casefold() in body else 0
        for term in terms:
            score += title.count(term) * 8 + min(body.count(term), 6)
        if score:
            results.append((score, path, matching_lines(content, terms)))
    return sorted(results, key=lambda item: (-item[0], item[1].name))[:limit]


def main() -> int:
    parser = argparse.ArgumentParser(description="Recall local Wiki candidate pages.")
    parser.add_argument("question")
    parser.add_argument("--limit", type=int, default=8)
    args = parser.parse_args()
    if not WIKI_DIR.is_dir():
        parser.error(f"wiki not found: {WIKI_DIR}")
    results = recall(args.question, args.limit)
    print(f"wiki_dir={WIKI_DIR}")
    print(f"candidates={len(results)}")
    for score, path, lines in results:
        print(f"\n[{score}] {path}")
        for line in lines:
            print(f"  {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
