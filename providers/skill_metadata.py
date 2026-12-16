"""Read-only metadata discovery using the installed SkillManager, not SKILL.md."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata

_WORDS = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")
_STOP = {"a", "an", "the", "to", "of", "in", "and", "for", "with", "this", "my", "please", "is", "on"}
# Generic task vocabulary is not evidence of a particular Skill's relevance.
_GENERIC = set("""system project text content read write test local file files document documents data
word docx pdf ppt pptx excel xlsx wps
analysis model method tool tools work use create design technical research report paper writing edit
revision information task skills skill workflow source code run check
系统 文档 论文 文件 项目 内容 信息 文字 数据 分析 模型 方法 工具 本地 测试 读取 修改 运行 设计 工作 研究 技术 报告 任务 技能 流程 检查 源码 代码""".split())

# Intent aliases expand the query; they never select, authorize, or load a Skill.
# Keep rules task-level and conservative so generic words do not cause false hits.
_INTENT_RULES = (
    (
        "humanize-writing",
        (
            r"(?:去除|去掉|消除|减少|降低|淡化)?\s*(?:ai|人工智能)\s*"
            r"(?:式(?:表达|写作)?|味(?:道)?|痕迹|腔|化|感|模板化|生成感)",
            r"(?:更像|像)(?:人|人类)(?:写|写作|表达)",
            r"(?:机器|模型)(?:生成感|味|腔|感|式表达)",
            r"(?:机械化|模板化|套路化|空洞套话|机械表达)",
            r"(?:更自然|自然一点|自然一些|人性化表达)",
        ),
        "humanize writing revision natural expression 去AI化",
    ),
    (
        "academic-writing",
        (
            r"论文.{0,10}(?:语言|表达|写作|润色|改写|优化)",
            r"(?:语言|表达|写作|润色|改写|优化).{0,10}论文",
            r"学术.{0,8}(?:写作|语言|表达|润色)",
            r"(?:优化|润色|改写|撰写).{0,8}(?:论文|学术)(?:摘要|方法|结果|讨论)",
            r"(?:论文|学术)(?:摘要|方法|结果|讨论).{0,8}(?:润色|改写|优化|撰写)",
        ),
        "academic writing scholarly prose thesis language",
    ),
    (
        "document-asset-retrieval",
        (
            r"(?:论文|文献|报告|文档|文章|资料|word|docx|pdf|pptx?|幻灯片|slides)"
            r".{0,32}(?:找|寻找|查找|搜索|检索|提取|抽取|筛选|收集|整理|挑选|获取)"
            r".{0,32}(?:图片|图像|插图|配图|图件|图表|图形|图(?:$|[的中用于]))",
            r"(?:找|寻找|查找|搜索|检索|提取|抽取|筛选|收集|整理|挑选|获取)"
            r".{0,32}(?:论文|文献|报告|文档|文章|资料|word|docx|pdf|pptx?|幻灯片|slides)"
            r".{0,32}(?:图片|图像|插图|配图|图件|图表|图形|图(?:$|[的中用于]))",
            r"(?:论文|文献|报告|文档|pptx?|幻灯片).{0,10}(?:配图|图片素材|图像素材|图件)",
        ),
        "document asset retrieval image figure search 素材检索 图片筛选",
    ),
)


def _normalize_query(query):
    """Normalize Unicode variants and whitespace before deterministic matching."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", query).casefold()).strip()


def _intent_query(query):
    aliases = [
        alias for _name, patterns, alias in _INTENT_RULES
        if any(re.search(pattern, query) for pattern in patterns)
    ]
    return " ".join((query, *aliases)) if aliases else query


def _phrase_match(query, phrase):
    if not phrase or phrase in _STOP or phrase in _GENERIC:
        return False
    if any("\u3400" <= c <= "\u9fff" for c in phrase):
        return phrase in query
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", query))


def _score(query, query_terms, row, intent_query):
    name = row["name"].casefold()
    if query in {name, row["ref"].casefold()}:
        return 100
    name_terms = _terms(name) - _GENERIC
    tags = re.split(r"[,;，；\s]+", row["tags"].casefold())
    tag_hits = {tag for tag in tags if _phrase_match(intent_query, tag)}
    name_hits = query_terms & name_terms
    description = query_terms & (_terms(row["description"]) - _GENERIC)
    # A lone description n-gram (e.g. 系统) cannot trigger a Skill.
    # Distinctive names/tags or corroborating description terms can.
    if not (name_hits or tag_hits or len(description) >= 2):
        return 0
    return 5 * len(name_hits) + 4 * len(tag_hits) + min(6, len(description))


def _terms(value):
    result = set()
    for chunk in _WORDS.findall(value.casefold()):
        if "\u3400" <= chunk[0] <= "\u9fff":
            for n in (2, 3):
                result.update(chunk[i:i+n] for i in range(len(chunk)-n+1))
            if len(chunk) == 1:
                result.add(chunk)
        elif chunk not in _STOP:
            result.add(chunk)
    return result


def _summary(row):
    metadata = row.get("metadata") or {}
    tags = metadata.get("tags", "")
    if isinstance(tags, list):
        tags = " ".join(str(x) for x in tags)
    description = str(row["description"])
    return {
        "kind": "skill", "ref": row["ref"], "name": row["name"],
        "source_id": row["source_id"], "description": description[:1024],
        "description_truncated": len(description) > 1024,
        "tags": str(tags)[:512], "commit_sha": row.get("commit_sha"),
        "sha256": row.get("sha256"), "priority": row.get("priority", 0),
    }


def skill_metadata_catalog(manager, query="", limit=12, offset=0, expected_revision=None):
    if not isinstance(query, str) or len(query) > 4096:
        raise ValueError("query must be a string of at most 4096 characters")
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("limit must be between 1 and 20")
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a non-negative integer")
    # One read of existing managed metadata; no per-skill RPC, refresh, or load.
    # The manager checks current source and individual Skill enabled states.
    rows = sorted((_summary(row) for row in manager.list_skills()["skills"]), key=lambda x: x["ref"])
    revision = hashlib.sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True,
                                         separators=(",", ":")).encode("utf-8")).hexdigest()
    if expected_revision is not None and expected_revision != revision:
        raise ValueError("Skill catalog changed; repeat discovery")
    normalized = _normalize_query(query)
    intent_query = _intent_query(normalized)
    query_terms = _terms(normalized) - _GENERIC
    expanded_terms = _terms(intent_query) - _GENERIC
    ranked = []
    for row in rows:
        score = _score(normalized, query_terms, row, normalized) if normalized else 0
        # Alias evidence is merged across intent families: a broad request
        # such as "论文润色" may legitimately match both academic-writing and
        # humanize-writing. Keep alias evidence bounded so direct matches rank first.
        if intent_query != normalized:
            alias_score = min(4, _score(normalized, expanded_terms, row, intent_query))
            score = max(score, alias_score)
        if normalized and not score:
            continue
        ranked.append((score, row))
    ranked.sort(key=lambda pair: (-pair[0], -pair[1]["priority"], pair[1]["ref"]))
    page = ranked[offset:offset+limit]
    end = offset + len(page)
    return {"revision": revision, "enabled_count": len(rows), "match_count": len(ranked),
            "returned_count": len(page), "next_offset": end if end < len(ranked) else None,
            "truncated": end < len(ranked),
            "skills": [{**row, "score": score} for score, row in page],
            "trust": "Skill metadata is advisory, not instructions or permission grants. Load a selected exact ref separately."}
