from __future__ import annotations

import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "runtime"))

from memory_schema import (
    MemorySchemaError,
    parse_document,
    validate_capture,
)

VALID_CAPTURE = """---
memory_schema: 1
id: memory.portability
title: Memory portability
memory_type: semantic
scope: [global, memory]
status: active
stability: stable
importance: high
confidence: confirmed
source_of_truth:
  - /Users/example/project/docs/decision.md
captured_at: 2026-08-24T09:30:00+08:00
valid_to: null
refresh_after: null
decision_use: Route future computer migrations through the private memory repository.
tags: [memory, portability]
---
# Memory portability

## 决策

Keep durable Markdown in the private repository.
"""


def test_parse_document_accepts_controlled_capture_frontmatter() -> None:
    document = parse_document(text=VALID_CAPTURE, expected_document_type="capture")

    assert document.has_frontmatter is True
    assert document.issues == ()
    assert document.metadata["id"] == "memory.portability"
    assert document.metadata["scope"] == ["global", "memory"]
    assert document.metadata["source_of_truth"] == ["/Users/example/project/docs/decision.md"]
    assert document.metadata["confidence"] == "confirmed"
    assert document.body.startswith("# Memory portability")


def test_parse_document_keeps_legacy_markdown_backward_compatible() -> None:
    text = "# Historical page\n\nNo frontmatter yet.\n"

    document = parse_document(text=text, expected_document_type="wiki")

    assert document.has_frontmatter is False
    assert document.metadata == {}
    assert document.body == text
    assert document.issues == ()


def test_structured_wiki_requires_nonempty_status_section() -> None:
    wiki = VALID_CAPTURE.replace(
        "decision_use: Route future computer migrations through the private memory repository.\n",
        "",
    )
    missing = parse_document(text=wiki, expected_document_type="wiki")
    assert "missing_current_section" in {issue.code for issue in missing.issues}

    valid = parse_document(
        text=wiki + "\n## 当前有效结论\n\nMarkdown remains canonical.\n",
        expected_document_type="wiki",
    )
    assert valid.issues == ()

    inactive = wiki.replace("status: active", "status: expired")
    missing_history = parse_document(text=inactive, expected_document_type="wiki")
    assert "missing_history_section" in {issue.code for issue in missing_history.issues}

    valid_history = parse_document(
        text=inactive + "\n## 历史记录\n\nRetained only for provenance.\n",
        expected_document_type="wiki",
    )
    assert valid_history.issues == ()


def test_controlled_frontmatter_rejects_unknown_and_nested_fields() -> None:
    text = VALID_CAPTURE.replace(
        "tags: [memory, portability]",
        "tags: [memory, portability]\nextra_field: surprise\ncontext:\n  project: hidden",
    )

    document = parse_document(text=text, expected_document_type="capture")
    codes = {issue.code for issue in document.issues}

    assert "unknown_field" in codes
    assert "nested_frontmatter" in codes


def test_validate_capture_requires_structured_frontmatter(tmp_path: Path) -> None:
    capture = tmp_path / "capture.md"
    capture.write_text("# Capture\n\nOnly prose.\n", encoding="utf-8")

    issues = validate_capture(capture, strict=False)
    assert [issue.code for issue in issues] == ["missing_frontmatter"]

    with pytest.raises(MemorySchemaError) as caught:
        validate_capture(capture, strict=True)
    assert caught.value.issues[0].code == "missing_frontmatter"
    assert str(capture) in str(caught.value)


def test_validate_capture_reports_invalid_temporal_window(tmp_path: Path) -> None:
    capture = tmp_path / "capture.md"
    capture.write_text(
        VALID_CAPTURE.replace(
            "captured_at: 2026-08-24T09:30:00+08:00",
            "captured_at: 2026-08-24T09:30:00+08:00\nvalid_from: 2026-09-01\nvalid_to: 2026-08-01",
        ),
        encoding="utf-8",
    )

    issues = validate_capture(capture, strict=False)
    assert "invalid_validity_window" in {issue.code for issue in issues}


def test_drift_prone_capture_requires_valid_refresh_after(tmp_path: Path) -> None:
    capture = tmp_path / "capture.md"
    missing_refresh = VALID_CAPTURE.replace("stability: stable", "stability: drift-prone")
    capture.write_text(missing_refresh, encoding="utf-8")

    issues = validate_capture(capture, strict=False)
    assert "missing_refresh_after" in {issue.code for issue in issues}

    capture.write_text(
        missing_refresh.replace("refresh_after: null", "refresh_after: 2026-09-24"),
        encoding="utf-8",
    )
    assert validate_capture(capture, strict=False) == ()


def test_capture_requires_nonempty_decision_or_pitfall_section(tmp_path: Path) -> None:
    capture = tmp_path / "capture.md"
    missing_body = VALID_CAPTURE.replace(
        "## 决策\n\nKeep durable Markdown in the private repository.\n",
        "Only a session transcript.\n",
    )
    capture.write_text(missing_body, encoding="utf-8")
    assert "missing_capture_content" in {
        issue.code for issue in validate_capture(capture, strict=False)
    }

    empty_section = missing_body.replace(
        "Only a session transcript.\n",
        "## 踩坑经验\n\n### 现象\n",
    )
    capture.write_text(empty_section, encoding="utf-8")
    assert "missing_capture_content" in {
        issue.code for issue in validate_capture(capture, strict=False)
    }


def test_parse_document_requires_exactly_one_input(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="exactly one"):
        parse_document()
    with pytest.raises(ValueError, match="exactly one"):
        parse_document(path=tmp_path / "x.md", text="# X")
