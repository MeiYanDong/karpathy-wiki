#!/usr/bin/env python3
"""Read-only graph integrity check for the Codex Memory 2.0 Wiki."""

from __future__ import annotations

import argparse
import json
import re
from datetime import date
from itertools import combinations
from typing import Any

from memory_paths import WIKI_DIR
from memory_schema import ParsedMarkdown, metadata_date, parse_markdown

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


def _metadata_list(value: Any) -> list[str]:
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if isinstance(value, list):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    return []


def _validity_windows_overlap(left: dict[str, Any], right: dict[str, Any]) -> bool:
    left_start = metadata_date(left.get("valid_from")) or date.min
    left_end = metadata_date(left.get("valid_to")) or date.max
    right_start = metadata_date(right.get("valid_from")) or date.min
    right_end = metadata_date(right.get("valid_to")) or date.max
    return max(left_start, right_start) <= min(left_end, right_end)


def _supersession_cycles(edges: dict[str, list[str]]) -> list[list[str]]:
    """Return each directed supersession cycle once, in a stable form."""
    found: set[tuple[str, ...]] = set()

    def canonical_cycle(values: list[str]) -> tuple[str, ...]:
        cycle = values[:-1]
        rotations = [tuple(cycle[index:] + cycle[:index]) for index in range(len(cycle))]
        return min(rotations)

    def visit(node: str, path: list[str]) -> None:
        if node in path:
            start = path.index(node)
            found.add(canonical_cycle([*path[start:], node]))
            return
        for target in edges.get(node, []):
            visit(target, [*path, node])

    for node in sorted(edges):
        visit(node, [])
    return [[*cycle, cycle[0]] for cycle in sorted(found)]


def analyze_quality(
    pages: dict[str, str], titles: dict[str, str], as_of: date | None = None
) -> dict[str, Any]:
    """Analyze lifecycle quality without changing any Markdown file."""
    current_date = as_of or date.today()
    parsed: dict[str, ParsedMarkdown] = {
        filename: parse_markdown(content, expected_document_type="wiki")
        for filename, content in pages.items()
    }
    legacy_pages = sorted(
        filename for filename, document in parsed.items() if not document.has_frontmatter
    )
    structured_pages = sorted(
        filename for filename, document in parsed.items() if document.has_frontmatter
    )
    schema_issues: list[dict[str, Any]] = []
    source_issues: list[dict[str, Any]] = []
    refresh_issues: list[dict[str, Any]] = []
    stale_pages: list[dict[str, Any]] = []
    expired_pages: list[dict[str, Any]] = []

    for filename in structured_pages:
        document = parsed[filename]
        for issue in document.issues:
            schema_issues.append({"filename": filename, **issue.to_dict()})
        metadata = document.metadata
        metadata_title = metadata.get("title")
        if isinstance(metadata_title, str) and metadata_title.strip() != titles[filename]:
            schema_issues.append(
                {
                    "filename": filename,
                    "code": "frontmatter_title_mismatch",
                    "field": "title",
                    "message": "frontmatter title does not match the first H1",
                    "severity": "error",
                }
            )
        if not _metadata_list(metadata.get("source_of_truth")):
            source_issues.append(
                {
                    "filename": filename,
                    "code": "missing_or_invalid_source_of_truth",
                }
            )
        status = metadata.get("status")
        valid_to = metadata_date(metadata.get("valid_to"))
        if status == "expired" or (valid_to is not None and valid_to < current_date):
            reason = "status" if status == "expired" else "valid_to"
            expired_pages.append(
                {
                    "filename": filename,
                    "reason": reason,
                    "valid_to": metadata.get("valid_to"),
                }
            )
        refresh_after = metadata_date(metadata.get("refresh_after"))
        if status == "active" and refresh_after is not None and refresh_after < current_date:
            stale_pages.append(
                {
                    "filename": filename,
                    "refresh_after": metadata.get("refresh_after"),
                }
            )
        if (
            status == "active"
            and metadata.get("stability") == "drift-prone"
            and refresh_after is None
        ):
            refresh_issues.append(
                {
                    "filename": filename,
                    "code": "missing_refresh_after",
                }
            )

    id_to_files: dict[str, list[str]] = {}
    for filename in structured_pages:
        identifier = parsed[filename].metadata.get("id")
        if isinstance(identifier, str) and identifier.strip():
            id_to_files.setdefault(identifier, []).append(filename)

    conflicts: list[dict[str, Any]] = []
    for identifier, filenames in sorted(id_to_files.items()):
        if len(filenames) > 1:
            conflicts.append(
                {
                    "code": "duplicate_id",
                    "id": identifier,
                    "filenames": sorted(filenames),
                }
            )

    active_by_key: dict[tuple[str, tuple[str, ...]], list[str]] = {}
    for filename in structured_pages:
        metadata = parsed[filename].metadata
        title = metadata.get("title")
        scope = tuple(sorted(_metadata_list(metadata.get("scope"))))
        if metadata.get("status") == "active" and isinstance(title, str) and title.strip():
            active_by_key.setdefault((title.strip().casefold(), scope), []).append(filename)
    for key, filenames in sorted(active_by_key.items()):
        for left, right in combinations(sorted(filenames), 2):
            if _validity_windows_overlap(parsed[left].metadata, parsed[right].metadata):
                conflicts.append(
                    {
                        "code": "overlapping_active_title_scope",
                        "title": parsed[left].metadata.get("title"),
                        "scope": list(key[1]),
                        "filenames": [left, right],
                    }
                )

    supersession_issues: list[dict[str, Any]] = []
    incoming_supersession: dict[str, list[str]] = {}
    edges: dict[str, list[str]] = {}
    unique_ids = {
        identifier: filenames[0]
        for identifier, filenames in id_to_files.items()
        if len(filenames) == 1
    }
    for filename in structured_pages:
        metadata = parsed[filename].metadata
        identifier = metadata.get("id")
        if not isinstance(identifier, str) or identifier not in unique_ids:
            continue
        references = _metadata_list(metadata.get("supersedes"))
        edges[identifier] = []
        for target in references:
            target_filename = unique_ids.get(target)
            if target_filename is None:
                supersession_issues.append(
                    {
                        "filename": filename,
                        "code": "missing_superseded_id",
                        "target_id": target,
                    }
                )
                continue
            edges[identifier].append(target)
            incoming_supersession.setdefault(target, []).append(identifier)
            if parsed[target_filename].metadata.get("status") == "active":
                supersession_issues.append(
                    {
                        "filename": target_filename,
                        "code": "superseded_target_still_active",
                        "replacement_id": identifier,
                    }
                )
    for identifier, filename in sorted(unique_ids.items()):
        if (
            parsed[filename].metadata.get("status") == "superseded"
            and identifier not in incoming_supersession
        ):
            supersession_issues.append(
                {
                    "filename": filename,
                    "code": "superseded_without_replacement",
                }
            )
    for cycle in _supersession_cycles(edges):
        supersession_issues.append(
            {
                "code": "supersession_cycle",
                "ids": cycle,
            }
        )

    structured_count = len(structured_pages)
    page_count = len(pages)
    return {
        "as_of": current_date.isoformat(),
        "temporal_resolution": "page-and-section-level-only",
        "structured_page_count": structured_count,
        "legacy_page_count": len(legacy_pages),
        "metadata_coverage_percent": (
            round(100 * structured_count / page_count, 1) if page_count else 100.0
        ),
        "legacy_pages": legacy_pages,
        "legacy_warnings": [
            {
                "filename": filename,
                "code": "legacy_without_frontmatter",
                "severity": "warning",
            }
            for filename in legacy_pages
        ],
        "schema_issues": schema_issues,
        "stale_pages": stale_pages,
        "expired_pages": expired_pages,
        "supersession_issues": supersession_issues,
        "conflicts": conflicts,
        "source_issues": source_issues,
        "refresh_issues": refresh_issues,
        "summary": (
            f"structured={structured_count} legacy={len(legacy_pages)} "
            f"schema_issues={len(schema_issues)} stale={len(stale_pages)} "
            f"expired={len(expired_pages)} supersession_issues={len(supersession_issues)} "
            f"conflicts={len(conflicts)} source_issues={len(source_issues)} "
            f"refresh_issues={len(refresh_issues)}"
        ),
    }


def analyze(pages: dict[str, str], as_of: date | None = None) -> dict[str, Any]:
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
    report = {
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
    report["quality"] = analyze_quality(pages, titles, as_of=as_of)
    return report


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
    print(report["quality"]["summary"])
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
    quality = report["quality"]
    for key, label in (
        ("schema_issues", "元数据结构问题"),
        ("stale_pages", "待刷新页面"),
        ("expired_pages", "已过期页面"),
        ("supersession_issues", "替代链问题"),
        ("conflicts", "记忆冲突"),
        ("source_issues", "来源问题"),
        ("refresh_issues", "刷新策略问题"),
    ):
        items = quality[key]
        if items:
            print(f"\n{label} ({len(items)} 个)")
            for item in items[:50]:
                print(f"  · {item}")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    blocking_quality_issues = sum(
        len(quality[key])
        for key in (
            "schema_issues",
            "supersession_issues",
            "conflicts",
            "source_issues",
            "refresh_issues",
        )
    )
    return 1 if blocking_quality_issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
