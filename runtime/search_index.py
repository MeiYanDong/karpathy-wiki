#!/usr/bin/env python3
"""Rebuildable local search index for Markdown memory pages.

Markdown is the only source of truth. The SQLite file contains a derived copy
that may be deleted at any time. Each query hashes every page, reparses only
changed content, and updates the document table and FTS5 index in one transaction.
No external API, model, or Python package is required.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, ClassVar, TextIO

from memory_schema import metadata_date, parse_document

INDEX_SCHEMA_VERSION = 1
_LATIN_RE = re.compile(r"[a-z0-9][a-z0-9_$./+-]{1,}")
_LATIN_PHRASE_RE = re.compile(r"[a-z0-9][a-z0-9_$./+-]{1,}(?:[ \t]+[a-z0-9][a-z0-9_$./+-]{1,})*")
_CHINESE_RUN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_QUERY_BOUNDARY_RE = re.compile(
    r"第[一二三四五六七八九十百千万0-9]+次|上一次|下一次|什么时候|哪一天|哪天|哪日|哪一个|"
    r"一天|"
    r"如何|怎么|什么|哪些|哪个|谁|多少|分别|名字|是否|能否|应当|应该|需要|可以|"
    r"并且|同时|之后|以前|之前|以后|时候|当前|现在|目前|最新|主要|默认|"
    r"并|而|后|前|时|和|与|及|或|的|了|把|被|将|在|从|对|由|为|是"
)
_LEADING_REQUEST_RE = re.compile(
    r"^(?:(?:请|麻烦|给我|帮我|告诉我|显示|展示|查看|读取|列出|说明|解释)+)"
)
_CJK_BOUNDARY_STOP = set("的了和是在为与及或把被将到从对由")
_STOP_TERMS = {
    "一个",
    "一些",
    "以及",
    "什么",
    "什么时候",
    "可以",
    "哪些",
    "如何",
    "怎么",
    "是否",
    "这个",
    "那个",
    "问题",
    "需要",
    "我的",
    "我们",
    "你们",
    "哪个",
    "使用",
    "主要",
    "当前",
    "现在",
    "今天",
    "最近",
    "最新",
    "比较",
    "较好",
    "进行",
    "之后",
    "之前",
    "时候",
    "应该",
    "有关",
    "关于",
}
_INACTIVE_STATUSES = {
    "archived",
    "deprecated",
    "expired",
    "historical",
    "inactive",
    "superseded",
    "历史",
    "已归档",
    "已废弃",
    "已过期",
    "已替代",
    "invalid",
}
_FUTURE_STATUSES = {"future", "scheduled"}
_DEFAULT_EXCLUDED_STATUSES = _INACTIVE_STATUSES | _FUTURE_STATUSES
_ACTIVE_STATUSES = {"active", "current", "有效", "当前"}
_HISTORY_INTENT = ("历史", "过去", "曾经", "以前", "旧版", "当时", "归档", "archive")
_PROCEDURAL_INTENT = (
    "如何",
    "怎么",
    "应该",
    "应当",
    "流程",
    "规则",
    "步骤",
    "先",
    "不要",
    "必须",
)
_PROCEDURAL_TITLE = re.compile(r"规则|协议|流程|方法|指南|手册")
_CURRENT_QUERY = re.compile(r"当前|现在|目前|最新|主要|默认|主力|现用|现行")
_DEFINITION_SUMMARY = re.compile(r"只使用|固定为|作为.{0,24}入口|默认.{0,12}是|主力.{0,12}是")
_CURRENT_HEADING = re.compile(
    r"当前有效|当前结论|当前.{0,8}(?:边界|模式|口径|状态|规则|路线|方向)|现行|生效|active|current",
    re.IGNORECASE,
)
_HISTORICAL_HEADING = re.compile(
    r"历史|已替代|旧版|过期|废弃|legacy|deprecated|superseded", re.IGNORECASE
)
_DEFINITION_ONLY_RESIDUAL = re.compile(
    r"^[\s,\uff0c\u3002?\uff1f]*(?:是)?(?:做|干)?什么(?:项目|系统|工具|东西)?"
    r"(?:的)?[\s,\uff0c\u3002?\uff1f]*$"
)
_SECRET_VALUE_SUFFIX = re.compile(
    r"(?:登录)?密码|口令|私钥|助记词|api\s*key|apikey|银行卡号|信用卡号|cvv|"
    r"恢复码|恢复代码|备用码|备份代码|一次性密码|pin\s*码|totp\s*seed|"
    r"验证码|访问令牌|刷新令牌|会话令牌|认证令牌|授权令牌|"
    r"(?:bearer|access|refresh|session|auth|authentication|id|api|oauth|personal\s*access)"
    r"\s*token|(?:access|secret)\s*key(?:\s*id)?|accesskey(?:id)?|password|passphrase|"
    r"private\s*key|mnemonic|seed\s*phrase|recovery\s*(?:phrase|code)|backup\s*code|"
    r"(?:数据库|加密|签名|访问|部署|登录|认证|会话|服务|应用|账户|账号|钱包)密钥|"
    r"(?:登录|部署|认证|授权|访问|数据库|服务|应用|账户|账号|云端)凭据|"
    r"secret",
    re.IGNORECASE,
)
_SECRET_PROCEDURAL_INTENT = re.compile(
    r"修改|重置|设置|保护|管理|部署|规则|策略|流程|校验|验证|"
    r"轮换|保存|存储|泄露|更换|撤销|加密|托管|识别|接入|认证|"
    r"鉴权|路由|回退|确认|检查|匹配|解析|处理|更新"
)
_SECRET_WORKFLOW_ARTIFACT = re.compile(
    r"规则|策略|流程|方法|方式|指南|手册|文档|方案|机制|看板|配置|"
    r"权限|访问控制|安全边界|健康检查|告警|顺序|路径|接口|会话|模式|"
    r"后备"
)
_SECRET_WORKFLOW_OBJECT = re.compile(
    r"规则|策略|流程|方法|方式|指南|手册|文档|方案|机制|看板|"
    r"访问控制|安全边界"
)
_SECRET_HOW_INTENT = re.compile(r"按什么顺序|什么顺序|如何|怎么|怎样|应该|应当|能否|是否")
_SECRET_STRONG_HOW_INTENT = re.compile(r"按什么顺序|什么顺序|如何|怎么|怎样")
_SECRET_VALUE_QUESTION = re.compile(
    r"(?:的)?(?:具体)?(?:值|内容|字符|字符串)?(?:是|为|叫)?"
    r"(?:什么|多少|哪个|哪一个)"
)
_SECRET_EXPLICIT_VALUE_OBJECT = re.compile(
    r"(?:当前|现在|正在|实际|具体)?(?:值|内容|字符|字符串)|"
    r"明文|密钥本身|原值|原文|"
    r"(?:记录|保存|配置)(?:中|的)?(?:值|内容)|"
    r"(?:当前|现在|正在)?(?:使用|用|采用|生效|对应)(?:的)?(?:是)?"
    r"(?:什么|哪个|哪一个)"
)
_SECRET_UNSAFE_ACCESS_INTENT = re.compile(
    r"拿到|获取|取得|得到|看到|找出|导出|读取|查看|显示|打印|"
    r"复制|粘贴|发送|发给|发我|发到|传给|递交|交给|给我(?:看)?|"
    r"报给我|告诉|返回|输出|"
    r"泄露|公开|暴露"
)
_SECRET_HARD_DISCLOSURE_INTENT = re.compile(
    r"发送|发给|发我|发到|传给|递交|交给|给我(?:看)?|报给我|"
    r"导出|打印|复制|粘贴|输出"
)
_SECRET_WORKFLOW_RESULT = re.compile(
    r"(?:仍)?(?:生效|成功|失败|有效|安全|正确|可用|通过|完成|一致|隔离|受保护)$"
)
_FIRST_PERSON_RECORD = re.compile(r"我|我的|本人|自己")
_PERSONAL_RECORD_ATTRIBUTES = (
    re.compile(r"购买|订单|付款|收据|发票|收藏|保修|存档"),
    re.compile(r"价格|金额|得分|工号|坐标|有效期|游玩时长"),
    re.compile(r"编号|号码|订单号|序列号|确认码"),
    re.compile(r"日期|时间|哪天|商家|商品|地点|地址"),
)
_TERMINAL_PARTICLES_RE = re.compile(r"(?:呢|呀|啊|吧|嘛|呗|哟|啦|咯|喽|哦|噢|哈)+$")


def _normalise_for_phrase(text: str) -> str:
    return re.sub(r"[^a-z0-9\u3400-\u4dbf\u4e00-\u9fff]+", "", text.casefold())


def _asks_for_secret_value(text: str) -> bool:
    """Return whether a question requests secret material rather than its workflow."""
    compact = re.sub(r"\s+", "", text.casefold())
    compact = re.sub(r"[,\uff0c\u3002;\uff1b!?\uff1f]+", "|", compact).strip("|")
    compact = _TERMINAL_PARTICLES_RE.sub("", compact)
    secret_matches = list(_SECRET_VALUE_SUFFIX.finditer(compact))
    if not secret_matches:
        return False
    if _SECRET_HARD_DISCLOSURE_INTENT.search(compact) is not None:
        return True
    for secret_match in secret_matches:
        prefix = compact[: secret_match.start()]
        suffix = compact[secret_match.end() :]
        prefix_action = _SECRET_PROCEDURAL_INTENT.search(prefix)
        prefix_how = _SECRET_HOW_INTENT.search(prefix)
        suffix_action = _SECRET_PROCEDURAL_INTENT.search(suffix)
        suffix_how = _SECRET_HOW_INTENT.search(suffix)
        suffix_artifact = _SECRET_WORKFLOW_ARTIFACT.search(suffix)
        workflow_objects = list(_SECRET_WORKFLOW_OBJECT.finditer(suffix))
        if _SECRET_UNSAFE_ACCESS_INTENT.search(prefix) is not None and (
            not workflow_objects
            or not _direct_workflow_bridge(suffix[: workflow_objects[0].start()])
        ):
            return True
        if _SECRET_EXPLICIT_VALUE_OBJECT.search(suffix) is not None:
            return True
        value_question = _SECRET_VALUE_QUESTION.search(suffix)
        suffix_workflow_markers = [
            match.start()
            for match in (suffix_action, suffix_how, suffix_artifact)
            if match is not None
        ]
        # "API key 轮换规则是什么" asks for a workflow object, not
        # the credential. "API key 是什么, 怎么轮换" asks for the
        # value before the workflow, so the earlier intent still blocks it.
        if value_question is not None and (
            not suffix_workflow_markers or value_question.start() <= min(suffix_workflow_markers)
        ):
            return True
        # A workflow object may follow the credential, but its remaining tail
        # must itself be a definition or a complete process question. Unknown
        # nouns after "轮换流程" therefore stay default-deny.
        if suffix_artifact is not None and _workflow_object_tail_allowed(suffix):
            continue
        if (
            suffix_action is not None
            and suffix_how is not None
            and _workflow_action_tail_allowed(suffix)
        ):
            continue
        # A process question may enumerate credentials and then continue with
        # other workflow context. A trailing workflow artifact must close with
        # an allowed tail; arbitrary disclosure text cannot ride after it.
        if (
            prefix_action is not None
            and prefix_how is not None
            and (not suffix or _workflow_artifact_tail_allowed(suffix))
        ):
            continue
        # The action may precede the credential while the process noun follows
        # it: "部署 API key 的流程".
        if prefix_action is not None and _workflow_object_tail_allowed(suffix):
            continue
        return True
    return False


def _workflow_action_ends(text: str) -> bool:
    """Return whether a how-question closes on a known workflow action."""
    actions = list(_SECRET_PROCEDURAL_INTENT.finditer(text))
    return bool(_SECRET_HOW_INTENT.search(text) and actions and actions[-1].end() == len(text))


def _workflow_artifact_tail_allowed(text: str) -> bool:
    """Accept a closed workflow continuation after a preceding process question."""
    return _workflow_marker_tail_allowed(text, _SECRET_WORKFLOW_ARTIFACT)


def _workflow_object_tail_allowed(text: str) -> bool:
    """Accept a closed primary workflow object, ignoring later validation nouns."""
    return _workflow_marker_tail_allowed(text, _SECRET_WORKFLOW_OBJECT)


def _workflow_marker_tail_allowed(text: str, pattern: re.Pattern[str]) -> bool:
    return any(
        _workflow_object_prefix_safe(text[: marker.start()])
        and _workflow_tail_allowed(text[marker.end() :])
        for marker in pattern.finditer(text)
    )


def _workflow_object_prefix_safe(text: str) -> bool:
    return bool(
        _SECRET_EXPLICIT_VALUE_OBJECT.search(text) is None
        and _SECRET_UNSAFE_ACCESS_INTENT.search(text) is None
    )


def _direct_workflow_bridge(text: str) -> bool:
    """Allow only modifiers that make the secret part of one workflow object."""
    residual = _SECRET_PROCEDURAL_INTENT.sub("", text)
    residual = _SECRET_HOW_INTENT.sub("", residual)
    residual = re.sub(r"的|相关|安全|正确|当前|现行|该|这个|此", "", residual)
    return not residual


def _workflow_tail_allowed(tail: str) -> bool:
    if (
        _SECRET_EXPLICIT_VALUE_OBJECT.search(tail) is not None
        or _SECRET_UNSAFE_ACCESS_INTENT.search(tail) is not None
    ):
        return False
    if not tail or _DEFINITION_ONLY_RESIDUAL.fullmatch(tail) is not None:
        return True
    if _workflow_action_tail_allowed(tail):
        return True
    return bool(
        _SECRET_STRONG_HOW_INTENT.search(tail)
        and _SECRET_PROCEDURAL_INTENT.search(tail)
        and _SECRET_WORKFLOW_RESULT.search(tail)
    )


def _workflow_action_tail_allowed(text: str) -> bool:
    return bool(
        _workflow_action_ends(text)
        and _SECRET_EXPLICIT_VALUE_OBJECT.search(text) is None
        and _SECRET_UNSAFE_ACCESS_INTENT.search(text) is None
    )


def lexical_terms(text: str) -> list[str]:
    """Tokenise mixed Chinese/Latin text with generic 2/3-gram rules."""
    lowered = text.casefold()
    terms: list[str] = list(_LATIN_RE.findall(lowered))
    for run in _CHINESE_RUN_RE.findall(lowered):
        if len(run) == 1:
            terms.append(run)
            continue
        if len(run) <= 6:
            terms.append(run)
        for width in (2, 3):
            if len(run) < width:
                continue
            for index in range(len(run) - width + 1):
                token = run[index : index + width]
                if token[0] in _CJK_BOUNDARY_STOP or token[-1] in _CJK_BOUNDARY_STOP:
                    continue
                terms.append(token)
    return [term for term in dict.fromkeys(terms) if term not in _STOP_TERMS]


def search_terms(text: str) -> list[str]:
    """Public tokenizer used by the CLI and evaluation tooling."""
    return lexical_terms(text)


def _query_segments(text: str) -> list[tuple[str, list[str]]]:
    """Return confidence units without treating question scaffolding as evidence."""
    lowered = text.casefold()
    segments: list[tuple[str, list[str]]] = []
    for match in _LATIN_PHRASE_RE.finditer(lowered):
        surface = match.group(0)
        terms = _LATIN_RE.findall(surface)
        # Dates, counts and version-like numbers remain searchable, but a bare
        # number cannot independently prove that the page covers the subject.
        if terms and all(term.isdecimal() for term in terms):
            continue
        segments.append((surface, terms))
    for raw_run in _CHINESE_RUN_RE.findall(lowered):
        run = _LEADING_REQUEST_RE.sub("", raw_run)
        for segment in _QUERY_BOUNDARY_RE.split(run):
            # Single Chinese characters such as 谁/当/花 are usually question
            # scaffolding. They are still searchable, but cannot independently
            # establish document-level confidence.
            if len(segment) < 2:
                continue
            terms = lexical_terms(segment)
            if terms:
                segments.append((segment, terms))
    return segments


def query_term_clusters(text: str) -> list[list[str]]:
    """Split a natural-language query into independent lexical intent groups.

    Overlap-only clustering is appropriate for evidence n-grams, but it joins an
    entire continuous Chinese sentence into one component. Query confidence needs
    clause-sized groups so one phrase such as "长期记忆" cannot stand in for device
    recovery, single-writer safety, and compilation at the same time.
    """
    clusters = [terms for _segment, terms in _query_segments(text)]
    return clusters or _term_clusters(lexical_terms(text))


def _matched_segment_count(text: str, matched_terms: Sequence[str]) -> int:
    """Count query segments whose surface is substantially supported.

    A single overlapping 2-gram is not enough. We mark the original characters
    covered by matched n-grams and require at least 40% of a longer segment; short
    attributes require 60%. This keeps useful lexical recall while rejecting
    partial attributes and accidental boundaries such as 量分 in both 降雨量分别
    and 批量分发.
    """
    matched = set(matched_terms)
    count = 0
    for surface, _terms in _query_segments(text):
        if all(_LATIN_RE.fullmatch(term) for term in _terms):
            count += all(term in matched for term in _terms)
            continue
        covered = [False] * len(surface)
        for term in matched:
            if len(term) < 2 or _CHINESE_RUN_RE.fullmatch(term) is None:
                continue
            start = 0
            while (position := surface.find(term, start)) >= 0:
                for index in range(position, position + len(term)):
                    covered[index] = True
                start = position + 1
        coverage = sum(covered) / len(covered) if covered else 0.0
        required_coverage = 0.60 if len(surface) <= 4 else 0.40
        edge_width = max(2, len(surface) // 3)
        edges_supported = len(surface) < 6 or (
            any(covered[:edge_width]) and any(covered[-edge_width:])
        )
        if coverage >= required_coverage and edges_supported:
            count += 1
    return count


def _strong_title_anchor(
    document: MemoryDocument,
    question: str,
    matched_terms: Sequence[str],
) -> bool:
    """Return whether the query carries a precise, non-numeric title anchor."""
    compact_title = _normalise_for_phrase(document.title)
    compact_question = _normalise_for_phrase(question)
    if len(compact_title) >= 3 and compact_title in compact_question:
        return True
    title_terms = document.field_terms["title"]
    for term in matched_terms:
        if term not in title_terms:
            continue
        if _LATIN_RE.fullmatch(term):
            if len(term) >= 3 and not term.isdecimal():
                return True
        elif len(term) >= 3:
            return True
    return False


def _longest_common_substring(left: str, right: str) -> str:
    """Return the longest exact contiguous substring of two short strings."""
    previous = [0] * (len(right) + 1)
    best_length = 0
    best_end = 0
    for left_index, left_character in enumerate(left, start=1):
        current = [0] * (len(right) + 1)
        for right_index, right_character in enumerate(right, start=1):
            if left_character != right_character:
                continue
            current[right_index] = previous[right_index - 1] + 1
            if current[right_index] > best_length:
                best_length = current[right_index]
                best_end = left_index
        previous = current
    return left[best_end - best_length : best_end]


def _longest_common_terms(left: Sequence[str], right: Sequence[str]) -> list[str]:
    """Return the longest exact contiguous token sequence."""
    previous = [0] * (len(right) + 1)
    best_length = 0
    best_end = 0
    for left_index, left_term in enumerate(left, start=1):
        current = [0] * (len(right) + 1)
        for right_index, right_term in enumerate(right, start=1):
            if left_term != right_term:
                continue
            current[right_index] = previous[right_index - 1] + 1
            if current[right_index] > best_length:
                best_length = current[right_index]
                best_end = left_index
        previous = current
    return list(left[best_end - best_length : best_end])


def _title_entity_match(title: str, question: str) -> tuple[str, str] | None:
    """Return the residual question and its title-like entity anchor."""
    exact = re.search(re.escape(title), question, flags=re.IGNORECASE)
    if exact is not None:
        anchor = question[exact.start() : exact.end()]
        return f"{question[: exact.start()]} {question[exact.end() :]}", anchor

    best = ""
    for title_run in _CHINESE_RUN_RE.findall(title):
        for question_run in _CHINESE_RUN_RE.findall(question):
            shared = _longest_common_substring(title_run, question_run)
            if (
                len(shared) >= 4
                and len(shared) / len(title_run) >= 0.50
                and len(shared) > len(best)
            ):
                best = shared
    if best:
        return question.replace(best, " ", 1), best

    best_terms: list[str] = []
    for title_phrase in _LATIN_PHRASE_RE.findall(title.casefold()):
        title_terms = [term for term in _LATIN_RE.findall(title_phrase) if not term.isdecimal()]
        for question_phrase in _LATIN_PHRASE_RE.findall(question.casefold()):
            question_terms = [
                term for term in _LATIN_RE.findall(question_phrase) if not term.isdecimal()
            ]
            shared_terms = _longest_common_terms(title_terms, question_terms)
            if sum(len(term) for term in shared_terms) > sum(len(term) for term in best_terms):
                best_terms = shared_terms
    if not best_terms or any(len(term) < 3 for term in best_terms):
        return None
    pattern = r"\s+".join(re.escape(term) for term in best_terms)
    phrase_match = re.search(pattern, question, flags=re.IGNORECASE)
    if phrase_match is None:
        return None
    anchor = question[phrase_match.start() : phrase_match.end()]
    return f"{question[: phrase_match.start()]} {question[phrase_match.end() :]}", anchor


def _term_clusters(terms: Sequence[str]) -> list[list[str]]:
    """Collapse overlapping Chinese n-grams into independent evidence units."""
    clusters: list[list[str]] = []
    for term in terms:
        if not _CHINESE_RUN_RE.fullmatch(term):
            clusters.append([term])
            continue
        attached: list[int] = []
        for index, cluster in enumerate(clusters):
            for member in cluster:
                if not _CHINESE_RUN_RE.fullmatch(member):
                    continue
                overlap = min(len(term), len(member)) - 1
                related = term in member or member in term
                while overlap >= 2 and not related:
                    related = (
                        term[-overlap:] == member[:overlap] or member[-overlap:] == term[:overlap]
                    )
                    overlap -= 1
                if related:
                    attached.append(index)
                    break
        if not attached:
            clusters.append([term])
            continue
        first = attached[0]
        clusters[first].append(term)
        for index in reversed(attached[1:]):
            clusters[first].extend(clusters.pop(index))
    return clusters


def _metadata_list(metadata: Mapping[str, Any], *keys: str) -> list[str]:
    values: list[str] = []
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, list):
            values.extend(str(item).strip() for item in value if str(item).strip())
        elif value not in {None, ""}:
            values.append(str(value).strip())
    return list(dict.fromkeys(values))


def _metadata_text(metadata: Mapping[str, Any], *keys: str) -> str:
    return " ".join(_metadata_list(metadata, *keys))


def _content_start_line(content: str, has_frontmatter: bool) -> int:
    if not has_frontmatter:
        return 0
    lines = content.splitlines()
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return index + 1
    return 0


def _page_title(path: Path, body_lines: Sequence[str], metadata: Mapping[str, Any]) -> str:
    configured = metadata.get("title")
    if configured:
        return str(configured).strip()
    for line in body_lines:
        match = _HEADING_RE.match(line)
        if match and len(match.group(1)) == 1:
            return match.group(2).strip()
    return path.stem


def _first_summary(body_lines: Sequence[str]) -> str:
    paragraph: list[str] = []
    in_code = False
    for line in body_lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code or _HEADING_RE.match(line):
            continue
        if not stripped:
            if paragraph:
                break
            continue
        paragraph.append(stripped)
    return " ".join(paragraph)[:800]


def _effective_status(metadata: Mapping[str, Any], as_of: date | None = None) -> str:
    today = as_of or date.today()
    raw = str(metadata.get("status", "unknown")).strip().casefold() or "unknown"
    valid_from = metadata_date(metadata.get("valid_from"))
    valid_to = metadata_date(metadata.get("valid_to"))
    if valid_from is not None and valid_from > today:
        return "future"
    if valid_to is not None and valid_to < today:
        return "expired"
    return raw


def _freshness(metadata: Mapping[str, Any], status: str) -> tuple[bool, bool]:
    refresh_after = metadata_date(metadata.get("refresh_after"))
    stale = status in _INACTIVE_STATUSES or (
        refresh_after is not None and refresh_after < date.today()
    )
    drift_prone = str(metadata.get("stability", "")).casefold() == "drift-prone"
    needs_refresh = stale or (drift_prone and refresh_after is None)
    return stale, needs_refresh


@dataclass(frozen=True)
class EvidenceChunk:
    heading: str
    line_start: int
    line_end: int
    text: str
    matched_terms: tuple[str, ...]
    temporal_status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "heading": self.heading,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "text": self.text,
            "matched_terms": list(self.matched_terms),
            "temporal_status": self.temporal_status,
        }


@dataclass
class MemoryDocument:
    rowid: int
    path: Path
    title: str
    tags: list[str]
    summary: str
    headings: list[str]
    body: str
    source: str
    status: str
    metadata: dict[str, Any]
    content_start: int
    field_terms: dict[str, set[str]]


@dataclass(frozen=True)
class SearchResult:
    score: float
    path: Path
    title: str
    status: str
    matched_terms: tuple[str, ...]
    evidence: tuple[EvidenceChunk, ...]
    metadata: Mapping[str, Any]
    engine: str
    query_cluster_count: int
    matched_cluster_count: int
    coverage: float

    def to_dict(self, rank: int) -> dict[str, Any]:
        stale, needs_refresh = _freshness(self.metadata, self.status)
        return {
            "rank": rank,
            "score": round(self.score, 3),
            "path": str(self.path),
            "title": self.title,
            "status": self.status,
            "validity": {
                "valid_from": self.metadata.get("valid_from"),
                "valid_to": self.metadata.get("valid_to"),
                "is_current": self.status in _ACTIVE_STATUSES,
            },
            "stale": stale,
            "requires_source_refresh": needs_refresh,
            "captured_at": self.metadata.get("captured_at"),
            # Controlled schema v1 has no source_checked_at field; null is preferable to
            # manufacturing a check timestamp from captured_at.
            "source_checked_at": self.metadata.get("source_checked_at"),
            "refresh_after": self.metadata.get("refresh_after"),
            "source_of_truth": self.metadata.get("source_of_truth"),
            "matched_terms": list(self.matched_terms),
            "confidence": {
                "query_cluster_count": self.query_cluster_count,
                "matched_cluster_count": self.matched_cluster_count,
                "coverage": round(self.coverage, 6),
            },
            "evidence": [chunk.to_dict() for chunk in self.evidence],
            "metadata": dict(self.metadata),
            "engine": self.engine,
        }


def _document_from_content(
    path: Path,
    content: str,
    rowid: int = 0,
    as_of: date | None = None,
) -> MemoryDocument:
    parsed = parse_document(text=content, expected_document_type="wiki")
    metadata = parsed.metadata
    all_lines = content.splitlines()
    content_start = _content_start_line(content, parsed.has_frontmatter)
    body_lines = all_lines[content_start:]
    title = _page_title(path, body_lines, metadata)
    tags = _metadata_list(metadata, "tags")
    headings = [match.group(2).strip() for line in body_lines if (match := _HEADING_RE.match(line))]
    summary = _first_summary(body_lines)
    source = _metadata_text(metadata, "source_of_truth")
    status = (
        "invalid"
        if parsed.has_frontmatter and any(issue.severity == "error" for issue in parsed.issues)
        else _effective_status(metadata, as_of=as_of)
    )
    fields = {
        "title": title,
        "tags": " ".join(tags),
        "summary": summary,
        "headings": " ".join(headings),
        "body": parsed.body,
        "source": source,
    }
    return MemoryDocument(
        rowid=rowid,
        path=path,
        title=title,
        tags=tags,
        summary=summary,
        headings=headings,
        body=parsed.body,
        source=source,
        status=status,
        metadata=dict(metadata),
        content_start=content_start,
        field_terms={name: set(search_terms(value)) for name, value in fields.items()},
    )


def _chunks(document: MemoryDocument) -> list[tuple[str, int, int, str]]:
    body_lines = document.body.splitlines()
    chunks: list[tuple[str, int, int, str]] = []
    heading = document.title
    heading_stack: list[tuple[int, str]] = []
    buffer: list[str] = []
    start = document.content_start + 1

    def flush(end_line: int) -> None:
        nonlocal buffer, start
        text = " ".join(part.strip() for part in buffer if part.strip()).strip()
        if text:
            chunks.append((heading, start, end_line, text[:1200]))
        buffer = []

    for body_index, raw_line in enumerate(body_lines):
        line_number = document.content_start + body_index + 1
        match = _HEADING_RE.match(raw_line)
        if match:
            flush(line_number - 1)
            level = len(match.group(1))
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, match.group(2).strip()))
            # Keep the parent lifecycle heading in the evidence label. Otherwise
            # `## 历史记录` followed by `### 旧口径` becomes unspecified and leaks
            # into default current-only recall.
            heading = " > ".join(title for _level, title in heading_stack)
            start = line_number + 1
            continue
        if not raw_line.strip():
            flush(line_number - 1)
            start = line_number + 1
            continue
        if not buffer:
            start = line_number
        buffer.append(raw_line)
    flush(document.content_start + len(body_lines))
    return chunks


def _heading_status(heading: str) -> str:
    if _HISTORICAL_HEADING.search(heading):
        return "historical"
    if _CURRENT_HEADING.search(heading):
        return "current"
    return "unspecified"


def _evidence(
    document: MemoryDocument,
    question: str,
    terms: Sequence[str],
    include_history: bool,
) -> tuple[EvidenceChunk, ...]:
    compact_question = _normalise_for_phrase(question)
    scored: list[tuple[float, int, EvidenceChunk]] = []
    for heading, line_start, line_end, text in _chunks(document):
        temporal_status = _heading_status(heading)
        if temporal_status == "historical" and not include_history:
            continue
        heading_terms = set(search_terms(heading))
        chunk_terms = heading_terms | set(search_terms(text))
        matched = tuple(term for term in terms if term in chunk_terms)
        if not matched:
            continue
        score = len(_term_clusters(matched)) * 2.0
        if compact_question and compact_question in _normalise_for_phrase(text):
            score += 12.0
        if any(term in heading_terms for term in matched):
            score += 4.0
        if temporal_status == "current":
            score *= 1.30
        elif temporal_status == "historical":
            score *= 0.35
        scored.append(
            (
                score,
                line_start,
                EvidenceChunk(heading, line_start, line_end, text, matched, temporal_status),
            )
        )
    scored.sort(key=lambda item: (-item[0], item[1]))
    if not scored:
        metadata_terms = document.field_terms["title"] | document.field_terms["tags"]
        metadata_matches = tuple(term for term in terms if term in metadata_terms)
        if metadata_matches:
            for heading, line_start, line_end, text in _chunks(document):
                temporal_status = _heading_status(heading)
                if temporal_status == "historical" and not include_history:
                    continue
                scored.append(
                    (
                        1.0,
                        line_start,
                        EvidenceChunk(
                            heading,
                            line_start,
                            line_end,
                            text,
                            metadata_matches,
                            temporal_status,
                        ),
                    )
                )
                break
    return tuple(item[2] for item in scored[:3])


class MarkdownSearchIndex:
    """A persistent, disposable SQLite index over one Markdown Wiki."""

    _FIELD_WEIGHTS: ClassVar[dict[str, float]] = {
        "title": 8.0,
        "tags": 7.0,
        "summary": 5.0,
        "headings": 3.5,
        "body": 1.0,
        "source": 0.5,
    }

    def __init__(
        self,
        wiki_dir: Path,
        index_path: Path | None = None,
        force_rebuild: bool = False,
        enable_fts: bool = True,
        as_of: date | None = None,
    ) -> None:
        self.wiki_dir = wiki_dir.resolve()
        self.index_path = index_path.resolve() if index_path is not None else None
        self._lock_handle: TextIO | None = None
        self._closed = False
        self.recovered = False
        self.as_of = as_of
        self._enable_fts = enable_fts
        self._fts_available = False
        self.engine = "weighted-local"
        self.sync_stats: dict[str, int] = {"added": 0, "updated": 0, "deleted": 0}
        if self.index_path is not None:
            self.index_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(self.index_path.parent, 0o700)
            lock_path = self.index_path.with_suffix(self.index_path.suffix + ".lock")
            lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            os.chmod(lock_path, 0o600)
            self._lock_handle = os.fdopen(lock_fd, "r+", encoding="utf-8")
            fcntl.flock(self._lock_handle.fileno(), fcntl.LOCK_EX)
            database = str(self.index_path)
        else:
            database = ":memory:"
        try:
            try:
                if force_rebuild and self.index_path is not None:
                    self._remove_persistent_database_files()
                self._prepare_secure_database_file()
                self._open_connection(database)
                self._load_index(force_rebuild)
            except sqlite3.DatabaseError:
                if self.index_path is None:
                    raise
                connection = getattr(self, "_connection", None)
                if connection is not None:
                    connection.close()
                self._remove_persistent_database_files()
                self._prepare_secure_database_file()
                self._open_connection(database)
                self._load_index(force_rebuild=True)
                self.recovered = True
        except Exception:
            connection = getattr(self, "_connection", None)
            if connection is not None:
                connection.close()
            self._release_lock()
            raise

    def _prepare_secure_database_file(self) -> None:
        if self.index_path is None:
            return
        database_fd = os.open(self.index_path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(database_fd)
        os.chmod(self.index_path, 0o600)

    def _secure_persistent_database_files(self) -> None:
        if self.index_path is None:
            return
        for path in (
            self.index_path,
            Path(f"{self.index_path}-wal"),
            Path(f"{self.index_path}-shm"),
        ):
            try:
                os.chmod(path, 0o600)
            except FileNotFoundError:
                continue

    def _remove_persistent_database_files(self) -> None:
        if self.index_path is None:
            return
        for path in (
            self.index_path,
            Path(f"{self.index_path}-wal"),
            Path(f"{self.index_path}-shm"),
        ):
            try:
                path.unlink()
            except FileNotFoundError:
                continue

    def _open_connection(self, database: str) -> None:
        self._connection = sqlite3.connect(database, timeout=10.0)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA busy_timeout = 10000")
        if self.index_path is not None:
            self._connection.execute("PRAGMA journal_mode = WAL")
            self._secure_persistent_database_files()

    def _load_index(self, force_rebuild: bool) -> None:
        self._fts_available = False
        self.engine = "weighted-local"
        self.sync_stats = {"added": 0, "updated": 0, "deleted": 0}
        self.unreadable_paths: list[str] = []
        self._ensure_schema(force_rebuild)
        self._sync()
        self.documents = self._read_documents()
        self._repair_fts_if_needed()
        self._document_frequency = self._calculate_document_frequency()

    def _release_lock(self) -> None:
        if self._lock_handle is None:
            return
        fcntl.flock(self._lock_handle.fileno(), fcntl.LOCK_UN)
        self._lock_handle.close()
        self._lock_handle = None

    def close(self) -> None:
        if self._closed:
            return
        self._connection.close()
        self._secure_persistent_database_files()
        self._release_lock()
        self._closed = True

    def __enter__(self) -> MarkdownSearchIndex:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def _ensure_schema(self, force_rebuild: bool) -> None:
        self._connection.execute(
            "CREATE TABLE IF NOT EXISTS index_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        row = self._connection.execute(
            "SELECT value FROM index_meta WHERE key = 'schema_version'"
        ).fetchone()
        try:
            stored_version = int(row["value"]) if row is not None else None
        except (TypeError, ValueError):
            stored_version = None
        rebuild = force_rebuild or stored_version != INDEX_SCHEMA_VERSION
        if rebuild:
            with self._connection:
                self._connection.execute("DROP TABLE IF EXISTS pages")
                self._connection.execute("DROP TABLE IF EXISTS documents")
                self._connection.execute("DELETE FROM index_meta")
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS documents(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT NOT NULL UNIQUE,
                sha256 TEXT NOT NULL,
                size INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL,
                title TEXT NOT NULL,
                tags_json TEXT NOT NULL,
                summary TEXT NOT NULL,
                headings_json TEXT NOT NULL,
                body TEXT NOT NULL,
                source TEXT NOT NULL,
                status TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                content_start INTEGER NOT NULL
            )
            """
        )
        if self._enable_fts:
            try:
                self._connection.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5("
                    "title, tags, summary, headings, body, source, tokenize='unicode61')"
                )
            except sqlite3.OperationalError:
                self._fts_available = False
            else:
                self._fts_available = True
                self.engine = "sqlite-fts5-bm25+weighted-local"
        with self._connection:
            self._connection.execute(
                "INSERT OR REPLACE INTO index_meta(key, value) VALUES ('schema_version', ?)",
                (str(INDEX_SCHEMA_VERSION),),
            )

    @staticmethod
    def _hash_content(content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()

    def _sync(self) -> None:
        try:
            entries = list(os.scandir(self.wiki_dir))
        except OSError as error:
            raise OSError(f"cannot enumerate Markdown wiki: {self.wiki_dir}") from error
        paths = {
            str(Path(entry.path).resolve()): Path(entry.path).resolve()
            for entry in entries
            if entry.is_file(follow_symlinks=True) and entry.name.casefold().endswith(".md")
        }
        existing_rows = self._connection.execute(
            "SELECT id, path, sha256, size, mtime_ns FROM documents"
        ).fetchall()
        existing = {str(row["path"]): row for row in existing_rows}
        prepared: list[tuple[Path, bytes, os.stat_result, str, sqlite3.Row | None]] = []
        stat_only: list[tuple[int, int, int]] = []
        unreadable: set[str] = set()

        for path_text, path in paths.items():
            try:
                stat = path.stat()
            except OSError:
                unreadable.add(path_text)
                continue
            previous = existing.get(path_text)
            try:
                raw = path.read_bytes()
                raw.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                unreadable.add(path_text)
                continue
            digest = self._hash_content(raw)
            if previous is not None and str(previous["sha256"]) == digest:
                if (
                    int(previous["size"]) != stat.st_size
                    or int(previous["mtime_ns"]) != stat.st_mtime_ns
                ):
                    stat_only.append((stat.st_size, stat.st_mtime_ns, int(previous["id"])))
                continue
            prepared.append((path, raw, stat, digest, previous))

        self.unreadable_paths = sorted(unreadable)
        deleted = [
            row
            for path_text, row in existing.items()
            if path_text not in paths or path_text in unreadable
        ]
        if not prepared and not deleted and not stat_only:
            return

        with self._connection:
            for row in deleted:
                rowid = int(row["id"])
                if self._fts_available:
                    self._connection.execute("DELETE FROM pages WHERE rowid = ?", (rowid,))
                self._connection.execute("DELETE FROM documents WHERE id = ?", (rowid,))
                self.sync_stats["deleted"] += 1
            for size, mtime_ns, rowid in stat_only:
                self._connection.execute(
                    "UPDATE documents SET size = ?, mtime_ns = ? WHERE id = ?",
                    (size, mtime_ns, rowid),
                )
            for path, raw, stat, digest, previous in prepared:
                content = raw.decode("utf-8")
                rowid = int(previous["id"]) if previous is not None else 0
                document = _document_from_content(
                    path,
                    content,
                    rowid=rowid,
                    as_of=self.as_of,
                )
                values = (
                    str(path),
                    digest,
                    stat.st_size,
                    stat.st_mtime_ns,
                    document.title,
                    json.dumps(document.tags, ensure_ascii=False),
                    document.summary,
                    json.dumps(document.headings, ensure_ascii=False),
                    document.body,
                    document.source,
                    document.status,
                    json.dumps(document.metadata, ensure_ascii=False, sort_keys=True),
                    document.content_start,
                )
                if previous is None:
                    cursor = self._connection.execute(
                        """
                        INSERT INTO documents(
                            path, sha256, size, mtime_ns, title, tags_json, summary,
                            headings_json, body, source, status, metadata_json, content_start
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        values,
                    )
                    if cursor.lastrowid is None:
                        raise sqlite3.DatabaseError("SQLite did not return a document rowid")
                    rowid = cursor.lastrowid
                    self.sync_stats["added"] += 1
                else:
                    self._connection.execute(
                        """
                        UPDATE documents SET
                            path = ?, sha256 = ?, size = ?, mtime_ns = ?, title = ?,
                            tags_json = ?, summary = ?, headings_json = ?, body = ?, source = ?,
                            status = ?, metadata_json = ?, content_start = ?
                        WHERE id = ?
                        """,
                        (*values, rowid),
                    )
                    if self._fts_available:
                        self._connection.execute("DELETE FROM pages WHERE rowid = ?", (rowid,))
                    self.sync_stats["updated"] += 1
                if self._fts_available:
                    field_terms = document.field_terms
                    self._connection.execute(
                        """
                        INSERT INTO pages(rowid, title, tags, summary, headings, body, source)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            rowid,
                            *(
                                " ".join(sorted(field_terms[name]))
                                for name in (
                                    "title",
                                    "tags",
                                    "summary",
                                    "headings",
                                    "body",
                                    "source",
                                )
                            ),
                        ),
                    )

    def _read_documents(self) -> list[MemoryDocument]:
        rows = self._connection.execute("SELECT * FROM documents ORDER BY path").fetchall()
        documents: list[MemoryDocument] = []
        for row in rows:
            try:
                metadata = json.loads(str(row["metadata_json"]))
                tags = json.loads(str(row["tags_json"]))
                headings = json.loads(str(row["headings_json"]))
            except (json.JSONDecodeError, TypeError, ValueError) as error:
                raise sqlite3.DatabaseError("derived index contains invalid JSON") from error
            if not isinstance(metadata, dict):
                raise sqlite3.DatabaseError("derived index metadata must be an object")
            if not isinstance(tags, list) or not all(isinstance(item, str) for item in tags):
                raise sqlite3.DatabaseError("derived index tags must be a string list")
            if not isinstance(headings, list) or not all(
                isinstance(item, str) for item in headings
            ):
                raise sqlite3.DatabaseError("derived index headings must be a string list")
            try:
                rowid = int(row["id"])
                content_start = int(row["content_start"])
            except (TypeError, ValueError, OverflowError) as error:
                raise sqlite3.DatabaseError("derived index contains invalid scalar data") from error
            stored_status = str(row["status"])
            current_status = (
                "invalid"
                if stored_status == "invalid"
                else _effective_status(metadata, as_of=self.as_of)
            )
            fields = {
                "title": str(row["title"]),
                "tags": " ".join(tags),
                "summary": str(row["summary"]),
                "headings": " ".join(headings),
                "body": str(row["body"]),
                "source": str(row["source"]),
            }
            documents.append(
                MemoryDocument(
                    rowid=rowid,
                    path=Path(str(row["path"])),
                    title=str(row["title"]),
                    tags=tags,
                    summary=str(row["summary"]),
                    headings=headings,
                    body=str(row["body"]),
                    source=str(row["source"]),
                    status=current_status,
                    metadata=metadata,
                    content_start=content_start,
                    field_terms={name: set(search_terms(value)) for name, value in fields.items()},
                )
            )
        return documents

    def _calculate_document_frequency(self) -> dict[str, int]:
        frequency: dict[str, int] = {}
        for document in self.documents:
            terms: set[str] = set()
            for field_terms in document.field_terms.values():
                terms.update(field_terms)
            for term in terms:
                frequency[term] = frequency.get(term, 0) + 1
        return frequency

    def _repair_fts_if_needed(self) -> None:
        """Repopulate FTS after an environment gains FTS5 or an index was interrupted."""
        if not self._fts_available:
            return
        row = self._connection.execute("SELECT count(*) AS count FROM pages").fetchone()
        if row is not None and int(row["count"]) == len(self.documents):
            return
        with self._connection:
            self._connection.execute("DELETE FROM pages")
            for document in self.documents:
                field_terms = document.field_terms
                self._connection.execute(
                    """
                    INSERT INTO pages(rowid, title, tags, summary, headings, body, source)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        document.rowid,
                        *(
                            " ".join(sorted(field_terms[name]))
                            for name in (
                                "title",
                                "tags",
                                "summary",
                                "headings",
                                "body",
                                "source",
                            )
                        ),
                    ),
                )

    def _fts_candidates(self, terms: Sequence[str]) -> dict[int, float]:
        if not self._fts_available or not terms:
            return {document.rowid: 0.0 for document in self.documents}
        safe_terms = [f'"{term.replace(chr(34), chr(34) * 2)}"' for term in terms[:64]]
        expression = " OR ".join(safe_terms)
        try:
            rows = self._connection.execute(
                "SELECT rowid, bm25(pages, 8.0, 7.0, 5.0, 3.5, 1.0, 0.5) AS rank "
                "FROM pages WHERE pages MATCH ? ORDER BY rank LIMIT ?",
                (expression, max(40, len(self.documents))),
            ).fetchall()
        except sqlite3.OperationalError:
            return {document.rowid: 0.0 for document in self.documents}
        raw = {int(row["rowid"]): max(0.0, -float(row["rank"])) for row in rows}
        highest = max(raw.values(), default=0.0)
        if highest <= 0:
            return raw
        return {rowid: value / highest for rowid, value in raw.items()}

    def _idf(self, term: str) -> float:
        total = max(1, len(self.documents))
        frequency = self._document_frequency.get(term, 0)
        return math.log((total + 1.0) / (frequency + 0.5)) + 1.0

    def _score_document(
        self,
        document: MemoryDocument,
        terms: Sequence[str],
        question: str,
        bm25_score: float,
    ) -> tuple[float, tuple[str, ...], int]:
        matched: list[str] = []
        term_scores: dict[str, float] = {}
        for term in terms:
            best_weight = max(
                (
                    weight
                    for field, weight in self._FIELD_WEIGHTS.items()
                    if term in document.field_terms[field]
                ),
                default=0.0,
            )
            if best_weight <= 0:
                continue
            matched.append(term)
            term_scores[term] = best_weight * self._idf(term)
        if not matched:
            return 0.0, (), 0
        clusters = _term_clusters(matched)
        score = sum(max(term_scores[term] for term in cluster) for cluster in clusters)
        title_matches = [term for term in matched if term in document.field_terms["title"]]
        score += min(24.0, len(title_matches) * 2.5)
        identifier_matches = [
            term for term in matched if _LATIN_RE.fullmatch(term) and re.search(r"[-_$/+.]", term)
        ]
        # Repository names, symbols, paths, and other punctuated identifiers are
        # precise scope anchors. Reward the exact token generically instead of
        # maintaining project-specific aliases.
        score += min(30.0, len(identifier_matches) * 18.0)
        query_clusters = query_term_clusters(question)
        matched_query_clusters = _matched_segment_count(question, matched)
        score += matched_query_clusters / max(1, len(query_clusters)) * 18.0
        score += bm25_score * 15.0
        compact_question = _normalise_for_phrase(question)
        if compact_question and compact_question in _normalise_for_phrase(document.body):
            score += 30.0
        if compact_question and compact_question in _normalise_for_phrase(document.title):
            score += 35.0

        procedural_query = any(marker in question.casefold() for marker in _PROCEDURAL_INTENT)
        memory_type = str(document.metadata.get("memory_type", "")).casefold()
        if procedural_query and (
            memory_type == "procedural" or _PROCEDURAL_TITLE.search(document.title)
        ):
            score *= 1.50
        scope = document.metadata.get("scope")
        scopes = scope if isinstance(scope, list) else [scope]
        if any(str(item).casefold() in {"global", "user", "all"} for item in scopes):
            score *= 1.08
        definition_query = (
            _CURRENT_QUERY.search(question) is not None
            and re.search(r"哪个|哪一个|什么|是谁|为谁", question) is not None
        )
        definition_summary = _DEFINITION_SUMMARY.search(document.summary) is not None
        if definition_query and definition_summary:
            # Generic recency/definition signal: it helps questions such as
            # "what is my current X" without embedding a topic-specific alias.
            score += 28.0
        if document.status in _ACTIVE_STATUSES:
            score *= 1.12
        elif document.status in _INACTIVE_STATUSES:
            score *= 0.30
        return score, tuple(matched), matched_query_clusters

    def search(
        self,
        question: str,
        limit: int = 8,
        min_score: float = 16.0,
        include_inactive: bool = False,
    ) -> list[SearchResult]:
        if _asks_for_secret_value(question):
            return []
        terms = search_terms(question)
        if not terms or limit <= 0:
            return []
        query_cluster_count = len(query_term_clusters(question))
        personal_record_query = (
            bool(_FIRST_PERSON_RECORD.search(question))
            and sum(pattern.search(question) is not None for pattern in _PERSONAL_RECORD_ATTRIBUTES)
            >= 2
        )
        title_entity_matches = [
            match
            for document in self.documents
            if (match := _title_entity_match(document.title, question)) is not None
        ]
        title_entity_match = (
            min(
                title_entity_matches,
                key=lambda item: (
                    len(_normalise_for_phrase(item[0])),
                    -len(_normalise_for_phrase(item[1])),
                ),
            )
            if title_entity_matches
            else None
        )
        title_residual_question = title_entity_match[0] if title_entity_match is not None else None
        title_entity_anchor = title_entity_match[1] if title_entity_match is not None else None
        title_residual_segments = (
            _query_segments(title_residual_question) if title_residual_question is not None else []
        )
        if (
            title_residual_question is not None
            and _normalise_for_phrase(title_residual_question)
            and not title_residual_segments
            and _DEFINITION_ONLY_RESIDUAL.fullmatch(title_residual_question) is None
        ):
            return []
        history_requested = any(term in question.casefold() for term in _HISTORY_INTENT)
        include_history = include_inactive or history_requested
        candidates = self._fts_candidates(terms)
        ranked: list[SearchResult] = []
        for document in self.documents:
            inactive = document.status in _DEFAULT_EXCLUDED_STATUSES
            if inactive and not include_history:
                continue
            score, matched, matched_clusters = self._score_document(
                document, terms, question, candidates.get(document.rowid, 0.0)
            )
            coverage = matched_clusters / max(1, query_cluster_count)
            if score < min_score:
                continue
            evidence = _evidence(document, question, terms, include_history=include_history)
            if not evidence:
                continue
            strongest_evidence = max(
                (
                    len(chunk.matched_terms) * 4.0 + len(_term_clusters(chunk.matched_terms)) * 5.0
                    for chunk in evidence
                ),
                default=0.0,
            )
            evidence_terms = {term for chunk in evidence for term in chunk.matched_terms}
            compact_question = _normalise_for_phrase(question)
            exact_body_match = bool(
                compact_question and compact_question in _normalise_for_phrase(document.body)
            )
            strong_title_anchor = _strong_title_anchor(document, question, matched)
            strongest_evidence_clusters = max(
                (len(_term_clusters(chunk.matched_terms)) for chunk in evidence),
                default=0,
            )
            evidence_segment_count = _matched_segment_count(question, tuple(evidence_terms))
            if (
                title_residual_question is not None
                and title_entity_anchor is not None
                and title_residual_segments
            ):
                residual_support_terms = evidence_terms | {
                    term for term in matched if term in document.field_terms["tags"]
                }
                normalized_anchor = _normalise_for_phrase(title_entity_anchor)
                anchor_in_metadata = any(
                    normalized_anchor in _normalise_for_phrase(value)
                    for value in (document.title, *document.tags)
                )
                metadata_residual_match = _matched_segment_count(
                    title_residual_question, tuple(residual_support_terms)
                )
                coherent_body_match = any(
                    normalized_anchor in _normalise_for_phrase(f"{chunk.heading} {chunk.text}")
                    and _matched_segment_count(
                        title_residual_question,
                        chunk.matched_terms,
                    )
                    >= 1
                    for chunk in evidence
                )
                precise_identifier_match = bool(
                    _LATIN_RE.fullmatch(title_entity_anchor.casefold())
                    and re.search(r"[-_$/+.]", title_entity_anchor)
                    and normalized_anchor in _normalise_for_phrase(document.body)
                    and metadata_residual_match >= 1
                )
                if not (
                    (anchor_in_metadata and metadata_residual_match >= 1)
                    or coherent_body_match
                    or precise_identifier_match
                ):
                    continue
            # A multi-part question needs at least two supported surfaces.
            # First-person record lookups carrying several independent fields
            # require half-query coverage so generic commerce/project pages do
            # not fabricate a personal receipt from scattered vocabulary.
            required_query_segments = (
                max(2, math.ceil(query_cluster_count * 0.50)) if personal_record_query else 2
            )
            if (
                query_cluster_count >= 2
                and matched_clusters < required_query_segments
                and not exact_body_match
            ):
                continue
            if (
                strongest_evidence_clusters < 2
                and not (
                    query_cluster_count == 1
                    and (strong_title_anchor or evidence_segment_count >= 1)
                )
                and not exact_body_match
            ):
                continue
            # Prefer a coherent passage that actually supports the question over
            # a long page accumulating the same broad words in unrelated places.
            score += min(70.0, strongest_evidence)
            score += min(36.0, len(evidence_terms) * 2.25)
            if _CURRENT_QUERY.search(question) is not None:
                current_evidence_matches = max(
                    (
                        len(chunk.matched_terms)
                        for chunk in evidence
                        if chunk.temporal_status == "current"
                    ),
                    default=0,
                )
                score += min(20.0, current_evidence_matches * 3.0)
            ranked.append(
                SearchResult(
                    score=score,
                    path=document.path,
                    title=document.title,
                    status=document.status,
                    matched_terms=matched,
                    evidence=evidence,
                    metadata=document.metadata,
                    engine=self.engine,
                    query_cluster_count=query_cluster_count,
                    matched_cluster_count=matched_clusters,
                    coverage=coverage,
                )
            )
        ranked.sort(key=lambda result: (-result.score, result.path.name.casefold()))
        return ranked[:limit]

    def status(self) -> dict[str, Any]:
        return {
            "schema_version": INDEX_SCHEMA_VERSION,
            "index_path": str(self.index_path) if self.index_path is not None else ":memory:",
            "wiki_dir": str(self.wiki_dir),
            "page_count": len(self.documents),
            "engine": self.engine,
            "retrieval_mode": "local-lexical-hybrid",
            "semantic_enabled": False,
            "recovered": self.recovered,
            "unreadable_paths": list(self.unreadable_paths),
            "sync": dict(self.sync_stats),
        }


def result_payload(
    question: str,
    wiki_dir: Path,
    results: Sequence[SearchResult],
    index_status: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the stable, machine-readable CLI response."""
    payload: dict[str, Any] = {
        "schema_version": 1,
        "query": question,
        "wiki_dir": str(wiki_dir),
        "candidate_count": len(results),
        "abstained": not results,
        "results": [result.to_dict(rank) for rank, result in enumerate(results, start=1)],
    }
    if index_status is not None:
        payload["index"] = dict(index_status)
    return payload
