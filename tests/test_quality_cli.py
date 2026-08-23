from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from conftest import REPO_ROOT, run_runtime
from test_safety_tools import VALID_CAPTURE

FIXTURE = REPO_ROOT / "tests" / "fixtures" / "memory_eval.json"


def test_capture_validator_enforces_schema_only_in_strict_mode(
    tmp_path: Path,
    memory_env: dict[str, Any],
) -> None:
    capture = tmp_path / "capture.md"
    capture.write_text("# Transcript only\n", encoding="utf-8")

    diagnostic = run_runtime("capture_validate.py", str(capture), "--json", env=memory_env["env"])
    strict = run_runtime(
        "capture_validate.py",
        str(capture),
        "--strict",
        "--json",
        env=memory_env["env"],
    )

    assert diagnostic.returncode == 0
    assert strict.returncode == 1
    assert json.loads(strict.stdout)["valid"] is False

    capture.write_text(VALID_CAPTURE, encoding="utf-8")
    valid = run_runtime(
        "capture_validate.py",
        str(capture),
        "--strict",
        "--json",
        env=memory_env["env"],
    )
    assert valid.returncode == 0, valid.stderr
    assert json.loads(valid.stdout)["valid"] is True


def test_index_cli_rebuilds_disposable_private_index(memory_env: dict[str, Any]) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "Alpha.md").write_text("# Alpha\n\nLocal Markdown truth.\n", encoding="utf-8")

    result = run_runtime("index.py", "rebuild", "--json", env=memory_env["env"])

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    index_path = memory_env["runtime"] / "index" / "memory-search.sqlite3"
    assert payload["canonical_source"] == "markdown"
    assert payload["derived"] is True
    assert payload["page_count"] == 1
    assert payload["file_mode"] == "0o600"
    assert index_path.is_file()
    assert index_path.stat().st_mode & 0o777 == 0o600
    assert index_path.parent.stat().st_mode & 0o777 == 0o700


def test_public_retrieval_evaluation_is_an_independent_gate(
    memory_env: dict[str, Any],
) -> None:
    result = run_runtime(
        "evaluate.py",
        "--suite",
        str(FIXTURE),
        "--json",
        env=memory_env["env"],
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "passed"
    assert payload["case_count"] == 9
    assert payload["metrics"] == {
        "abstention_accuracy": 1.0,
        "excluded_leak_rate": 0.0,
        "hit_at_1": 1.0,
        "hit_at_5": 1.0,
        "mrr": 1.0,
    }
    assert payload["failed_cases"] == []


def test_evaluator_reports_missing_optional_private_suite(
    tmp_path: Path,
    memory_env: dict[str, Any],
) -> None:
    missing = tmp_path / "not-configured.json"
    result = run_runtime(
        "evaluate.py",
        "--suite",
        str(missing),
        "--json",
        env=memory_env["env"],
    )

    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "no_suite"
    assert not missing.exists()


def test_evaluator_requires_configured_private_suite(
    tmp_path: Path,
    memory_env: dict[str, Any],
) -> None:
    missing = tmp_path / "not-configured.json"
    result = run_runtime(
        "evaluate.py",
        "--suite",
        str(missing),
        "--require-suite",
        "--json",
        env=memory_env["env"],
    )

    assert result.returncode == 2
    assert "evaluation suite not found" in result.stderr
    assert not missing.exists()


def test_production_evaluation_rejects_embedded_fixture_pages(
    memory_env: dict[str, Any],
) -> None:
    result = run_runtime(
        "evaluate.py",
        "--suite",
        str(FIXTURE),
        "--require-live-wiki",
        "--json",
        env=memory_env["env"],
    )

    assert result.returncode == 2
    assert "must not use embedded synthetic pages" in result.stderr
    assert result.stdout == ""


def test_evaluator_enforces_expected_top_and_split(
    tmp_path: Path,
    memory_env: dict[str, Any],
) -> None:
    suite = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for index, case in enumerate(suite["cases"]):
        case["split"] = "tune" if index < 2 else "holdout"
    suite["cases"][0]["expected_top"] = "agent-current.md"
    path = tmp_path / "strict-suite.json"
    path.write_text(json.dumps(suite, ensure_ascii=False), encoding="utf-8")

    result = run_runtime(
        "evaluate.py",
        "--suite",
        str(path),
        "--split",
        "tune",
        "--json",
        env=memory_env["env"],
    )

    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["split"] == "tune"
    assert payload["case_count"] == 2
    assert payload["status"] == "failed"
    assert payload["failed_cases"][0]["id"] == "paraphrase-portability"
    assert payload["failed_cases"][0]["rank"] != 1


def test_evaluator_split_gate_rejects_missing_or_unknown_case_splits(
    tmp_path: Path,
    memory_env: dict[str, Any],
) -> None:
    base_suite = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for index, case in enumerate(base_suite["cases"]):
        case["split"] = "tune" if index < 2 else "holdout"

    for bad_split in (None, "training"):
        suite = json.loads(json.dumps(base_suite))
        case = suite["cases"][-1]
        if bad_split is None:
            case.pop("split")
        else:
            case["split"] = bad_split
        path = tmp_path / f"invalid-split-{bad_split or 'missing'}.json"
        path.write_text(json.dumps(suite, ensure_ascii=False), encoding="utf-8")

        result = run_runtime(
            "evaluate.py",
            "--suite",
            str(path),
            "--split",
            "tune",
            "--json",
            env=memory_env["env"],
        )

        assert result.returncode == 2
        assert "requires split 'tune' or 'holdout'" in result.stderr
        assert result.stdout == ""
