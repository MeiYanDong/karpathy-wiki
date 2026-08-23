from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any, cast

from conftest import REPO_ROOT, run_runtime

sys.path.insert(0, str(REPO_ROOT / "runtime"))

from search_index import MarkdownSearchIndex

FIXTURE = REPO_ROOT / "tests" / "fixtures" / "memory_eval.json"


def _load_eval(memory_env: dict[str, Any]) -> dict[str, Any]:
    fixture = cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))
    wiki = memory_env["data"] / "wiki"
    for page in fixture["pages"]:
        (wiki / page["filename"]).write_text(page["content"], encoding="utf-8")
    return fixture


def _query_json(memory_env: dict[str, Any], question: str, *arguments: str) -> dict[str, Any]:
    result = run_runtime(
        "query.py",
        question,
        "--json",
        *arguments,
        env=memory_env["env"],
    )
    assert result.returncode == 0, result.stderr
    return cast(dict[str, Any], json.loads(result.stdout))


def test_memory_eval_paraphrases_current_state_and_abstention(
    memory_env: dict[str, Any],
) -> None:
    fixture = _load_eval(memory_env)
    for case in fixture["cases"]:
        payload = _query_json(memory_env, case["query"])
        assert payload["abstained"] is case.get("abstained", False), case["id"]
        if case.get("abstained"):
            assert payload["results"] == [], case["id"]
            continue
        assert Path(payload["results"][0]["path"]).name == case["expected_top"], case["id"]
        returned = {Path(item["path"]).name for item in payload["results"]}
        assert returned.isdisjoint(case.get("excluded_by_default", [])), case["id"]


def test_query_json_carries_current_validity_source_and_evidence(
    memory_env: dict[str, Any],
) -> None:
    _load_eval(memory_env)
    payload = _query_json(memory_env, "换一台电脑后怎么找回记忆?")
    result = payload["results"][0]

    assert payload["schema_version"] == 1
    assert result["title"] == "Memory portability"
    assert result["status"] == "active"
    assert result["validity"] == {
        "valid_from": "2026-08-01",
        "valid_to": None,
        "is_current": True,
    }
    assert result["source_checked_at"] is None
    assert result["source_of_truth"] == ["private-git-runbook"]
    assert result["stale"] is False
    assert result["requires_source_refresh"] is False
    assert result["matched_terms"]
    assert result["confidence"]["query_cluster_count"] >= 1
    assert result["confidence"]["matched_cluster_count"] >= 1
    assert 0 < result["confidence"]["coverage"] <= 1
    assert result["evidence"][0]["text"]
    assert result["evidence"][0]["line_start"] <= result["evidence"][0]["line_end"]


def test_inactive_memory_is_available_only_when_requested(memory_env: dict[str, Any]) -> None:
    _load_eval(memory_env)
    current = _query_json(memory_env, "主要编程 Agent")
    with_history = _query_json(memory_env, "主要编程 Agent", "--include-inactive")

    assert {Path(item["path"]).name for item in current["results"]} == {"agent-current.md"}
    names = [Path(item["path"]).name for item in with_history["results"]]
    assert names[0] == "agent-current.md"
    assert "agent-history.md" in names


def test_legacy_text_cli_remains_compatible(memory_env: dict[str, Any]) -> None:
    _load_eval(memory_env)
    result = run_runtime("query.py", "跨电脑同步", env=memory_env["env"])

    assert result.returncode == 0, result.stderr
    assert "wiki_dir=" in result.stdout
    assert "candidates=" in result.stdout
    assert "memory-portability.md" in result.stdout


def test_persistent_index_is_incremental_and_rebuildable(memory_env: dict[str, Any]) -> None:
    _load_eval(memory_env)
    first = _query_json(memory_env, "跨电脑同步")
    second = _query_json(memory_env, "跨电脑同步")

    index_path = memory_env["runtime"] / "index" / "memory-search.sqlite3"
    assert index_path.is_file()
    assert first["index"]["sync"]["added"] == 5
    assert second["index"]["sync"] == {"added": 0, "updated": 0, "deleted": 0}

    portability = memory_env["data"] / "wiki" / "memory-portability.md"
    portability.write_text(
        portability.read_text(encoding="utf-8") + "\n增量索引校验短语: 蓝色灯塔。\n",
        encoding="utf-8",
    )
    updated = _query_json(memory_env, "蓝色灯塔")
    assert updated["index"]["sync"] == {"added": 0, "updated": 1, "deleted": 0}
    assert Path(updated["results"][0]["path"]).name == "memory-portability.md"

    rebuilt = _query_json(memory_env, "跨电脑同步", "--rebuild-index")
    assert rebuilt["index"]["sync"]["added"] == 5
    assert rebuilt["results"][0]["title"] == "Memory portability"


def test_index_hash_detects_same_size_content_with_restored_mtime(
    memory_env: dict[str, Any],
) -> None:
    wiki = memory_env["data"] / "wiki"
    page = wiki / "Beacon.md"
    page.write_text("# Beacon\n\n蓝色灯塔\n", encoding="utf-8")
    first = _query_json(memory_env, "蓝色灯塔")
    assert Path(first["results"][0]["path"]).name == "Beacon.md"
    original = page.stat()

    page.write_text("# Beacon\n\n红色火炬\n", encoding="utf-8")
    os.utime(page, ns=(original.st_atime_ns, original.st_mtime_ns))
    updated = _query_json(memory_env, "红色火炬")

    assert updated["index"]["sync"] == {"added": 0, "updated": 1, "deleted": 0}
    assert Path(updated["results"][0]["path"]).name == "Beacon.md"


def test_query_serializes_concurrent_fresh_index_builds(memory_env: dict[str, Any]) -> None:
    _load_eval(memory_env)
    processes = [
        subprocess.Popen(
            [
                "python3",
                str(REPO_ROOT / "runtime" / "query.py"),
                "跨电脑同步",
                "--json",
                *(["--rebuild-index"] if index % 6 == 0 else []),
            ],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=memory_env["env"],
        )
        for index in range(24)
    ]
    completed = [process.communicate(timeout=30) for process in processes]

    for process, (stdout, stderr) in zip(processes, completed):
        assert process.returncode == 0, stderr
        assert json.loads(stdout)["results"][0]["title"] == "Memory portability"


def test_query_uses_private_permissions_and_recovers_or_degrades_safely(
    memory_env: dict[str, Any],
) -> None:
    _load_eval(memory_env)
    initial = _query_json(memory_env, "跨电脑同步")
    index_path = memory_env["runtime"] / "index" / "memory-search.sqlite3"
    assert initial["index"]["index_state"] == "ready"
    assert index_path.stat().st_mode & 0o777 == 0o600
    assert index_path.parent.stat().st_mode & 0o777 == 0o700

    index_path.write_bytes(b"not a sqlite database")
    recovered = _query_json(memory_env, "跨电脑同步")

    assert recovered["index"]["index_state"] == "recovered"
    assert recovered["index"]["recovered"] is True
    assert Path(recovered["results"][0]["path"]).name == "memory-portability.md"

    index_path.unlink()
    index_path.mkdir()
    degraded = _query_json(memory_env, "跨电脑同步")
    assert degraded["index"]["index_state"] == "degraded"
    assert degraded["index"]["fallback"] == "in-memory-markdown-scan"
    assert Path(degraded["results"][0]["path"]).name == "memory-portability.md"


def test_legacy_unknown_is_not_claimed_current_and_future_pages_are_hidden(
    memory_env: dict[str, Any],
) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "Unstructured.md").write_text("# Unstructured\n\n遗留线索蓝鲸\n", encoding="utf-8")
    (wiki / "Future.md").write_text(
        """---
memory_schema: 1
id: future-memory
title: Future memory
memory_type: semantic
scope: global
status: active
stability: stable
importance: high
confidence: confirmed
captured_at: 2026-08-24
valid_from: 2099-01-01
source_of_truth: future-plan
---
# Future memory

## 当前有效结论

未来协议火星灯塔。
""",
        encoding="utf-8",
    )

    legacy = _query_json(memory_env, "遗留线索蓝鲸")
    hidden = _query_json(memory_env, "未来协议火星灯塔")
    visible = _query_json(
        memory_env,
        "未来协议火星灯塔",
        "--include-inactive",
    )

    assert legacy["results"][0]["status"] == "unknown"
    assert legacy["results"][0]["validity"]["is_current"] is False
    assert hidden["abstained"] is True
    assert visible["results"][0]["status"] == "future"
    assert visible["results"][0]["validity"]["is_current"] is False


def test_structured_schema_errors_fail_closed_in_retrieval(memory_env: dict[str, Any]) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "Invalid.md").write_text(
        """---
memory_schema: 1
id: invalid-memory
title: Invalid memory
memory_type: semantic
scope: global
status: active
stability: stable
importance: high
confidence: confirmed
captured_at: 2026-08-24
source_of_truth: test
---
# Invalid memory

## Notes

无效结构极光灯塔。
""",
        encoding="utf-8",
    )

    hidden = _query_json(memory_env, "无效结构极光灯塔")
    visible = _query_json(
        memory_env,
        "无效结构极光灯塔",
        "--include-inactive",
    )

    assert hidden["abstained"] is True
    assert visible["results"][0]["status"] == "invalid"
    assert visible["results"][0]["validity"]["is_current"] is False


def test_effective_status_recomputes_across_dates_without_markdown_change(
    tmp_path: Path,
) -> None:
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "Timed.md").write_text(
        """---
memory_schema: 1
id: timed-memory
title: Timed memory
memory_type: semantic
scope: global
status: active
stability: stable
importance: high
confidence: confirmed
captured_at: 2026-08-24
valid_from: 2026-08-25
valid_to: 2026-08-26
source_of_truth: test
---
# Timed memory

## 当前有效结论

跨日状态不能卡在缓存里。
""",
        encoding="utf-8",
    )
    index_path = tmp_path / "index" / "memory.sqlite3"

    with MarkdownSearchIndex(wiki, index_path, as_of=date(2026, 8, 24)) as index:
        assert index.documents[0].status == "future"
    with MarkdownSearchIndex(wiki, index_path, as_of=date(2026, 8, 25)) as index:
        assert index.sync_stats == {"added": 0, "updated": 0, "deleted": 0}
        assert index.documents[0].status == "active"
    with MarkdownSearchIndex(wiki, index_path, as_of=date(2026, 8, 27)) as index:
        assert index.sync_stats == {"added": 0, "updated": 0, "deleted": 0}
        assert index.documents[0].status == "expired"


def test_logically_corrupt_index_rebuilds_from_markdown(memory_env: dict[str, Any]) -> None:
    _load_eval(memory_env)
    _query_json(memory_env, "跨电脑同步")
    index_path = memory_env["runtime"] / "index" / "memory-search.sqlite3"
    with sqlite3.connect(index_path) as connection:
        connection.execute("UPDATE documents SET metadata_json = 'not-json'")

    recovered = _query_json(memory_env, "跨电脑同步")

    assert recovered["index"]["index_state"] == "recovered"
    assert Path(recovered["results"][0]["path"]).name == "memory-portability.md"


def test_invalid_scalar_in_derived_index_rebuilds_from_markdown(
    memory_env: dict[str, Any],
) -> None:
    _load_eval(memory_env)
    _query_json(memory_env, "跨电脑同步")
    index_path = memory_env["runtime"] / "index" / "memory-search.sqlite3"
    with sqlite3.connect(index_path) as connection:
        connection.execute("UPDATE documents SET content_start = 'not-an-integer'")

    recovered = _query_json(memory_env, "跨电脑同步")

    assert recovered["index"]["index_state"] == "recovered"
    assert Path(recovered["results"][0]["path"]).name == "memory-portability.md"


def test_unreadable_markdown_never_returns_stale_cached_evidence(
    memory_env: dict[str, Any],
) -> None:
    wiki = memory_env["data"] / "wiki"
    page = wiki / "Readable.md"
    page.write_text("# Readable\n\n可读证据星空灯塔。\n", encoding="utf-8")
    initial = _query_json(memory_env, "可读证据星空灯塔")
    assert Path(initial["results"][0]["path"]).name == page.name

    page.write_bytes(b"\xff\xfe\xfa")
    degraded = _query_json(memory_env, "可读证据星空灯塔")

    assert degraded["abstained"] is True
    assert degraded["index"]["index_state"] == "degraded"
    assert degraded["index"]["degraded_reason"] == "unreadable_markdown"
    assert str(page.resolve()) in degraded["index"]["unreadable_paths"]


def test_same_page_history_is_not_returned_as_current_evidence(
    memory_env: dict[str, Any],
) -> None:
    _load_eval(memory_env)
    current = _query_json(memory_env, "代码审查入口")
    with_history = _query_json(memory_env, "代码审查入口", "--include-inactive")

    current_page = next(
        item for item in current["results"] if Path(item["path"]).name == "same-page-temporal.md"
    )
    historical_page = next(
        item
        for item in with_history["results"]
        if Path(item["path"]).name == "same-page-temporal.md"
    )
    assert {chunk["temporal_status"] for chunk in current_page["evidence"]} == {"current"}
    assert {chunk["temporal_status"] for chunk in historical_page["evidence"]} == {
        "current",
        "historical",
    }


def test_nested_history_heading_inherits_parent_temporal_status(
    memory_env: dict[str, Any],
) -> None:
    page = memory_env["data"] / "wiki" / "Nested.md"
    page.write_text(
        """# Nested

## 当前有效结论

现行口径使用蓝色信标。

## 历史记录

### 旧口径

紫色旧协议只允许人工复核。
""",
        encoding="utf-8",
    )

    current = _query_json(memory_env, "紫色旧协议只允许人工复核")
    historical = _query_json(
        memory_env,
        "紫色旧协议只允许人工复核",
        "--include-inactive",
    )

    assert current["abstained"] is True
    assert Path(historical["results"][0]["path"]).name == page.name
    assert {chunk["temporal_status"] for chunk in historical["results"][0]["evidence"]} == {
        "historical"
    }


def test_long_query_with_weak_overlap_abstains(memory_env: dict[str, Any]) -> None:
    page = memory_env["data"] / "wiki" / "Warranty.md"
    page.write_text("# Warranty\n\n保修日期需要查看购买凭证。\n", encoding="utf-8")

    payload = _query_json(memory_env, "银河订单号码和保修日期以及收货人是谁")

    assert payload["abstained"] is True


def test_unreadable_wiki_is_degraded_not_an_empty_ready_index(
    memory_env: dict[str, Any],
) -> None:
    wiki = memory_env["data"] / "wiki"
    page = wiki / "Access.md"
    page.write_text("# Access\n\n目录权限故障不能伪装成空记忆。\n", encoding="utf-8")
    _query_json(memory_env, "目录权限故障")

    wiki.chmod(0)
    try:
        payload = _query_json(memory_env, "目录权限故障")
    finally:
        wiki.chmod(0o755)

    assert payload["abstained"] is True
    assert payload["index"]["index_state"] == "degraded"
    assert payload["index"]["fallback"] == "unavailable"
    assert payload["index"]["page_count"] is None
    assert str(wiki) in payload["index"]["unreadable_paths"]


def test_query_has_weighted_fallback_when_fts5_is_unavailable(
    memory_env: dict[str, Any],
) -> None:
    _load_eval(memory_env)
    fallback_env = dict(memory_env["env"])
    fallback_env["MEMORY_SEARCH_DISABLE_FTS5"] = "1"
    result = run_runtime(
        "query.py",
        "VIRTUAL 补仓条件",
        "--json",
        env=fallback_env,
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["index"]["engine"] == "weighted-local"
    assert Path(payload["results"][0]["path"]).name == "market-risk.md"
