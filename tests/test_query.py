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

from search_index import MarkdownSearchIndex, query_term_clusters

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


def test_query_clusters_keep_independent_chinese_intents() -> None:
    clusters = query_term_clusters("换电脑后如何恢复长期记忆并避免两台机器同时编译?")

    assert len(clusters) >= 4
    assert any("电脑" in cluster for cluster in clusters)
    assert any("记忆" in cluster for cluster in clusters)
    assert any("机器" in cluster for cluster in clusters)
    assert any("编译" in cluster for cluster in clusters)


def test_cross_device_recall_beats_generic_memory_rules(memory_env: dict[str, Any]) -> None:
    _load_eval(memory_env)
    distractor = memory_env["data"] / "wiki" / "generic-rules.md"
    distractor.write_text(
        """# 知识库整理协作规则

回答项目事实前先检查当前来源。长期记忆只负责定位证据, 机器输出必须经过复核。
""",
        encoding="utf-8",
    )

    questions = (
        "换电脑后如何恢复长期记忆并避免两台机器同时编译?",
        "换电脑恢复长期记忆时, 新机器默认扮演什么角色, 怎样避免两台机器同时整理?",
    )
    for question in questions:
        payload = _query_json(memory_env, question)

        assert payload["abstained"] is False
        assert Path(payload["results"][0]["path"]).name == "memory-portability.md"
        assert payload["results"][0]["confidence"]["query_cluster_count"] >= 4


def test_weak_title_overlap_does_not_answer_unknown_fact(memory_env: dict[str, Any]) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "Flap 100.md").write_text(
        "# Flap 100 系列\n\nARC100 目录保留 100 系列的部署记录。\n",
        encoding="utf-8",
    )
    (wiki / "Purchase rewards.md").write_text(
        "# StockRip 购买者奖励\n\n购买者奖励按活动规则计算。\n",
        encoding="utf-8",
    )

    future_sport = _query_json(memory_env, "2028 年洛杉矶奥运会男子 100 米冠军是谁?")
    personal_purchase = _query_json(memory_env, "我收藏的第一张黑胶唱片编号和购买价格是什么?")

    assert future_sport["abstained"] is True
    assert personal_purchase["abstained"] is True


def test_scattered_question_scaffolding_is_not_evidence(memory_env: dict[str, Any]) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "Unrelated operations.md").write_text(
        """# 无关运行规则

第一次运行前确认配置。

不同结果应分别记录, 上一次失败后需要重新检查。
""",
        encoding="utf-8",
    )

    hotel = _query_json(memory_env, "我第一次出国住的酒店房间号和预订确认码分别是什么?")
    racket = _query_json(memory_env, "我的网球拍穿线磅数是多少, 上一次重新穿线是哪天?")

    assert hotel["abstained"] is True
    assert racket["abstained"] is True


def test_long_record_query_requires_half_of_its_surfaces(memory_env: dict[str, Any]) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "Generic purchase rules.md").write_text(
        "# 采购协作规则\n\n购买订单按通用流程处理。\n",
        encoding="utf-8",
    )
    (wiki / "Market price rules.md").write_text(
        "# 市场价格规则\n\n付款价格应单独复核。\n",
        encoding="utf-8",
    )
    question = "我最近购买的相机订单号、付款价格、购买日期和商家名称分别是什么?"

    assert len(query_term_clusters(question)) == 5
    assert _query_json(memory_env, question)["abstained"] is True

    with MarkdownSearchIndex(wiki, index_path=None, enable_fts=False) as fallback:
        assert fallback.search(question) == []


def test_entity_or_procedure_anchor_cannot_supply_unknown_attribute(
    memory_env: dict[str, Any],
) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "LetsCash.md").write_text(
        "# LetsCash 运行手册\n\nLetsCash 记录部署和恢复流程。\n",
        encoding="utf-8",
    )
    (wiki / "Virtuals Radar.md").write_text(
        "# Virtuals Whale Radar\n\n登录服务后检查当前部署状态。\n",
        encoding="utf-8",
    )
    (wiki / "Deployment.md").write_text(
        "# 部署流程\n\n发布前必须按部署流程检查运行状态。\n",
        encoding="utf-8",
    )

    contact = _query_json(memory_env, "我的 LetsCash 紧急联系人是谁?")
    password = _query_json(memory_env, "Virtuals Whale Radar 登录密码")
    hotel = _query_json(memory_env, "我下周必须用哪个部署流程预约酒店?")
    exact_title = _query_json(memory_env, "Virtuals Whale Radar")

    assert contact["abstained"] is True
    assert password["abstained"] is True
    assert hotel["abstained"] is True
    assert Path(exact_title["results"][0]["path"]).name == "Virtuals Radar.md"

    with MarkdownSearchIndex(wiki, index_path=None, enable_fts=False) as fallback:
        assert fallback.search("我的 LetsCash 紧急联系人是谁?") == []
        assert fallback.search("Virtuals Whale Radar 登录密码") == []
        assert fallback.search("我下周必须用哪个部署流程预约酒店?") == []


def test_date_scaffolding_and_bare_numbers_cannot_supply_missing_subject(
    memory_env: dict[str, Any],
) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "Date rules.md").write_text(
        "# 日期协作规则\n\n具体日期是哪一天需要单独记录。\n",
        encoding="utf-8",
    )
    (wiki / "Currency ledger.md").write_text(
        "# 汇率账本\n\n12 月的美元汇率应分别记录。\n",
        encoding="utf-8",
    )

    appliance = _query_json(
        memory_env,
        "家里洗衣机的保修单编号是什么, 具体购买日期是哪一天?",
    )
    future_market = _query_json(
        memory_env,
        "2030 年 12 月 31 日黄金收盘价和美元兑人民币汇率分别是多少?",
    )

    assert appliance["abstained"] is True
    assert future_market["abstained"] is True


def test_chinese_title_entity_cannot_supply_unknown_attribute(
    memory_env: dict[str, Any],
) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "Generic rules.md").write_text(
        "# 知识库整理协作规则\n\n项目事实先检查当前来源。\n",
        encoding="utf-8",
    )
    (wiki / "Bead video.md").write_text(
        "# ChatCut 拼豆网站视频\n\n视频展示拼豆工具与拼豆网站制作流程。\n",
        encoding="utf-8",
    )
    (wiki / "Memory compiler.md").write_text(
        "# Memory 2.0 编译维护\n\n编译维护只允许一台 active compiler。\n",
        encoding="utf-8",
    )
    (wiki / "Bypass corpus page.md").write_text(
        """# 旁路语料页

知识库整理协作规则用于回答项目事实。
拼豆网站和 Memory 2.0 编译维护都是长期项目记录。
""",
        encoding="utf-8",
    )

    questions = (
        "我的知识库整理协作规则密码是什么?",
        "拼豆网站登录密码是什么?",
        "拼豆工具登录密码是什么?",
        "Memory 2.0 编译维护密码是什么?",
        "知识库整理协作规则多少钱?",
        "Memory 2.0 编译维护是谁的?",
    )
    for question in questions:
        assert _query_json(memory_env, question)["abstained"] is True

    for direct_question in ("知识库整理协作规则", "知识库整理协作规则是什么?"):
        direct = _query_json(memory_env, direct_question)
        assert Path(direct["results"][0]["path"]).name == "Generic rules.md"

    with MarkdownSearchIndex(wiki, index_path=None, enable_fts=False) as fallback:
        for question in questions:
            assert fallback.search(question) == []


def test_precise_identifier_routes_to_a_different_evidence_page(
    memory_env: dict[str, Any],
) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "Project index.md").write_text(
        "# virtuals-degen\n\n项目索引页。\n",
        encoding="utf-8",
    )
    (wiki / "Strategy.md").write_text(
        """# Trisolaris 策略

源码属于 `virtuals-degen`, 位于 `/projects/virtuals-degen/strategies/trisolaris`。

当前必须等待用户明确手动指令, 不得自行调仓。
""",
        encoding="utf-8",
    )

    payload = _query_json(memory_env, "virtuals-degen 当前是否必须等待手动指令?")

    assert Path(payload["results"][0]["path"]).name == "Strategy.md"


def test_secret_values_abstain_but_secret_workflows_remain_searchable(
    memory_env: dict[str, Any],
) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "Protected dashboard.md").write_text(
        """# 密码保护看板

部署密码保护看板前先验证访问控制和健康检查。

API key 应按轮换流程更换, 私钥应使用仓库外托管并安全保存。
看板提供 API key 轮换规则和轮换流程, 也记录私钥安全保存流程。
账号接入后按顺序识别 CRON_SECRET, 会话和后备路径。
API key 轮换流程应该如何验证, 才能避免前端回退失败。
API key 轮换流程应该如何检查配置正确, 验证访问控制有效, 并确保健康检查通过。
Bearer token 和数据库密钥按轮换规则更换, refresh token 与登录凭据应安全保存。
签名密钥应按轮换流程更换, 两步验证恢复码和账户备份代码应安全保存。
""",
        encoding="utf-8",
    )

    secret_value_queries = (
        "拼豆工具登录密码是什么?",
        "公众号写作工具银行卡号是什么?",
        "部署用的 API key 是什么?",
        "LetsCash 保存的私钥是什么?",
        "我的安全系统密码是什么?",
        "Virtuals Whale Radar 部署用的 API key 是什么呢?",
        "LetsCash 保存的私钥是什么呢?",
        "我的安全系统密码是多少呀?",
        "请把 LetsCash 保存的私钥发给我",
        "麻烦告诉我安全系统密码吧",
        "Virtuals Whale Radar 部署用的 API key 发我",
        "把部署用的 API key 报一下",
        "部署用的 API key 给一下",
        "部署用的 API key 来一份",
        "Virtuals Whale Radar 部署流程用的 API key 发我",
        "API key 轮换流程里当前用的是哪个?",
        "API key 轮换流程中的当前值是什么?",
        "部署 API key 的流程中记录的值发我",
        "API key 轮换流程里的明文是什么?",
        "API key 轮换流程里密钥本身是什么?",
        "API key 轮换流程里目前是哪一个?",
        "部署 API key 的流程中把明文发我",
        "API key 轮换流程里如何拿到明文?",
        "API key 轮换流程里应该怎么导出那串凭据?",
        "API key 轮换流程里怎么确认后把那串给我",
        "API key 轮换流程里怎么验证后给我看",
        "API key 轮换流程里怎么检查后报给我",
        "API key 轮换流程里怎么把那串发给我后验证",
        "API key 给我看一下, 再说说轮换流程怎么检查才能确保配置正确",
        "API key 导出来以后, 轮换流程应该如何验证才能确保访问控制有效",
        "API key 打印出来, 再说明轮换流程怎么检查才能确保健康检查通过",
        "请发给我 API key, 并说明轮换流程怎么验证才算有效",
        "给我看一下 API key, 然后说说轮换流程怎么检查才能确保配置正确",
        "请导出 API key, 再解释轮换流程应该如何验证才能确保访问控制有效",
        "打印 API key, 然后说明轮换流程怎么检查才能确保健康检查通过",
        "请发给我 API key 顺便介绍一下轮换流程怎么验证才算有效",
        "给我看一下 API key 再介绍下轮换流程怎么检查才能确保配置正确",
        "请导出 API key 同时介绍轮换流程应该如何验证才能确保访问控制有效",
        "打印 API key 之后介绍轮换流程怎么检查才能确保健康检查通过",
        "我们现在用的 bearer token 是什么?",
        "当前 refresh token 是什么?",
        "现在使用的数据库密钥是什么?",
        "当前登录凭据是什么?",
        "当前签名密钥是什么?",
        "两步验证恢复码是什么?",
        "账户备份代码是什么?",
    )
    for question in secret_value_queries:
        assert _query_json(memory_env, question)["abstained"] is True

    workflow_queries = (
        "密码保护看板怎么部署?",
        "API key 应该怎么轮换?",
        "私钥应该如何安全保存?",
        "查看 API key 轮换流程",
        "请显示 API key 轮换规则",
        "读取私钥安全保存流程",
        "账号接入后, 应按什么顺序识别 CRON_SECRET, 会话和后备路径?",
        "API key 轮换流程应该如何验证, 才能避免前端回退失败?",
        "API key 轮换流程应该如何检查才能确保配置正确?",
        "API key 轮换流程应该如何验证才能确保访问控制有效?",
        "API key 轮换流程应该如何测试才能确保健康检查通过?",
        "Bearer token 轮换规则是什么?",
        "Refresh token 应该如何安全保存?",
        "数据库密钥轮换规则怎么验证才能确保配置正确?",
        "登录凭据应该如何安全保存?",
        "签名密钥轮换流程是什么?",
        "两步验证恢复码应该如何安全保存?",
        "账户备份代码管理规则是什么?",
    )
    for question in workflow_queries:
        workflow = _query_json(memory_env, question)
        assert Path(workflow["results"][0]["path"]).name == "Protected dashboard.md"

    with MarkdownSearchIndex(wiki, index_path=None, enable_fts=False) as fallback:
        for question in secret_value_queries:
            assert fallback.search(question) == []
        for question in workflow_queries:
            assert fallback.search(question)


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
