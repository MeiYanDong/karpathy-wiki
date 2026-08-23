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
_CHINESE_RUN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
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


def _normalise_for_phrase(text: str) -> str:
    return re.sub(r"[^a-z0-9\u3400-\u4dbf\u4e00-\u9fff]+", "", text.casefold())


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
        query_clusters = _term_clusters(terms)
        score += len(clusters) / max(1, len(query_clusters)) * 18.0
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
        matched_set = set(matched)
        matched_query_clusters = sum(
            any(term in matched_set for term in cluster) for cluster in _term_clusters(terms)
        )
        return score, tuple(matched), matched_query_clusters

    def search(
        self,
        question: str,
        limit: int = 8,
        min_score: float = 16.0,
        include_inactive: bool = False,
    ) -> list[SearchResult]:
        terms = search_terms(question)
        if not terms or limit <= 0:
            return []
        query_cluster_count = len(_term_clusters(terms))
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
            procedural_alignment = any(
                marker in question.casefold() for marker in _PROCEDURAL_INTENT
            ) and (
                str(document.metadata.get("memory_type", "")).casefold() == "procedural"
                or _PROCEDURAL_TITLE.search(document.title) is not None
            )
            # Long natural-language questions need broad or structurally coherent
            # evidence. Absolute score alone is not confidence: a rare accidental
            # overlap can score highly through IDF. Four matched groups, half-query
            # coverage, or an explicit procedure-to-procedure alignment are the
            # generic acceptance paths; none depends on a project-specific alias.
            if (
                query_cluster_count >= 4
                and coverage < 0.50
                and matched_clusters < 4
                and not procedural_alignment
            ):
                continue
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
            title_matches = [term for term in matched if term in document.field_terms["title"]]
            compact_question = _normalise_for_phrase(question)
            exact_body_match = bool(
                compact_question and compact_question in _normalise_for_phrase(document.body)
            )
            if (
                max(len(chunk.matched_terms) for chunk in evidence) < 2
                and not title_matches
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
