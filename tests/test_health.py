from __future__ import annotations

import json
import sys
from datetime import date
from typing import Any

from conftest import REPO_ROOT, run_runtime

sys.path.insert(0, str(REPO_ROOT / "runtime"))

from health_check import analyze


def test_h1_alias_receives_incoming_link(memory_env: dict[str, Any]) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "filename-does-not-match.md").write_text("# Alpha\n", encoding="utf-8")
    (wiki / "Beta.md").write_text("# Beta\n\nSee [[Alpha]].\n", encoding="utf-8")

    result = run_runtime("health_check.py", "--json", env=memory_env["env"])
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout.splitlines()[-1])
    assert report["missing_pages"] == []
    assert "filename-does-not-match.md" not in report["orphans"]
    assert report["orphans"] == ["Beta.md"]
    assert report["mismatched_titles"] == [
        {"filename": "filename-does-not-match.md", "title": "Alpha"}
    ]


def test_missing_link_is_reported_without_creating_page(memory_env: dict[str, Any]) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "Alpha.md").write_text("# Alpha\n\n[[Missing]]\n", encoding="utf-8")
    result = run_runtime("health_check.py", "--dry-run", "--json", env=memory_env["env"])
    report = json.loads(result.stdout.splitlines()[-1])
    assert report["missing_pages"] == [{"referenced_by": ["Alpha.md"], "title": "Missing"}]
    assert not (wiki / "Missing.md").exists()


def wiki_page(
    title: str,
    identifier: str,
    extra: str = "",
    status: str = "active",
) -> str:
    section = "当前有效结论" if status == "active" else "历史记录"
    return f"""---
memory_schema: 1
id: {identifier}
title: {title}
memory_type: semantic
scope: global
status: {status}
stability: drift-prone
importance: high
confidence: confirmed
captured_at: 2026-01-01
source_of_truth: user-confirmed
refresh_after: 2026-01-15
{extra}---
# {title}

## {section}

An explicit lifecycle-scoped statement.
"""


def test_quality_report_keeps_legacy_pages_and_reports_lifecycle_issues() -> None:
    pages = {
        "Legacy.md": "# Legacy\n",
        "Current.md": wiki_page("Current", "preference.current"),
        "Conflict.md": wiki_page("Conflict", "preference.current"),
        "Expired.md": wiki_page(
            "Expired",
            "preference.expired",
            "valid_to: 2026-01-10\n",
        ),
    }

    report = analyze(pages, as_of=date(2026, 2, 1))
    quality = report["quality"]

    assert report["summary"] == "pages=4 missing=0 orphans=4 title_mismatches=0"
    assert quality["structured_page_count"] == 3
    assert quality["legacy_pages"] == ["Legacy.md"]
    assert quality["legacy_warnings"] == [
        {
            "filename": "Legacy.md",
            "code": "legacy_without_frontmatter",
            "severity": "warning",
        }
    ]
    assert quality["temporal_resolution"] == "page-and-section-level-only"
    assert {item["filename"] for item in quality["stale_pages"]} == {
        "Conflict.md",
        "Current.md",
        "Expired.md",
    }
    assert quality["expired_pages"] == [
        {"filename": "Expired.md", "reason": "valid_to", "valid_to": "2026-01-10"}
    ]
    assert {item["code"] for item in quality["conflicts"]} == {"duplicate_id"}


def test_quality_report_validates_supersession_and_source_refresh_metadata() -> None:
    old = wiki_page(
        "Old",
        "preference.old",
        status="superseded",
    )
    new = wiki_page(
        "New",
        "preference.new",
        "supersedes: [preference.old, missing.memory]\n",
    )
    incomplete = wiki_page("Incomplete", "preference.incomplete").replace(
        "source_of_truth: user-confirmed\nrefresh_after: 2026-01-15\n",
        "source_of_truth:\n",
    )

    quality = analyze(
        {"Old.md": old, "New.md": new, "Incomplete.md": incomplete},
        as_of=date(2026, 2, 1),
    )["quality"]

    assert quality["source_issues"] == [
        {"filename": "Incomplete.md", "code": "missing_or_invalid_source_of_truth"}
    ]
    assert {item["code"] for item in quality["refresh_issues"]} == {"missing_refresh_after"}
    assert quality["supersession_issues"] == [
        {
            "filename": "New.md",
            "code": "missing_superseded_id",
            "target_id": "missing.memory",
        }
    ]


def test_quality_report_detects_supersession_cycle() -> None:
    first = wiki_page(
        "First",
        "memory.first",
        "supersedes: [memory.second]\n",
        status="superseded",
    )
    second = wiki_page(
        "Second",
        "memory.second",
        "supersedes: [memory.first]\n",
        status="superseded",
    )

    issues = analyze(
        {"First.md": first, "Second.md": second},
        as_of=date(2026, 2, 1),
    )["quality"]["supersession_issues"]

    assert issues == [
        {
            "code": "supersession_cycle",
            "ids": ["memory.first", "memory.second", "memory.first"],
        }
    ]


def test_health_cli_fails_on_structured_schema_error(memory_env: dict[str, Any]) -> None:
    wiki = memory_env["data"] / "wiki"
    invalid = wiki_page("Invalid", "invalid.memory").replace(
        "## 当前有效结论\n\nAn explicit lifecycle-scoped statement.\n",
        "## Notes\n\nNo lifecycle boundary.\n",
    )
    (wiki / "Invalid.md").write_text(invalid, encoding="utf-8")

    result = run_runtime("health_check.py", "--json", env=memory_env["env"])
    report = json.loads(result.stdout.splitlines()[-1])

    assert result.returncode == 1
    assert report["quality"]["schema_issues"][0]["code"] == "missing_current_section"
