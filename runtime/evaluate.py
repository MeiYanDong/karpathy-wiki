#!/usr/bin/env python3
"""Behavioral evaluation for local Markdown memory retrieval."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from memory_paths import DEFAULT_EVAL_SUITE, SEARCH_INDEX, WIKI_DIR
from search_index import MarkdownSearchIndex

DEFAULT_THRESHOLDS: dict[str, float] = {
    "hit_at_1": 0.80,
    "hit_at_5": 0.95,
    "mrr": 0.85,
    "abstention_accuracy": 1.0,
    "excluded_leak_rate": 0.0,
}


def _load_suite(path: Path) -> dict[str, Any]:
    value: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("evaluation suite must be a JSON object")
    cases = value.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("evaluation suite requires a non-empty cases list")
    return value


def _materialize_pages(suite: dict[str, Any], directory: Path) -> None:
    pages = suite.get("pages", [])
    if not isinstance(pages, list):
        raise ValueError("pages must be a list when provided")
    for item in pages:
        if not isinstance(item, dict):
            raise ValueError("each embedded page must be an object")
        filename = item.get("filename")
        content = item.get("content")
        if not isinstance(filename, str) or not isinstance(content, str):
            raise ValueError("embedded pages require string filename and content")
        relative = Path(filename)
        if relative.name != filename or relative.suffix != ".md":
            raise ValueError(f"unsafe embedded page filename: {filename}")
        (directory / filename).write_text(content, encoding="utf-8")


def _expected_names(case: dict[str, Any]) -> list[str]:
    expected: list[str] = []
    top = case.get("expected_top")
    if isinstance(top, str) and top:
        expected.append(top)
    any_value = case.get("expected_any", [])
    if isinstance(any_value, list):
        expected.extend(str(item) for item in any_value if str(item))
    return list(dict.fromkeys(expected))


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 6) if denominator else None


def evaluate_suite(
    suite: dict[str, Any],
    *,
    wiki_dir: Path,
    index_path: Path,
    split: str | None = None,
) -> dict[str, Any]:
    """Run the cases and return aggregate metrics plus auditable failures."""
    raw_cases = suite["cases"]
    if not isinstance(raw_cases, list):
        raise ValueError("cases must be a list")
    case_ids: set[str] = set()
    for offset, raw_case in enumerate(raw_cases, start=1):
        if not isinstance(raw_case, dict):
            raise ValueError(f"case {offset} must be an object")
        case_id = str(raw_case.get("id", f"case-{offset}"))
        if case_id in case_ids:
            raise ValueError(f"duplicate evaluation case id: {case_id}")
        case_ids.add(case_id)
        if "abstained" in raw_case and not isinstance(raw_case["abstained"], bool):
            raise ValueError(f"case {case_id} abstained must be a boolean")
        if bool(raw_case.get("abstained", False)) and _expected_names(raw_case):
            raise ValueError(f"abstention case {case_id} must not declare expected pages")
        if split is not None:
            case_split = raw_case.get("split")
            if not isinstance(case_split, str) or case_split not in {"tune", "holdout"}:
                raise ValueError(
                    f"case {case_id} requires split 'tune' or 'holdout' when split gating is used"
                )
    if split is not None:
        raw_cases = [case for case in raw_cases if case.get("split") == split]
        if not raw_cases:
            raise ValueError(f"evaluation suite has no cases for split: {split}")
    answerable = 0
    hit_one = 0
    hit_five = 0
    reciprocal_rank = 0.0
    abstention_correct = 0
    exclusion_cases = 0
    exclusion_leaks = 0
    case_reports: list[dict[str, Any]] = []

    with MarkdownSearchIndex(wiki_dir, index_path, force_rebuild=True) as index:
        index_status = index.status()
        for offset, raw_case in enumerate(raw_cases, start=1):
            query = raw_case.get("query")
            if not isinstance(query, str) or not query.strip():
                raise ValueError(f"case {offset} requires a non-empty query")
            case_id = str(raw_case.get("id", f"case-{offset}"))
            expected_abstention = bool(raw_case.get("abstained", False))
            expected = _expected_names(raw_case)
            expected_top = raw_case.get("expected_top")
            expected_any_raw = raw_case.get("expected_any", [])
            expected_any = (
                [str(item) for item in expected_any_raw]
                if isinstance(expected_any_raw, list)
                else []
            )
            if not expected_abstention and not expected:
                raise ValueError(f"answerable case {case_id} requires expected_top or expected_any")
            results = index.search(
                query,
                limit=max(5, int(raw_case.get("limit", 5))),
                min_score=float(raw_case.get("min_score", 16.0)),
                include_inactive=bool(raw_case.get("include_inactive", False)),
            )
            names = [result.path.name for result in results]
            predicted_abstention = not names
            abstention_match = predicted_abstention == expected_abstention
            abstention_correct += int(abstention_match)
            rank = next(
                (position for position, name in enumerate(names, start=1) if name in expected),
                None,
            )
            if not expected_abstention:
                answerable += 1
                hit_one += int(rank == 1)
                hit_five += int(rank is not None and rank <= 5)
                reciprocal_rank += 1.0 / rank if rank is not None else 0.0
            excluded_raw = raw_case.get("excluded_by_default", [])
            excluded = (
                [str(item) for item in excluded_raw] if isinstance(excluded_raw, list) else []
            )
            leaked = sorted(set(names) & set(excluded))
            if excluded:
                exclusion_cases += 1
                exclusion_leaks += int(bool(leaked))
            top_match = not isinstance(expected_top, str) or (
                bool(names) and names[0] == expected_top
            )
            any_match = not expected_any or any(name in expected_any for name in names[:5])
            passed = abstention_match and (expected_abstention or (top_match and any_match))
            passed = passed and not leaked
            case_reports.append(
                {
                    "id": case_id,
                    "query": query,
                    "passed": passed,
                    "expected": expected,
                    "expected_top": expected_top,
                    "expected_any": expected_any,
                    "expected_abstained": expected_abstention,
                    "actual": names,
                    "rank": rank,
                    "excluded_leaks": leaked,
                }
            )

    total = len(case_reports)
    metrics: dict[str, float | None] = {
        "hit_at_1": _ratio(hit_one, answerable),
        "hit_at_5": _ratio(hit_five, answerable),
        "mrr": round(reciprocal_rank / answerable, 6) if answerable else None,
        "abstention_accuracy": _ratio(abstention_correct, total),
        "excluded_leak_rate": _ratio(exclusion_leaks, exclusion_cases) or 0.0,
    }
    configured = suite.get("thresholds", {})
    if configured is not None and not isinstance(configured, dict):
        raise ValueError("thresholds must be an object")
    thresholds = dict(DEFAULT_THRESHOLDS)
    if isinstance(configured, dict):
        for name, value in configured.items():
            if name in thresholds:
                thresholds[name] = float(value)
    threshold_failures: list[str] = []
    for name, minimum in thresholds.items():
        value = metrics[name]
        failed = value is None
        if value is not None:
            failed = value > minimum if name == "excluded_leak_rate" else value < minimum
        if failed:
            threshold_failures.append(name)
    failures = [item for item in case_reports if not item["passed"]]
    return {
        "schema_version": 1,
        "split": split or "all",
        "status": "passed" if not threshold_failures and not failures else "failed",
        "case_count": total,
        "answerable_count": answerable,
        "metrics": metrics,
        "thresholds": thresholds,
        "threshold_failures": threshold_failures,
        "failed_cases": failures,
        "cases": case_reports,
        "index": index_status,
    }


def evaluate_path(
    path: Path,
    split: str | None = None,
    *,
    require_live_wiki: bool = False,
) -> dict[str, Any]:
    suite = _load_suite(path)
    if require_live_wiki and "pages" in suite:
        raise ValueError("live Wiki evaluation must not use embedded synthetic pages")
    if "pages" not in suite:
        return evaluate_suite(
            suite,
            wiki_dir=WIKI_DIR,
            index_path=SEARCH_INDEX,
            split=split,
        )
    with tempfile.TemporaryDirectory(prefix="memory-eval-") as raw_directory:
        root = Path(raw_directory)
        wiki = root / "wiki"
        wiki.mkdir()
        _materialize_pages(suite, wiki)
        return evaluate_suite(
            suite,
            wiki_dir=wiki,
            index_path=root / "index.sqlite3",
            split=split,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate local memory retrieval quality.")
    parser.add_argument("--suite", type=Path, default=DEFAULT_EVAL_SUITE)
    parser.add_argument("--split", choices=("tune", "holdout"))
    parser.add_argument("--require-suite", action="store_true")
    parser.add_argument(
        "--require-live-wiki",
        action="store_true",
        help="reject embedded pages so the gate measures the configured Markdown Wiki",
    )
    parser.add_argument("--no-enforce", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    suite_path = args.suite.expanduser().resolve()
    if not suite_path.is_file():
        if args.require_suite:
            parser.error(f"evaluation suite not found: {suite_path}")
        payload: dict[str, Any] = {
            "schema_version": 1,
            "status": "no_suite",
            "suite": str(suite_path),
        }
    else:
        try:
            payload = evaluate_path(
                suite_path,
                split=args.split,
                require_live_wiki=args.require_live_wiki,
            )
        except (OSError, ValueError, json.JSONDecodeError) as error:
            parser.error(str(error))
        payload["suite"] = str(suite_path)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    else:
        print(f"evaluation_status={payload['status']}")
        if "metrics" in payload:
            for name, value in payload["metrics"].items():
                print(f"{name}={value}")
            for case in payload["failed_cases"]:
                print(f"failed_case={case['id']} actual={case['actual']}")
    return 1 if payload["status"] == "failed" and not args.no_enforce else 0


if __name__ == "__main__":
    raise SystemExit(main())
