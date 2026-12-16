"""Logical discovery groups over stable physical Provider/Capability IDs.

Component metadata is loaded from validated Discovery Manifests. Unknown or
partially described Providers remain discoverable through a bounded generated
fallback group. Discovery metadata never grants invocation authority.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import logging
import math
import os
import re
import unicodedata
from threading import RLock
from typing import Any

from capabilities.capability_registry import CapabilityRegistry
from capabilities.discovery_manifest import (
    DiscoveryComponent,
    capture_discovery_manifests,
    load_discovery_manifests,
)


logger = logging.getLogger(__name__)

# Weighted fields shared by the normalized search document and BM25 ranker.
SEARCH_FIELD_WEIGHTS = {
    "title": 4.0,
    "aliases": 3.0,
    "tags": 2.5,
    "use_cases": 2.0,
    "examples": 1.5,
    "description": 1.0,
    "provider": 0.5,
    "capability_titles": 1.5,
    "capability_descriptions": 0.75,
    "capability_tags": 1.5,
}
BM25_K1 = 1.5
BM25_B = 0.75
BM25_MIN_SCORE = 0.5
BM25_ALIAS_BOOST = 0.2
# Discovery is a preview, not a delivery channel for provider-authored manuals.
MAX_DISCOVERY_QUERY_CHARS = 4096
MAX_DESCRIPTION_SCAN_CHARS = 4096
MAX_PURPOSE_CHARS = 512
MAX_PREVIEW_DESCRIPTION_CHARS = 320
MAX_PREVIEW_TITLE_CHARS = 120
MAX_GENERATED_CASE_CHARS = 180
MAX_GENERATED_EXAMPLE_CHARS = 96
_IDENTITY_FIT_WEIGHT = 0.85

CAPABILITY_SEARCH_FIELD_WEIGHTS = {
    "id": 4.0,
    "title": 4.0,
    "remote_name": 3.0,
    "tags": 2.5,
    "description": 1.0,
}

_ENGLISH_STOPWORDS = {
    "the", "a", "an", "and", "or", "to", "of", "in", "for", "with", "from",
    "on", "is", "are", "be", "do", "does", "it", "this", "that", "my", "your",
    "we", "you", "as", "by", "at", "please", "help", "me", "can", "could",
    "would", "should", "need", "use", "using", "used", "into", "about", "what",
    "how", "why", "where", "when", "mcp", "capability", "capabilities",
}
_TRANSFORM_INTENTS = (
    "润色", "改写", "翻译", "去除", "去ai", "优化表达", "校对", "精简", "扩写",
    "重写", "rewrite", "revise", "polish", "translate", "humanize", "proofread",
)
_EXPLANATION_INTENTS = (
    "解释", "什么是", "原理", "为什么", "explain", "what is",
    "define", "describe", "why does",
)
_ARTIFACT_TERMS = (
    "论文", "文献", "word", "docx", "文件", "文档", "报告", "ppt", "excel",
    "pdf", "路径", "目录", "桌面", "源码", "代码", "脚本", "工作区", "readme",
    "markdown", "csv", "xlsx", "pptx", "txt", "json", "yaml", "表格", "工作簿",
    "thesis", "chapter", "paper", "report", "document", "file", "repository",
    "folder", "directory", "workbook", "spreadsheet", "presentation", "slide",
    "deck", "source code", "script", "path",
)
_LOCAL_ACTION_TERMS = (
    "编辑", "修改", "打开", "保存", "读取", "写入", "创建", "复制", "移动",
    "删除", "重命名", "导出", "转换", "运行", "执行", "压缩", "解压", "提取",
    "绘制", "制作", "合并", "检查", "分析", "edit", "modify", "open", "save",
    "read", "write", "create", "copy", "move", "delete", "rename", "export",
    "convert", "run", "execute", "extract", "render", "merge",
)


def _matches(query: str, term: str) -> bool:
    term = term.casefold()
    if not term:
        return False
    if any("\u3400" <= char <= "\u9fff" for char in term):
        return term in query
    # Avoid matching 'git' inside 'digital' or 'ppt' inside arbitrary identifiers.
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", query))


def _normalize(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _tokenize(value: str) -> tuple[str, ...]:
    """Tokenize Latin text and Chinese text without an external NLP dependency."""
    normalized = _normalize(value)
    tokens = []
    for part in re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", normalized):
        if "\u3400" <= part[0] <= "\u9fff":
            if len(part) == 1:
                tokens.append(part)
            else:
                tokens.extend(part[index:index + 2] for index in range(len(part) - 1))
        elif len(part) > 1 and part not in _ENGLISH_STOPWORDS:
            tokens.append(part)
    return tuple(tokens)


def _clip_text(value: str, limit: int) -> str:
    """Bound compact text even when a provider sends a very large description."""
    prefix = value[:MAX_DESCRIPTION_SCAN_CHARS]
    compact = " ".join(prefix.split())
    if len(compact) <= limit and len(value) <= len(prefix):
        return compact
    if len(compact) < limit:
        return compact + "…"
    clipped = compact[:limit - 1]
    boundary = clipped.rfind(" ")
    if boundary >= limit * 0.8:
        clipped = clipped[:boundary]
    return clipped.rstrip() + "…"


def _description_parts(value: str) -> tuple[str, str]:
    """First prose block is primary evidence; further prose is fallback only.

    Fenced code and Markdown tables are never discovery evidence. Full original
    metadata remains available through the registry's describe operation.
    """
    purpose: list[str] = []
    details: list[str] = []
    in_details = False
    fence = None
    for line in value[:MAX_DESCRIPTION_SCAN_CHARS].splitlines():
        line = line.strip()
        if line.startswith(("```", "~~~")):
            marker = line[:3]
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
            if purpose:
                in_details = True
            continue
        if fence is not None or line.startswith("|"):
            continue
        if not line:
            if purpose:
                in_details = True
            continue
        if re.match(r"^#{1,6}\s", line):
            if purpose:
                in_details = True
            details.append(line.lstrip("#").strip())
            continue
        (details if in_details else purpose).append(line)
    primary = " ".join(" ".join(purpose).split())
    tail = " ".join((primary[MAX_PURPOSE_CHARS:], *details))
    return _clip_text(primary, MAX_PURPOSE_CHARS), tail[:MAX_DESCRIPTION_SCAN_CHARS]


def _unique_texts(values) -> tuple[str, ...]:
    seen = set()
    result = []
    for value in values:
        if not isinstance(value, str) or not value:
            continue
        key = _normalize(value)
        if key and key not in seen:
            seen.add(key)
            result.append(value)
    return tuple(result)


def _identity_texts(row) -> tuple[str, ...]:
    # A tool can have a generic title but a meaningful remote name/ID. Avoid
    # counting identical token sequences (e.g. "get_document" and "Get Document").
    values = (row.get("title", ""), row.get("remote_name", ""),
              str(row.get("id", "")).partition(".")[2])
    seen = set()
    result = []
    for value in values:
        if not isinstance(value, str):
            continue
        bounded = _clip_text(value, MAX_PREVIEW_TITLE_CHARS)
        key = _tokenize(bounded)
        if key and key not in seen:
            seen.add(key)
            result.append(bounded)
    return tuple(result)


def _identifier_query(query: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9]+(?:[-_.][a-z0-9]+)+", query))


def _validate_query(query: str) -> None:
    if not isinstance(query, str):
        raise TypeError("query must be a string")
    if len(query) > MAX_DISCOVERY_QUERY_CHARS:
        raise ValueError(f"query must be at most {MAX_DISCOVERY_QUERY_CHARS} characters")


def _should_skip_component_discovery(query: str) -> tuple[bool, str | None]:
    """Keep text-only and explicitly no-local-tool requests in the Skill lane."""
    normalized = _normalize(query)
    positive = normalized
    explicit_no_local = False

    stripped = re.sub(
        r"(?:不需要|无需|不用|不必)[^，。；;]{0,48}"
        r"(?:本地工具|搜索文件|读取文件|操作本地文件)",
        " ",
        positive,
    )
    if stripped != positive:
        explicit_no_local = True
        positive = stripped
    stripped = re.sub(
        r"\b(?:don't|do not|no need to|without)\b[^,.;]{0,60}"
        r"\b(?:local tools?|file search|filesystem)\b",
        " ",
        positive,
    )
    if stripped != positive:
        explicit_no_local = True
        positive = stripped

    if explicit_no_local and not any(term in positive for term in _LOCAL_ACTION_TERMS):
        return True, (
            "The request excludes local-tool work; continue with explanation or Skill discovery."
        )

    has_artifact = any(term in normalized for term in _ARTIFACT_TERMS)
    if not has_artifact and any(term in normalized for term in _TRANSFORM_INTENTS):
        return True, (
            "This appears to be a text-only transformation; use Skill discovery without local components."
        )
    if not has_artifact and any(term in normalized for term in _EXPLANATION_INTENTS):
        return True, (
            "This appears to be an informational request; no local component is indicated."
        )
    return False, None


def _excluded_components(query: str) -> frozenset[str]:
    normalized = _normalize(query)
    if re.search(
        r"(?:不要|不需要|无需|不用|不必).{0,8}"
        r"(?:操作|使用|点击).{0,8}(?:桌面窗口|桌面界面|GUI)",
        normalized,
    ):
        return frozenset({"computer.desktop"})
    if re.search(
        r"\b(?:don't|do not|without)\b.{0,20}"
        r"\b(?:operate|use|click)\b.{0,12}\b(?:desktop ui|desktop window|gui)\b",
        normalized,
    ):
        return frozenset({"computer.desktop"})
    return frozenset()


def _validate_page(limit: int, offset: int = 0) -> None:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a non-negative integer")


# Shared, provider-independent search vocabulary; no capability IDs or rules.
# Identity matches are stronger than matches in descriptive usage examples.
_ACTION_CONCEPTS = {
    "screenshot": ("screenshot", "screenshots", "screen capture", "截图", "截屏", "屏幕截图"),
    "read": ("read", "get", "query", "inspect", "view", "list", "check",
             "读取", "获取", "查询", "查看", "查阅", "列出", "检查"),
    "set": ("set", "modify", "edit", "change", "update", "write",
            "设置", "修改", "更改", "更新", "写入"),
    "create": ("create", "new", "generate", "创建", "新建", "生成", "制作"),
    "open": ("open", "launch", "打开", "启动"),
    "save": ("save", "保存", "另存"),
    "export": ("export", "导出"),
    "extract": ("extract", "提取", "抽取"),
    "render": ("render", "渲染"),
    "search": ("search", "find", "locate", "搜索", "查找", "检索", "定位"),
    "insert": ("insert", "add", "插入", "添加"),
    "replace": ("replace", "替换"),
    "delete": ("delete", "remove", "删除", "移除"),
    "convert": ("convert", "conversion", "转换", "转为", "转成"),
    "run": ("run", "execute", "运行", "执行"),
    "close": ("close", "关闭"),
    "copy": ("copy", "复制"),
    "move": ("move", "移动"),
    "rename": ("rename", "重命名"),
}
_OBJECT_CONCEPTS = {
    "browser": ("browser", "web", "webpage", "浏览器", "网页"),
    "cell": ("cell", "cells", "单元格"),
    "value": ("value", "values", "数值", "单元格值"),
    "service": ("service", "services", "服务"),
    "status": ("status", "state", "状态"),
    "document": ("document", "documents", "文档"),
    "word": ("word", "docx", "文字文档"),
    "excel": ("excel", "xlsx", "spreadsheet", "workbook", "表格", "工作簿"),
    "ppt": ("ppt", "pptx", "powerpoint", "presentation", "演示文稿", "幻灯片"),
    "pdf": ("pdf",),
    "git": ("git",),
    "python": ("python",),
    "markdown": ("markdown",),
    "watermark": ("watermark", "水印"),
    "diagram": ("diagram", "diagrams", "流程图", "架构图", "机制图"),
    "page": ("page", "pages", "页面", "页数"),
    "text": ("text", "body text", "文字", "文本", "正文"),
    "image": ("image", "images", "picture", "pictures", "图片", "图像"),
    "table": ("table", "tables", "表格"),
    "file": ("file", "files", "文件"),
    "directory": ("directory", "folder", "directories", "folders", "目录", "文件夹"),
    "chart": ("chart", "charts", "plot", "图表", "绘图"),
    "process": ("process", "processes", "进程"),
    "window": ("window", "窗口"),
    "history": ("history", "历史"),
    "log": ("log", "logs", "日志"),
    "event": ("event", "events", "事件"),
    "runtime": ("runtime", "运行时"),
    "audit": ("audit", "auditing", "审计"),
    "failure": ("failure", "failures", "error", "errors", "故障", "错误", "失败"),
    "diagnostic": ("diagnostic", "diagnostics", "telemetry", "诊断", "遥测"),
    "validation": ("validation", "验证规则", "数据验证"),
    "font": ("font", "fonts", "字体"),
    "color": ("color", "colour", "颜色"),
}
# Generic nouns such as status are less discriminating than a concrete object.
_GENERIC_OBJECTS = frozenset({"status", "value", "document", "text", "file", "page"})
_CONCEPTS = {
    **{f"action:{key}": aliases for key, aliases in _ACTION_CONCEPTS.items()},
    **{f"object:{key}": aliases for key, aliases in _OBJECT_CONCEPTS.items()},
}
_LATIN_CONCEPTS: dict[str, set[str]] = {}
_CJK_CONCEPTS: list[tuple[str, str]] = []
_PHRASE_CONCEPTS: list[tuple[str, re.Pattern[str]]] = []
for _concept, _aliases in _CONCEPTS.items():
    for _alias in _aliases:
        if re.search(r"[\u3400-\u9fff]", _alias):
            _CJK_CONCEPTS.append((_alias, _concept))
        elif " " in _alias:
            _PHRASE_CONCEPTS.append((
                _concept, re.compile(r"(?<![a-z0-9])" + re.escape(_alias) + r"(?![a-z0-9])")
            ))
        else:
            _LATIN_CONCEPTS.setdefault(_alias, set()).add(_concept)


def _semantic_features(value: str) -> frozenset[str]:
    normalized = _normalize(value)
    concepts: set[str] = set()
    for token in re.findall(r"[a-z0-9]+", normalized):
        concepts.update(_LATIN_CONCEPTS.get(token, ()))
    if re.search(r"[\u3400-\u9fff]", normalized):
        for alias, concept in _CJK_CONCEPTS:
            # "运行时" names a runtime, not an instruction to run something.
            # Still recognize an independent action occurrence in the same query.
            matched = (bool(re.search(r"运行(?!时)", normalized))
                       if alias == "运行" and concept == "action:run"
                       else alias in normalized)
            if matched:
                concepts.add(concept)
    concepts.update(concept for concept, pattern in _PHRASE_CONCEPTS if pattern.search(normalized))
    return frozenset(concepts)


def _semantic_score(
    terms: frozenset[str], identity: frozenset[str], metadata: frozenset[str],
) -> tuple[float, frozenset[str], bool]:
    strong = terms & identity
    weak = (terms & metadata) - strong
    actions = {term for term in strong if term.startswith("action:")}
    objects = {term for term in strong if term.startswith("object:")}
    score = 12.0 * len(actions)
    score += sum(7.0 if term.split(":", 1)[1] in _GENERIC_OBJECTS else 30.0
                 for term in objects)
    if actions and objects:
        score += 12.0
    # A description may describe a related operation rather than the tool itself.
    score += 1.5 * len(weak)
    return score, strong | weak, bool(strong)


# Cross-component evidence uses bounded coverage, not per-component BM25 scores
# (whose document frequencies and corpus sizes are not comparable).
_COMPONENT_FIT_WEIGHT = 2.8
_COMPOUND_FIT_WEIGHT = 1.0
_COMPONENT_FIT_MIN = 0.30
_COMPONENT_FIT_RECALL = 0.65


def _task_intent(query: str) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    terms = _semantic_features(query)
    actions = frozenset(term for term in terms if term.startswith("action:"))
    objects = terms - actions
    if not actions or not objects:
        return frozenset(), frozenset(), frozenset()
    # Generic single-object requests are already handled by component metadata.
    if len(objects) == 1 and next(iter(objects)).split(":", 1)[1] in _GENERIC_OBJECTS:
        return frozenset(), frozenset(), frozenset()
    target = frozenset()
    if actions & {"action:export", "action:convert"}:
        match = re.search(r"(?:为|成|到|\bto\b|\bas\b|\binto\b)\s*([^，。；,;]+)$", _normalize(query))
        if match:
            candidate = objects & _semantic_features(match.group(1))
            if len(candidate) == 1:
                target = candidate
    return actions, objects, target


def _tool_task_fit(intent, identity: frozenset[str], metadata: frozenset[str]) -> float:
    """Comparable same-tool action/object coverage in [0, 1], not authorization."""
    actions, objects, target = intent
    if not actions or not objects:
        return 0.0
    # At least one requested object must be named by the tool itself;
    # descriptions may merely mention or contrast unrelated tools/formats.
    strong_objects = objects & identity
    if not strong_objects or (target and not target <= identity):
        return 0.0
    weak_objects = (objects & metadata) - strong_objects
    action_score = 0.0
    for action in actions:
        related = None
        if action == "action:read" and objects & {"object:text", "object:document", "object:page"}:
            related = "action:extract"
        elif action == "action:export" and target:
            related = "action:convert"
        if action in identity:
            action_score += 1.0
        elif related in identity:
            action_score += 0.85
        elif action in metadata:
            action_score += 0.25
        elif related in metadata:
            action_score += 0.20
    if not action_score:
        return 0.0
    object_quality = (len(strong_objects) + 0.85 * len(weak_objects)) / len(objects)
    object_coverage = len(strong_objects | weak_objects) / len(objects)
    return action_score / len(actions) * object_quality * object_coverage ** 1.5


class _CapabilitySearchIndex:
    """Immutable per-component corpus, rebuilt with the registry snapshot."""

    def __init__(self, rows: tuple[dict[str, Any], ...]):
        self.rows = rows
        self.documents = []
        self.semantics = []
        self.lexical = []
        self.literal_labels = []
        for row in rows:
            tags = tuple(_clip_text(tag, 64) for tag in row.get("tags", ()) if isinstance(tag, str))
            purpose, details = _description_parts(str(row.get("description", "")))
            document = {
                "id": (str(row.get("id", "")),),
                "title": (_clip_text(str(row.get("title", "")), MAX_PREVIEW_TITLE_CHARS),),
                "remote_name": (str(row.get("remote_name", "")),),
                "tags": _unique_texts(tags),
                "description": (purpose,),
            }
            normalized = {
                field: tuple(_normalize(value) for value in values if isinstance(value, str))
                for field, values in document.items()
            }
            self.documents.append(normalized)
            identity = " ".join(
                value for field in ("id", "title", "remote_name")
                for value in normalized[field]
            )
            metadata = " ".join(
                value for field in ("tags", "description")
                for value in normalized[field]
            )
            self.semantics.append((_semantic_features(identity), _semantic_features(metadata)))
            identity_terms = frozenset(_tokenize(" ".join(_identity_texts(row))))
            primary_terms = identity_terms | frozenset(_tokenize(metadata))
            self.lexical.append((identity_terms, primary_terms, frozenset(_tokenize(details))))
            self.literal_labels.append(frozenset(
                _normalize(value) for field in ("id", "title", "remote_name", "tags")
                for value in document[field] if value
            ))
        self.exact_labels = frozenset(label for labels in self.literal_labels for label in labels)

        self.field_index = {}
        for field in CAPABILITY_SEARCH_FIELD_WEIGHTS:
            field_documents = [
                Counter(token for value in document[field] for token in _tokenize(value))
                for document in self.documents
            ]
            lengths = [sum(counts.values()) for counts in field_documents]
            average_length = sum(lengths) / len(rows) if rows else 0.0
            document_frequency: Counter[str] = Counter()
            for counts in field_documents:
                document_frequency.update(counts.keys())
            self.field_index[field] = (field_documents, lengths, average_length, document_frequency)

    def best_task_fit(self, intent) -> float:
        """Reuse cached secondary-index features; never materialize tool results here."""
        if not intent[0]:
            return 0.0
        return max((_tool_task_fit(intent, identity, metadata)
                    for identity, metadata in self.semantics), default=0.0)

    def lexical_evidence(self, terms: frozenset[str]) -> tuple[float, bool, bool]:
        """Comparable same-tool identity coverage, complete primary/detail recall."""
        if not terms:
            return 0.0, False, False
        identity_fit = 0.0
        primary_match = False
        detail_match = False
        for identity, primary, details in self.lexical:
            hits = len(terms & identity)
            if hits >= 2:
                identity_fit = max(identity_fit, hits / len(terms))
            primary_match |= terms <= primary
            detail_match |= terms <= (primary | details) and not terms <= primary
        return identity_fit, primary_match, detail_match

    def rank(self, query: str) -> list[dict[str, Any]]:
        terms = set(_tokenize(query))
        intent = _task_intent(query)
        semantic_terms = _semantic_features(query)
        rows = self.rows
        if not (terms or semantic_terms) or not rows:
            return []

        document_count = len(rows)
        scores = [0.0] * document_count
        matched_terms = [set() for _ in rows]
        matched_fields = [[] for _ in rows]
        normalized_query = _normalize(query)

        for field, weight in CAPABILITY_SEARCH_FIELD_WEIGHTS.items():
            field_documents, lengths, average_length, document_frequency = self.field_index[field]
            for index, counts in enumerate(field_documents):
                field_score = 0.0
                for term in terms:
                    frequency = counts.get(term, 0)
                    if not frequency:
                        continue
                    frequency_in_documents = document_frequency[term]
                    inverse_document_frequency = math.log(
                        1.0 + (document_count - frequency_in_documents + 0.5)
                        / (frequency_in_documents + 0.5)
                    )
                    denominator = frequency + BM25_K1 * (
                        1.0 - BM25_B + BM25_B * lengths[index] / max(average_length, 1e-9)
                    )
                    field_score += inverse_document_frequency * (
                        frequency * (BM25_K1 + 1.0)
                    ) / denominator
                    matched_terms[index].add(term)

                weighted_score = field_score * weight
                if weighted_score > 0:
                    scores[index] += weighted_score
                    matched_fields[index].append((weighted_score, field))

                field_text = " ".join(self.documents[index][field])
                if normalized_query and normalized_query in field_text:
                    phrase_boost = weight * 2.0
                    scores[index] += phrase_boost
                    matched_fields[index].append((phrase_boost, field))

        ranked = []
        for index, row in enumerate(rows):
            semantic_score, semantic_matches, strong = _semantic_score(
                semantic_terms, *self.semantics[index]
            )
            fit = _tool_task_fit(intent, *self.semantics[index])
            # Do not introduce a purely semantic object-only hit for an action request.
            # Existing literal matches remain eligible for continuity and mixed intents.
            if (not scores[index] and any(term.startswith("action:") for term in semantic_terms)
                    and not any(term.startswith("action:") for term in semantic_matches)
                    and fit < _COMPONENT_FIT_MIN):
                continue
            if semantic_score:
                scores[index] += semantic_score
                matched_terms[index].update(semantic_matches)
                matched_fields[index].append((
                    semantic_score, "semantic_identity" if strong else "semantic_metadata"
                ))
            if fit >= _COMPONENT_FIT_MIN:
                # Share the same role-aware evidence with component search so a generic
                # text reader cannot outrank a document extractor solely by verb overlap.
                boost = (40.0 if len(intent[0]) == 1 else 15.0) * fit
                scores[index] += boost
                matched_fields[index].append((boost, "capability_intent"))
            if normalized_query in (
                *self.documents[index]["id"], *self.documents[index]["remote_name"],
                *self.documents[index]["title"],
            ):
                scores[index] += 1000.0
            if scores[index] < BM25_MIN_SCORE:
                if terms and terms <= self.lexical[index][1]:
                    scores[index] = BM25_MIN_SCORE
                    matched_terms[index].update(terms)
                    matched_fields[index].append((BM25_MIN_SCORE, "primary_lexical_recall"))
                else:
                    continue
            result = {
                **row,
                "match_terms": sorted(matched_terms[index])[:8],
                "matched_fields": list(dict.fromkeys(
                    field for _score, field in sorted(matched_fields[index], reverse=True)
                ))[:5],
                # Keep the public method label stable; matched_fields exposes semantic evidence.
                "retrieval_method": "bm25",
                "relevance_score": round(scores[index], 4),
            }
            ranked.append((-scores[index], row["id"], result))

        if _identifier_query(normalized_query) and normalized_query in self.exact_labels:
            exact_ids = {row["id"] for index, row in enumerate(rows)
                         if normalized_query in self.literal_labels[index]}
            ranked = [item for item in ranked if item[1] in exact_ids]
        # Long manuals must not outrank primary matches. Retain detail-only
        # recall for fully matched queries only when no primary tool matched.
        if not ranked and terms:
            for index, row in enumerate(rows):
                _, primary, details = self.lexical[index]
                if terms <= (primary | details) and not terms <= primary:
                    result = {
                        **row, "match_terms": sorted(terms)[:8],
                        "matched_fields": ["description_detail_fallback"],
                        "retrieval_method": "bm25", "relevance_score": BM25_MIN_SCORE,
                    }
                    ranked.append((-BM25_MIN_SCORE, row["id"], result))
        ranked.sort(key=lambda item: (item[0], item[1]))
        return [item[2] for item in ranked]


def _auto_component(provider: str, rows: list[dict[str, Any]]) -> DiscoveryComponent:
    """Create an advisory, searchable fallback from bounded capability metadata."""
    provider_label = _clip_text(provider.replace("-", " ").replace("_", " ").strip().title(), MAX_PREVIEW_TITLE_CHARS)
    tags = sorted({
        tag.strip()
        for row in rows
        for tag in row.get("tags", ())
        if isinstance(tag, str) and 2 <= len(tag.strip()) <= 64
        and tag.strip().casefold() not in {
            "mcp", "read", "write", "local", "runtime", "tool"
        }
    }, key=str.casefold)

    # Only provider aliases are independent evidence. Titles, descriptions and
    # tags are already scored as capability fields, not as generated aliases.
    aliases = _unique_texts((provider, provider.replace("-", " ")))
    use_cases = _unique_texts(
        _clip_text(_description_parts(row["description"])[0], MAX_GENERATED_CASE_CHARS)
        for row in rows if isinstance(row.get("description"), str)
    )[:6]
    examples = _unique_texts(
        _clip_text(row["title"], MAX_GENERATED_EXAMPLE_CHARS)
        for row in rows if isinstance(row.get("title"), str)
    )[:6]
    description = (
        f"Auto-generated discovery group for the {provider_label} Provider. "
        "Searchable metadata is derived from registered capability titles, "
        "descriptions and tags."
    )
    return DiscoveryComponent(
        id="other",
        provider_id=provider,
        title=provider_label or provider,
        description=description,
        aliases=aliases,
        capability_prefixes=(),
        use_cases=use_cases,
        examples=examples,
        tags=tuple(tags[:64]),
        default=True,
    )


class ComponentIndex:
    def __init__(
        self,
        registry: CapabilityRegistry,
        manifest_dir: Path | None = None,
    ):
        self._registry = registry
        self._lock = RLock()
        # The public registry_revision is an opaque discovery generation;
        # provider_registry_revision remains the physical registry revision.
        self._revision = -1
        self._provider_revision = -1
        self._manifest_signature: tuple | None = None
        if manifest_dir is None:
            configured = os.environ.get("PLA_DISCOVERY_MANIFEST_DIR")
            manifest_dir = (
                Path(configured)
                if configured
                else Path(__file__).resolve().parents[2] / "discovery_manifests"
            )
        self._manifest_dir = Path(manifest_dir).resolve()
        self._manifest_errors: tuple[str, ...] = ()
        self._groups: dict[str, DiscoveryComponent] = {}
        self._available_groups: dict[str, DiscoveryComponent] = {}
        self._generated_groups: set[str] = set()
        self._members: dict[str, tuple[dict[str, Any], ...]] = {}
        self._counts: dict[str, int] = {}
        self._capability_indexes: dict[str, tuple[_CapabilitySearchIndex, _CapabilitySearchIndex]] = {}
        self._search_documents: dict[str, dict[str, tuple[str, ...]]] = {}
        self._bm25_documents: dict[str, dict[str, Counter[str]]] = {}
        self._bm25_field_stats: dict[
            str, tuple[float, Counter[str], dict[str, int]]
        ] = {}
        self._all_search_documents: dict[str, dict[str, tuple[str, ...]]] = {}
        self._all_bm25_documents: dict[str, dict[str, Counter[str]]] = {}
        self._all_bm25_field_stats: dict[str, tuple[float, Counter[str], dict[str, int]]] = {}

    @property
    def revision(self) -> int:
        with self._lock:
            self._refresh()
            return self._revision

    @property
    def manifest_errors(self) -> tuple[str, ...]:
        with self._lock:
            self._refresh()
            return self._manifest_errors

    def _build_search_document(
        self,
        component: DiscoveryComponent,
        rows: tuple[dict[str, Any], ...],
        *,
        generated: bool = False,
    ) -> dict[str, tuple[str, ...]]:
        """Build one normalized, field-separated document for BM25 ranking.

        Auto-projected fields are presentation only; use the original capability
        evidence once. Curated manifest fields remain independent metadata.
        """
        values = {
            "provider": (component.provider_id,),
            "title": (component.title,),
            "description": () if generated else (component.description,),
            "aliases": component.aliases,
            "use_cases": () if generated else component.use_cases,
            "examples": () if generated else component.examples,
            "tags": () if generated else component.tags,
            "capability_titles": tuple(
                label for row in rows for label in _identity_texts(row)
            ),
            "capability_descriptions": tuple(
                _description_parts(row["description"])[0] for row in rows
                if isinstance(row.get("description"), str)
            ),
            "capability_tags": tuple(
                _clip_text(tag, 64) for row in rows for tag in row.get("tags", ())
                if isinstance(tag, str)
            ),
        }
        return {
            field: tuple(_normalize(item) for item in _unique_texts(items))
            for field, items in values.items()
        }

    @staticmethod
    def _build_bm25_index(search_documents):
        documents: dict[str, dict[str, Counter[str]]] = {}
        field_stats = {}
        component_count = len(search_documents)

        for field in SEARCH_FIELD_WEIGHTS:
            field_documents = {
                component_id: Counter(
                    token
                    for value in document[field]
                    for token in _tokenize(value)
                )
                for component_id, document in search_documents.items()
            }
            lengths = {
                component_id: sum(counts.values())
                for component_id, counts in field_documents.items()
            }
            document_frequency: Counter[str] = Counter()
            for counts in field_documents.values():
                document_frequency.update(counts.keys())
            average_length = (
                sum(lengths.values()) / component_count
                if component_count else 0.0
            )
            documents[field] = field_documents
            field_stats[field] = (
                average_length, document_frequency, lengths
            )

        return documents, field_stats

    def _bm25_score(
        self,
        query: str,
        component_id: str,
        include_unavailable: bool = False,
    ) -> tuple[float, tuple[str, ...]]:
        terms = set(_tokenize(query))
        if not terms:
            return 0.0, ()

        search_documents = self._all_search_documents if include_unavailable else self._search_documents
        documents = self._all_bm25_documents if include_unavailable else self._bm25_documents
        stats = self._all_bm25_field_stats if include_unavailable else self._bm25_field_stats
        component_count = len(search_documents)
        total = 0.0
        matched_fields = []

        for field, weight in SEARCH_FIELD_WEIGHTS.items():
            average_length, document_frequency, lengths = stats[field]
            term_frequencies = documents[field][component_id]
            document_length = lengths[component_id]
            field_score = 0.0

            for term in terms:
                frequency = term_frequencies.get(term, 0)
                if not frequency:
                    continue
                document_frequency_value = document_frequency.get(term, 0)
                inverse_document_frequency = math.log(
                    1.0
                    + (
                        component_count - document_frequency_value + 0.5
                    ) / (document_frequency_value + 0.5)
                )
                denominator = frequency + BM25_K1 * (
                    1.0 - BM25_B
                    + BM25_B * document_length / max(average_length, 1e-9)
                )
                field_score += inverse_document_frequency * (
                    frequency * (BM25_K1 + 1.0)
                ) / denominator

            weighted_score = field_score * weight
            if weighted_score > 0:
                total += weighted_score
                matched_fields.append((weighted_score, field))

        matched_fields.sort(reverse=True)
        return total, tuple(field for _, field in matched_fields[:6])

    def _refresh(self):
        current_revision = self._registry.revision
        manifest_snapshot = capture_discovery_manifests(self._manifest_dir)
        current_signature = manifest_snapshot.signature
        if (
            self._provider_revision == current_revision
            and self._manifest_signature == current_signature
        ):
            return

        # Parse and index only on changes; never stamp a catalog with a later
        # file signature, because concurrent file replacements can race parsing.
        revision, snapshot = self._registry.snapshot_with_revision()
        catalog = load_discovery_manifests(self._manifest_dir, snapshot=manifest_snapshot)
        self._manifest_errors = catalog.errors
        for error in catalog.errors:
            logger.warning("Discovery manifest ignored: %s", error)

        by_provider = {
            provider_id: manifest.components
            for provider_id, manifest in catalog.manifests.items()
        }
        groups: dict[str, DiscoveryComponent] = {}
        members: dict[str, list[dict[str, Any]]] = {}
        unmatched: dict[str, list[dict[str, Any]]] = {}

        for row in snapshot["capabilities"]:
            provider = row["provider_id"]
            suffix = row["id"].split(".", 1)[1]
            candidates = by_provider.get(provider, ())
            component = next((
                item for item in candidates
                if item.capability_prefixes
                and any(suffix.startswith(prefix) for prefix in item.capability_prefixes)
            ), None)
            if component is None:
                component = next((item for item in candidates if item.default), None)

            if component is None:
                unmatched.setdefault(provider, []).append(row)
                continue

            component_id = f"{provider}.{component.id}"
            groups[component_id] = component
            members.setdefault(component_id, []).append(row)

        # Unmatched capabilities stay visible, even when a Provider manifest
        # covers only part of its physical tool catalog.
        generated_ids = set()
        for provider, rows in unmatched.items():
            component = _auto_component(provider, rows)
            component_id = f"{provider}.other"
            groups[component_id] = component
            generated_ids.add(component_id)
            members.setdefault(component_id, []).extend(rows)

        frozen_members = {
            key: tuple(rows) for key, rows in members.items()
        }
        self._groups = groups
        self._generated_groups = generated_ids
        self._members = frozen_members
        self._counts = {
            key: sum(bool(row["available"]) for row in rows)
            for key, rows in frozen_members.items()
        }
        # Build discovery and tool evidence from the same visibility view.
        # Disabled tools must not make an otherwise available component match
        # a task it can no longer perform. Reuse the complete corpus when equal.
        available_members = {key: tuple(row for row in rows if row["available"])
                             for key, rows in frozen_members.items()}
        self._available_groups = {
            key: (_auto_component(groups[key].provider_id, list(available_members[key]))
                  if key in generated_ids and len(available_members[key]) != len(rows)
                  else groups[key])
            for key, rows in frozen_members.items()
        }
        self._search_documents = {
            key: self._build_search_document(self._available_groups[key], rows, generated=key in generated_ids)
            for key, rows in available_members.items() if rows
        }
        self._bm25_documents, self._bm25_field_stats = self._build_bm25_index(self._search_documents)
        if all(len(available_members[key]) == len(rows) for key, rows in frozen_members.items()):
            self._all_search_documents = self._search_documents
            self._all_bm25_documents = self._bm25_documents
            self._all_bm25_field_stats = self._bm25_field_stats
        else:
            self._all_search_documents = {
                key: (self._search_documents[key] if len(available_members[key]) == len(rows)
                      else self._build_search_document(groups[key], rows, generated=key in generated_ids))
                for key, rows in frozen_members.items()
            }
            self._all_bm25_documents, self._all_bm25_field_stats = self._build_bm25_index(self._all_search_documents)
        # Build both visibility views from exactly the same revision as the component corpus.
        indexes = {}
        for key, rows in frozen_members.items():
            previous = self._capability_indexes.get(key)
            if previous is not None and previous[1].rows == rows:
                # Unchanged component metadata/availability needs no new tokenization.
                indexes[key] = previous
                continue
            complete = _CapabilitySearchIndex(rows)
            available = available_members[key]
            indexes[key] = (
                complete if len(available) == len(rows) else _CapabilitySearchIndex(available),
                complete,
            )
        self._capability_indexes = indexes
        self._revision = max(self._revision + 1, revision)
        self._provider_revision = revision
        self._manifest_signature = current_signature

    def _summary(self, component_id: str, include_unavailable: bool = False) -> dict[str, Any]:
        component = (self._groups if include_unavailable else self._available_groups)[component_id]
        count = self._counts[component_id]
        return {
            "component_id": component_id,
            "provider_id": component.provider_id,
            "title": component.title,
            "description": component.description,
            "tool_count": len(self._members[component_id]),
            "available_tool_count": count,
            "available": count > 0,
            "use_cases": list(component.use_cases[:6]),
            "examples": list(component.examples[:6]),
            "tags": list(component.tags[:16]),
            "metadata_source": "generated" if component_id in self._generated_groups else "manifest",
        }

    def search(
        self,
        query: str,
        *,
        limit: int = 5,
        offset: int = 0,
        include_unavailable: bool = False,
        expected_revision: int | None = None,
    ) -> dict:
        _validate_query(query)
        _validate_page(limit, offset)
        normalized = _normalize(query)
        with self._lock:
            self._refresh()
            if expected_revision is not None and expected_revision != self._revision:
                raise ValueError("Component registry changed; repeat discovery before paging")

            skip_components, skip_reason = _should_skip_component_discovery(query)
            excluded_components = _excluded_components(query)
            intent = _task_intent(normalized)
            ranked = []
            detail_fallbacks = []
            literal_query = _identifier_query(normalized)
            # Check exact identity against the full catalog, even if that tool
            # is disabled. An unavailable exact label must not fall through to
            # unrelated tools that share only fragments of its identifier.
            literal_components = {
                key for key, component in self._groups.items()
                if literal_query and (normalized in {key, component.provider_id}
                                      or normalized in self._capability_indexes[key][1].exact_labels
                                      or normalized in {_normalize(alias) for alias in component.aliases})
            }
            query_terms = frozenset(_tokenize(normalized))
            if not skip_components:
                groups = self._groups if include_unavailable else self._available_groups
                for component_id, component in groups.items():
                    if component_id in excluded_components:
                        continue
                    summary = self._summary(component_id, include_unavailable)
                    if not summary["available"] and not include_unavailable:
                        continue

                    matched = [
                        term for term in component.aliases
                        if _matches(normalized, term)
                    ]
                    exact = normalized in {component_id, component.provider_id}
                    bm25_score, matched_fields = (
                        self._bm25_score(normalized, component_id, include_unavailable)
                        if normalized else (0.0, ())
                    )
                    # Only eligible tools can provide intent evidence for an available component.
                    corpus = self._capability_indexes[component_id][int(include_unavailable)]
                    fit = corpus.best_task_fit(intent)
                    identity_fit, primary_match, detail_match = corpus.lexical_evidence(query_terms)
                    literal_match = literal_query and (
                        exact or normalized in corpus.exact_labels
                        or normalized in {_normalize(alias) for alias in component.aliases}
                    )
                    if literal_components and not literal_match:
                        continue
                    if normalized and not (
                        matched or exact or literal_match or bm25_score >= BM25_MIN_SCORE
                        or fit >= _COMPONENT_FIT_RECALL or primary_match
                    ):
                        if detail_match:
                            detail_fallbacks.append((not summary["available"], -BM25_MIN_SCORE, component_id, {
                                **summary, "match_terms": sorted(query_terms)[:8],
                                "matched_fields": ["description_detail_fallback"],
                                "retrieval_method": "bm25", "capability_fit": 0.0,
                                "identity_fit": 0.0, "bm25_score": 0.0, "score": BM25_MIN_SCORE,
                            }))
                        continue

                    alias_score = (100 if exact else 0) + sum(
                        min(12, max(3, len(term))) for term in matched
                    )
                    combined_score = (
                        100000.0 + bm25_score
                        if exact
                        else bm25_score + BM25_ALIAS_BOOST * alias_score
                    )
                    method = (
                        "browse" if not normalized
                        else "hybrid" if matched
                        else "bm25"
                    )
                    ranked.append((
                        not summary["available"],
                        -combined_score,
                        component_id,
                        {
                            **summary,
                            "match_terms": matched[:8],
                            "matched_fields": list(matched_fields),
                            "retrieval_method": method,
                            "capability_fit": round(fit, 4),
                            "identity_fit": round(identity_fit, 4),
                            "bm25_score": round(bm25_score, 4),
                            "score": round(combined_score, 4),
                        },
                    ))

            # Scale the bounded task-fit signal by the strongest legacy component
            # score, not by each component's size or local BM25 score. Preserve exact
            # provider/component matches and use a gentle boost on compound tasks.
            if normalized and ranked:
                scale = max(1.0, max(
                    (-row[1] for row in ranked if normalized not in {row[2], row[3]["provider_id"]}),
                    default=0.0,
                ))
                weight = _COMPONENT_FIT_WEIGHT if len(intent[0]) == 1 else _COMPOUND_FIT_WEIGHT
                reranked = []
                for unavailable, negative, component_id, item in ranked:
                    if normalized not in {component_id, item["provider_id"]}:
                        fit = item["capability_fit"]
                        if intent[0] and fit >= _COMPONENT_FIT_MIN:
                            negative -= scale * weight * fit
                            item["matched_fields"].append("capability_intent")
                        identity_fit = item["identity_fit"]
                        if identity_fit:
                            negative -= scale * _IDENTITY_FIT_WEIGHT * identity_fit
                            item["matched_fields"].append("capability_identity")
                        item["score"] = round(-negative, 4)
                    reranked.append((unavailable, negative, component_id, item))
                ranked = reranked
            if not ranked:
                ranked = detail_fallbacks
            ranked.sort(key=lambda row: row[:3])
            page = ranked[offset:offset + limit]
            next_offset = offset + len(page)
            return {
                "query": query,
                "registry_revision": self._revision,
                "provider_registry_revision": self._provider_revision,
                "components": [item[3] for item in page],
                "match_count": len(ranked),
                "returned_count": len(page),
                "next_offset": next_offset if next_offset < len(ranked) else None,
                "truncated": next_offset < len(ranked),
                "fallback": (
                    skip_reason
                    if skip_components
                    else "Retry with a shorter domain term or an empty query to browse components."
                    if not ranked else None
                ),
            }

    def expand(
        self,
        component_id: str,
        *,
        query: str = "",
        offset: int = 0,
        limit: int = 100,
        include_unavailable: bool = False,
        expected_revision: int | None = None,
    ) -> dict:
        _validate_query(query)
        _validate_page(limit, offset)
        with self._lock:
            self._refresh()
            rebased = expected_revision is not None and expected_revision != self._revision
            if rebased and (
                offset != 0
                or component_id not in self._groups
                or (not include_unavailable and not self._counts[component_id])
            ):
                raise ValueError("Component registry changed; repeat discovery before expanding")
            if component_id not in self._groups:
                raise ValueError(f"Unknown component: {component_id}")
            # The initial expansion is a fresh read of an exact component ID.
            # No preceding rows exist to mix with this generation. Never rebase
            # a continuation or silently return tools from an unavailable component.
            rows = [
                row for row in self._members[component_id]
                if include_unavailable or row["available"]
            ]
            if query.strip():
                pair = self._capability_indexes[component_id]
                selected = pair[int(include_unavailable)]
                normalized_query = _normalize(query)
                if (_identifier_query(normalized_query)
                        and normalized_query in pair[1].exact_labels
                        and normalized_query not in selected.exact_labels):
                    rows = []
                else:
                    rows = selected.rank(query)
            page = rows[offset:offset + limit]
            next_offset = offset + len(page)
            fields = (
                "id", "title", "description", "available", "risk_level",
                "requires_confirmation", "requires_transaction",
            )
            capabilities = []
            for row in page:
                item = {key: row[key] for key in fields if key in row}
                title = item.get("title", "")
                description = item.get("description", "")
                purpose, _ = _description_parts(description)
                item["title"] = _clip_text(title, MAX_PREVIEW_TITLE_CHARS)
                item["description"] = _clip_text(purpose, MAX_PREVIEW_DESCRIPTION_CHARS)
                if len(title) > MAX_DESCRIPTION_SCAN_CHARS or item["title"] != " ".join(title.split()):
                    item["title_truncated"] = True
                if len(description) > MAX_DESCRIPTION_SCAN_CHARS or item["description"] != " ".join(description.split()):
                    item["description_truncated"] = True
                if query.strip():
                    item.update({
                        key: row[key]
                        for key in (
                            "match_terms", "matched_fields",
                            "retrieval_method", "relevance_score",
                        )
                    })
                capabilities.append(item)

            result = {
                "component": self._summary(component_id, include_unavailable),
                "registry_revision": self._revision,
                "provider_registry_revision": self._provider_revision,
                "capabilities": capabilities,
                "total_count": len(rows),
                "returned_count": len(page),
                "next_offset": next_offset if next_offset < len(rows) else None,
                "truncated": next_offset < len(rows),
            }
            if rebased:
                result["revision_rebased"] = True
                result["requested_registry_revision"] = expected_revision
            if query.strip():
                result["query"] = query
                result["retrieval_method"] = "bm25"
                if not rows:
                    result["fallback"] = (
                        "No matching capability. Retry with a shorter operation or English keyword, "
                        "or browse this component using an empty query."
                    )
            return result
