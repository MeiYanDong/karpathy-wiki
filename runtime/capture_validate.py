#!/usr/bin/env python3
"""Validate a new durable Markdown capture before publication."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from memory_schema import parse_document, validate_capture


def report(path: Path) -> dict[str, Any]:
    """Return a stable validation report without mutating the capture."""
    document = parse_document(path=path, expected_document_type="capture")
    issues = validate_capture(path, strict=False)
    return {
        "path": str(path.resolve()),
        "valid": not issues,
        "structured": document.has_frontmatter,
        "memory_schema": document.metadata.get("memory_schema"),
        "issues": [issue.to_dict() for issue in issues],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate one Memory Markdown capture.")
    parser.add_argument("path", type=Path)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="return a failing exit status when validation issues are present",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        payload = report(args.path.expanduser().resolve())
    except OSError as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    else:
        print(f"capture={payload['path']}")
        print(f"valid={str(payload['valid']).lower()}")
        for issue in payload["issues"]:
            field = f" field={issue['field']}" if "field" in issue else ""
            print(f"{issue['severity']} {issue['code']}{field}: {issue['message']}")
    return 1 if args.strict and not payload["valid"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
