#!/usr/bin/env python3
"""Read-only graph integrity check for the Codex Memory 2.0 Wiki."""

from __future__ import annotations

import argparse
import json
import re
from typing import Any

from memory_paths import WIKI_DIR

LINK_RE = re.compile(r"\[\[([^\]]+)\]\]")


def load_pages() -> dict[str, str]:
    pages: dict[str, str] = {}
    for path in sorted(WIKI_DIR.glob("*.md")):
        pages[path.name] = path.read_text(encoding="utf-8")
    return pages


def normalize_link_target(target: str) -> str:
    value = target.split("|", 1)[0].split("#", 1)[0].strip()
    return value[:-3] if value.endswith(".md") else value


def extract_links(content: str) -> set[str]:
    return {
        normalized for raw in LINK_RE.findall(content) if (normalized := normalize_link_target(raw))
    }


def page_title(filename: str, content: str) -> str:
    for line in content.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return filename.removesuffix(".md")


def analyze(pages: dict[str, str]) -> dict[str, Any]:
    titles = {filename: page_title(filename, content) for filename, content in pages.items()}
    aliases: dict[str, str] = {}
    for filename, title in titles.items():
        aliases[filename.removesuffix(".md")] = filename
        aliases[title] = filename

    incoming: dict[str, list[str]] = {filename: [] for filename in pages}
    missing: dict[str, list[str]] = {}
    outgoing: dict[str, list[str]] = {}
    for filename, content in pages.items():
        links = sorted(extract_links(content))
        outgoing[filename] = links
        for target in links:
            target_file = aliases.get(target)
            if target_file:
                incoming[target_file].append(filename)
            else:
                missing.setdefault(target, []).append(filename)

    mismatched_titles = [
        {"filename": filename, "title": title}
        for filename, title in sorted(titles.items())
        if filename.removesuffix(".md") != title
    ]
    orphans = sorted(filename for filename, sources in incoming.items() if not sources)
    return {
        "wiki_dir": str(WIKI_DIR),
        "page_count": len(pages),
        "missing_pages": [
            {"title": title, "referenced_by": sorted(set(sources))}
            for title, sources in sorted(missing.items())
        ],
        "orphans": orphans,
        "mismatched_titles": mismatched_titles,
        "outgoing_links": outgoing,
        "summary": (
            f"pages={len(pages)} missing={len(missing)} orphans={len(orphans)} "
            f"title_mismatches={len(mismatched_titles)}"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Codex Memory Wiki health check.")
    parser.add_argument(
        "--dry-run", action="store_true", help="Compatibility flag; always read-only."
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    pages = load_pages()
    report = analyze(pages)
    print(f"扫描 wiki/ (共 {report['page_count']} 个页面)")
    print(report["summary"])
    for key, label in (
        ("missing_pages", "缺失页面"),
        ("orphans", "孤立页面"),
        ("mismatched_titles", "文件名与 H1 不一致"),
    ):
        items = report[key]
        if items:
            print(f"\n{label} ({len(items)} 个)")
            for item in items[:50]:
                print(f"  · {item}")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
