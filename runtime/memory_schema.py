#!/usr/bin/env python3
"""Controlled Markdown frontmatter schema for durable memory documents.

The runtime intentionally has no mandatory YAML dependency.  This module accepts
the small, auditable YAML subset needed by Memory 2.0: top-level scalar fields
and lists of scalar strings.  It never evaluates YAML tags, anchors, nested
objects, or arbitrary Python objects.

Markdown without frontmatter remains valid legacy input.  Once a document opts
into frontmatter, the selected capture/wiki contract is validated strictly so a
misspelled field cannot silently disappear from retrieval or lifecycle checks.
"""

from __future__ import annotations

import ast
import csv
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from io import StringIO
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

DOCUMENT_TYPES = frozenset({"capture", "wiki"})
MEMORY_TYPES = frozenset({"semantic", "episodic", "procedural"})
STATUSES = frozenset({"active", "superseded", "expired"})
IMPORTANCE_LEVELS = frozenset({"low", "medium", "high", "critical"})
STABILITY_LEVELS = frozenset({"stable", "drift-prone"})
CONFIDENCE_LEVELS = frozenset({"confirmed", "inferred"})

COMMON_FIELDS = frozenset(
    {
        "memory_schema",
        "id",
        "title",
        "memory_type",
        "scope",
        "status",
        "stability",
        "importance",
        "confidence",
        "captured_at",
        "valid_from",
        "valid_to",
        "refresh_after",
        "source_of_truth",
        "decision_use",
        "supersedes",
        "tags",
    }
)
CAPTURE_FIELDS = COMMON_FIELDS
WIKI_FIELDS = COMMON_FIELDS

COMMON_REQUIRED = frozenset(
    {
        "memory_schema",
        "id",
        "title",
        "memory_type",
        "scope",
        "status",
        "stability",
        "importance",
        "confidence",
        "captured_at",
        "source_of_truth",
    }
)
CAPTURE_REQUIRED = COMMON_REQUIRED | frozenset({"decision_use"})
WIKI_REQUIRED = COMMON_REQUIRED

FIELD_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
ID_RE = re.compile(r"^\S(?:.*\S)?$")
INTEGER_RE = re.compile(r"^[+-]?\d+$")
FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\d*\.\d+)$")
H2_RE = re.compile(r"^##[ \t]+(.+?)[ \t]*$")


@dataclass(frozen=True)
class SchemaIssue:
    """One actionable parse or schema validation issue."""

    code: str
    message: str
    severity: str = "error"
    field: str | None = None
    line: int | None = None

    def to_dict(self) -> dict[str, Any]:
        value: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "severity": self.severity,
        }
        if self.field is not None:
            value["field"] = self.field
        if self.line is not None:
            value["line"] = self.line
        return value


@dataclass(frozen=True)
class ParsedMarkdown:
    """Parsed Markdown body, metadata, and non-throwing validation results."""

    metadata: dict[str, Any]
    body: str
    has_frontmatter: bool
    issues: tuple[SchemaIssue, ...]


class MemorySchemaError(ValueError):
    """Raised when strict validation rejects a structured memory document."""

    def __init__(self, label: str, issues: Sequence[SchemaIssue]) -> None:
        self.label = label
        self.issues = tuple(issues)
        details = "; ".join(
            f"{issue.code}{f'[{issue.field}]' if issue.field else ''}: {issue.message}"
            for issue in self.issues
        )
        super().__init__(f"invalid memory document {label}: {details}")


def _parse_quoted(value: str) -> tuple[Any, str | None]:
    try:
        parsed = ast.literal_eval(value)
    except (SyntaxError, ValueError):
        return value, "invalid quoted scalar"
    if not isinstance(parsed, str):
        return value, "quoted frontmatter values must be strings"
    return parsed, None


def _parse_inline_list(value: str) -> tuple[list[Any], str | None]:
    if not value.endswith("]"):
        return [], "unterminated inline list"
    inner = value[1:-1].strip()
    if not inner:
        return [], None
    try:
        row = next(csv.reader(StringIO(inner), skipinitialspace=True))
    except (csv.Error, StopIteration):
        return [], "invalid inline list"
    parsed: list[Any] = []
    for item in row:
        scalar, error = _parse_scalar(item.strip())
        if error:
            return [], error
        parsed.append(scalar)
    return parsed, None


def _parse_scalar(value: str) -> tuple[Any, str | None]:
    if not value:
        return "", None
    if value.startswith("["):
        return _parse_inline_list(value)
    if value.startswith(("{", "!!", "&", "*")):
        return value, "nested mappings, YAML tags, anchors, and aliases are not supported"
    if value[0] in {"'", '"'}:
        if value[-1:] != value[0]:
            return value, "unterminated quoted scalar"
        return _parse_quoted(value)
    lowered = value.lower()
    if lowered in {"true", "false"}:
        return lowered == "true", None
    if lowered in {"null", "~"}:
        return None, None
    if INTEGER_RE.fullmatch(value):
        return int(value), None
    if FLOAT_RE.fullmatch(value):
        return float(value), None
    return value, None


def _parse_frontmatter_lines(lines: Sequence[str]) -> tuple[dict[str, Any], list[SchemaIssue]]:
    metadata: dict[str, Any] = {}
    issues: list[SchemaIssue] = []
    list_key: str | None = None

    for offset, raw_line in enumerate(lines, start=2):
        line = raw_line.rstrip("\r\n")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        stripped = line.strip()
        if stripped.startswith("- "):
            if list_key is None:
                issues.append(
                    SchemaIssue(
                        "orphan_list_item",
                        "list item has no preceding field",
                        line=offset,
                    )
                )
                continue
            item, error = _parse_scalar(stripped[2:].strip())
            if error:
                issues.append(SchemaIssue("invalid_scalar", error, field=list_key, line=offset))
                continue
            if isinstance(item, (dict, list)) or item is None:
                issues.append(
                    SchemaIssue(
                        "invalid_list_item",
                        "frontmatter lists may only contain scalar strings",
                        field=list_key,
                        line=offset,
                    )
                )
                continue
            current = metadata[list_key]
            if isinstance(current, list):
                current.append(str(item))
            continue
        if line[:1].isspace():
            issues.append(
                SchemaIssue(
                    "nested_frontmatter",
                    "nested mappings are not supported",
                    line=offset,
                )
            )
            list_key = None
            continue
        list_key = None
        if ":" not in line:
            issues.append(
                SchemaIssue(
                    "invalid_frontmatter_line",
                    "expected a top-level 'field: value' pair",
                    line=offset,
                )
            )
            continue
        key, raw_value = line.split(":", 1)
        key = key.strip()
        if not FIELD_NAME_RE.fullmatch(key):
            issues.append(
                SchemaIssue(
                    "invalid_field_name",
                    "field names must use lowercase snake_case",
                    field=key or None,
                    line=offset,
                )
            )
            continue
        if key in metadata:
            issues.append(
                SchemaIssue(
                    "duplicate_field",
                    "field is declared more than once",
                    field=key,
                    line=offset,
                )
            )
            continue
        raw_value = raw_value.strip()
        if not raw_value:
            metadata[key] = []
            list_key = key
            continue
        value, error = _parse_scalar(raw_value)
        if error:
            issues.append(SchemaIssue("invalid_scalar", error, field=key, line=offset))
            continue
        metadata[key] = value
    return metadata, issues


def _as_nonempty_strings(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    return (
        bool(value)
        and isinstance(value, list)
        and all(isinstance(item, str) and bool(item.strip()) for item in value)
    )


def metadata_date(value: Any) -> date | None:
    """Convert a controlled date/datetime scalar to a calendar date."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _validate_required(metadata: dict[str, Any], required: frozenset[str]) -> list[SchemaIssue]:
    issues: list[SchemaIssue] = []
    for field in sorted(required):
        if field not in metadata:
            issues.append(
                SchemaIssue("missing_required_field", "required field is missing", field=field)
            )
        elif metadata[field] is None or metadata[field] == "" or metadata[field] == []:
            issues.append(
                SchemaIssue(
                    "empty_required_field",
                    "required field must not be null or empty",
                    field=field,
                )
            )
    return issues


def validate_metadata(
    metadata: dict[str, Any], expected_document_type: str | None = None
) -> tuple[SchemaIssue, ...]:
    """Validate metadata against the controlled capture/wiki schema."""
    issues: list[SchemaIssue] = []
    if expected_document_type not in {None, *DOCUMENT_TYPES}:
        raise ValueError(f"unsupported document type: {expected_document_type}")
    if expected_document_type == "capture":
        allowed = CAPTURE_FIELDS
        required = CAPTURE_REQUIRED
    elif expected_document_type == "wiki":
        allowed = WIKI_FIELDS
        required = WIKI_REQUIRED
    else:
        allowed = COMMON_FIELDS | CAPTURE_FIELDS | WIKI_FIELDS
        required = COMMON_REQUIRED

    issues.extend(_validate_required(metadata, required))
    for field in sorted(metadata.keys() - allowed):
        issues.append(
            SchemaIssue(
                "unknown_field",
                "field is not part of the controlled schema",
                field=field,
            )
        )

    if metadata.get("memory_schema") != SCHEMA_VERSION:
        issues.append(
            SchemaIssue(
                "unsupported_schema_version",
                f"expected memory_schema={SCHEMA_VERSION}",
                field="memory_schema",
            )
        )
    identifier = metadata.get("id")
    if identifier is not None and (
        not isinstance(identifier, str)
        or len(identifier) > 160
        or ID_RE.fullmatch(identifier) is None
    ):
        issues.append(
            SchemaIssue(
                "invalid_id",
                "id must be a non-empty, whitespace-trimmed string up to 160 characters",
                field="id",
            )
        )

    enums = {
        "memory_type": MEMORY_TYPES,
        "status": STATUSES,
        "importance": IMPORTANCE_LEVELS,
        "stability": STABILITY_LEVELS,
        "confidence": CONFIDENCE_LEVELS,
    }
    for field, choices in enums.items():
        value = metadata.get(field)
        if value is not None and value not in choices:
            issues.append(
                SchemaIssue(
                    "invalid_enum",
                    f"must be one of: {', '.join(sorted(choices))}",
                    field=field,
                )
            )

    for field in ("scope", "source_of_truth"):
        if field in metadata and not _as_nonempty_strings(metadata[field]):
            issues.append(
                SchemaIssue(
                    "invalid_string_or_list",
                    "must be a non-empty string or list of non-empty strings",
                    field=field,
                )
            )
    for field in ("supersedes", "tags"):
        value = metadata.get(field)
        if value is not None and not (
            isinstance(value, list)
            and all(isinstance(item, str) and bool(item.strip()) for item in value)
        ):
            issues.append(
                SchemaIssue(
                    "invalid_string_list",
                    "must be a list of non-empty strings",
                    field=field,
                )
            )
    for field in ("title", "decision_use"):
        value = metadata.get(field)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            issues.append(SchemaIssue("invalid_string", "must be a non-empty string", field=field))

    date_fields = (
        "captured_at",
        "valid_from",
        "valid_to",
        "refresh_after",
    )
    for field in date_fields:
        if (
            field in metadata
            and metadata[field] is not None
            and metadata_date(metadata[field]) is None
        ):
            issues.append(
                SchemaIssue(
                    "invalid_date",
                    "must be an ISO 8601 date or datetime",
                    field=field,
                )
            )
    refresh_value = metadata.get("refresh_after")
    if metadata.get("stability") == "drift-prone" and (
        refresh_value is None or refresh_value == "" or refresh_value == []
    ):
        issues.append(
            SchemaIssue(
                "missing_refresh_after",
                "stability=drift-prone requires a non-empty ISO 8601 refresh_after date",
                field="refresh_after",
            )
        )

    valid_from = metadata_date(metadata.get("valid_from"))
    valid_to = metadata_date(metadata.get("valid_to"))
    if valid_from and valid_to and valid_to < valid_from:
        issues.append(
            SchemaIssue(
                "invalid_validity_window",
                "valid_to must not be earlier than valid_from",
                field="valid_to",
            )
        )
    supersedes = metadata.get("supersedes", [])
    if isinstance(identifier, str) and isinstance(supersedes, list) and identifier in supersedes:
        issues.append(
            SchemaIssue(
                "self_supersession",
                "a document cannot supersede itself",
                field="supersedes",
            )
        )
    return tuple(issues)


def _h2_sections(body: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in body.splitlines():
        heading = H2_RE.match(line)
        if heading:
            current = heading.group(1).strip()
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    return sections


def _section_has_content(lines: Sequence[str]) -> bool:
    return any(line.strip() and not line.lstrip().startswith("#") for line in lines)


def validate_capture_sections(body: str) -> tuple[SchemaIssue, ...]:
    """Require at least one reusable decision or pitfall in a new capture."""
    sections = _h2_sections(body)
    if any(_section_has_content(sections.get(heading, [])) for heading in ("决策", "踩坑经验")):
        return ()
    return (
        SchemaIssue(
            "missing_capture_content",
            "capture requires a non-empty '## 决策' or '## 踩坑经验' section",
        ),
    )


def validate_wiki_sections(metadata: dict[str, Any], body: str) -> tuple[SchemaIssue, ...]:
    """Enforce a minimum current/history boundary for structured Wiki pages.

    This is deliberately a page/section guard, not a claim that every fact in a
    long Markdown section has independent temporal metadata.
    """
    sections = _h2_sections(body)
    status = metadata.get("status")
    if status == "active":
        required_heading = "当前有效结论"
        missing_code = "missing_current_section"
        empty_code = "empty_current_section"
    elif status in {"superseded", "expired"}:
        required_heading = "历史记录"
        missing_code = "missing_history_section"
        empty_code = "empty_history_section"
    else:
        return ()
    if required_heading not in sections:
        return (
            SchemaIssue(
                missing_code,
                f"structured status={status} Wiki requires '## {required_heading}'",
            ),
        )
    if not any(line.strip() for line in sections[required_heading]):
        return (
            SchemaIssue(
                empty_code,
                f"section '## {required_heading}' must contain a lifecycle-scoped statement",
            ),
        )
    return ()


def parse_markdown(content: str, expected_document_type: str | None = None) -> ParsedMarkdown:
    """Parse optional controlled frontmatter and validate structured documents.

    A legacy Markdown document (no opening delimiter on line one) is returned
    unchanged with no schema issues.  Callers can therefore add reporting and
    indexing without forcing a destructive migration of existing notes.
    """
    lines = content.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return ParsedMarkdown({}, content, False, ())
    closing_index: int | None = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            closing_index = index
            break
    if closing_index is None:
        return ParsedMarkdown(
            {},
            content,
            True,
            (
                SchemaIssue(
                    "unterminated_frontmatter",
                    "opening frontmatter delimiter has no closing delimiter",
                    line=1,
                ),
            ),
        )
    metadata, parse_issues = _parse_frontmatter_lines(lines[1:closing_index])
    body = "".join(lines[closing_index + 1 :])
    validation_issues = validate_metadata(metadata, expected_document_type)
    if expected_document_type == "capture":
        validation_issues += validate_capture_sections(body)
    elif expected_document_type == "wiki":
        validation_issues += validate_wiki_sections(metadata, body)
    return ParsedMarkdown(
        metadata,
        body,
        True,
        tuple(parse_issues) + validation_issues,
    )


def parse_document(
    *,
    path: Path | None = None,
    text: str | None = None,
    expected_document_type: str | None = None,
) -> ParsedMarkdown:
    """Parse exactly one filesystem path or in-memory Markdown string.

    The keyword-only API avoids guessing whether an arbitrary string is a path
    or document content.  Files are decoded as UTF-8 and are never modified.
    """
    if (path is None) == (text is None):
        raise ValueError("provide exactly one of path= or text=")
    content = path.read_text(encoding="utf-8") if path is not None else text
    if content is None:  # Narrow Optional[str] for static type checkers.
        raise AssertionError("document content unexpectedly missing")
    return parse_markdown(content, expected_document_type=expected_document_type)


def validate_capture(path: Path, strict: bool = True) -> tuple[SchemaIssue, ...]:
    """Validate a new capture; strict mode raises :class:`MemorySchemaError`.

    Unlike generic parsing and Wiki health checks, capture publication requires
    structured frontmatter.  This keeps legacy Markdown readable while stopping
    new untyped captures from increasing migration debt.
    """
    document = parse_document(path=path, expected_document_type="capture")
    issues = list(document.issues)
    if not document.has_frontmatter:
        issues.append(
            SchemaIssue(
                "missing_frontmatter",
                "new captures require controlled Markdown frontmatter",
                line=1,
            )
        )
    result = tuple(issues)
    if strict and result:
        raise MemorySchemaError(str(path), result)
    return result


def validate_wiki(path: Path, strict: bool = False) -> tuple[SchemaIssue, ...]:
    """Validate a Wiki page while allowing legacy pages by default."""
    document = parse_document(path=path, expected_document_type="wiki")
    result = document.issues
    if strict and result:
        raise MemorySchemaError(str(path), result)
    return result
