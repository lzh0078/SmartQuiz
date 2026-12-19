"""数学每日卷「8 单选 + 5 填空 + 6 解答」抽题算法（6.9.27 初版 6 主题 + 4 附加；6.9.45 对齐山西真题 19 题）。

本模块是纯逻辑：不依赖 Django ORM，不写数据库。输入为题源列表与近 30 天
已用 ID 集合，输出选题顺序、缺槽报告与可追溯的 selection_report。随机源可
注入，便于测试复现。

与 paper_selection.py 的关系
    C 语言及其余学科仍走 paper_selection.select_paper_questions 的
    6/10/4 难度配比（20 题）；本模块只在 subject.name == "数学" 的日常卷启用。

试卷结构（对齐 2021-2026 年山西省专升本《高等数学》真题，19 题 100 分）
    一、单项选择题 8 题（slot 1-8）
    二、填空题     5 题（slot 9-13）
    三、解答题     6 题（slot 14-19）：隐函数求导、极值与单调性、二重积分、
                   无穷级数、概率论、线性代数（与近三年真题解答题主题一致）
    每节内每个槽位对应一个考点范围（知识点按名称 + 可选关键词/排除词收窄）。

配置
    配置来自同目录 math_paper_topics.json（version=2，sections 分组）。
    知识点按「名称」匹配（不硬编码 ID，环境间 ID 不同）。关键词用于在知识点
    内进一步收窄；排除词用于把某类题让给相邻槽位（如填空题把「面积」题让给
    面积槽）。配置读不到或格式非法一律抛 MathTopicConfigError，绝不静默回退
    到旧难度配比逻辑。

槽位筛选规则
    kp_candidates = 命中该槽任一 knowledge_points 的候选题。
    keywords 非空：内容命中任一关键词 → 收窄；全不命中 → 记 keyword_miss，
                   退回整 KP 候选（不减少候选）。
    exclude_keywords 非空：剔除内容命中任一排除词的题；若剔除后为空 →
                   记 keyword_miss 并放弃剔除（保留剔除前候选）。
    排除词只对客观题槽位使用；解答题槽位不使用排除词。

selection_report 字段含义（给人和前端看，不只给内部 id）
    profile:            固定为 "math_shanxi_exam_19"，标明本卷采用的出题模式。
    degraded:           bool，存在缺槽时为 True。
    missing_slots:      没有落到任何题目的槽位 key 列表。
    keyword_miss_slots: 关键词未命中或排除后为空、退回整 KP 的槽位 key 列表。
    sections:           按卷面顺序的三节明细：
        key             single / fill / short_answer
        label           节标题（如「一、单项选择题」）
        required        该节槽位数（8 / 5 / 6）
        selected        该节实际命中数
        slots           该节槽位明细列表（字段同下方 slots 条目）
    slots:              全部 19 个槽位的扁平明细，顺序即卷面顺序。每项含：
        slot            卷面题号（1..19）
        section         single / fill / short_answer
        topic           槽位 key（与配置一致）
        label           考点中文名（与配置一致）
        question_id     命中的题目 ID；缺槽时为 None
        question_type   single / fill / short_answer；缺槽时为 None
        matched_by      "keyword"（关键词命中）或 "knowledge_point"
                        （整 KP / 无关键词 / 关键词未命中回退）
        fallback_level  在 type_preference 中的降级层级，0=首选题型；
                        缺槽时为 None
        reused          bool，是否复用了近 30 天已用过的题
        reuse_reason    复用原因（未复用为空串）
        difficulty      题目难度 1/2/3；缺槽时为 None
        missing         bool，是否缺槽
        missing_reason  缺槽原因；非缺槽为空串
        keywords_used   实际用于收窄的关键词（空表示整 KP）
        exclude_keywords_used 实际用于剔除的排除词（空表示不剔除）
    reused_total:       19 个槽位中复用题的总数。
    total_slots:        配置声明的目标卷面题量（19）。

降级阶梯
    客观题槽位（单选/填空）type_preference 只有本节题型，题源不足时该槽
    标记 missing，不会用别的题型冒充。
    解答题 6 个主题槽按 type_preference 依次尝试 short_answer -> fill -> single。
    同一题型内先取近 30 天未用过的题；不足时才从已用题中取，并标记 reused。
    所有题型都无候选时该槽位标记 missing，绝不跨槽位借题凑数。
"""

import copy
import json
import random
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

PROFILE_NAME = "math_shanxi_exam_19"
MATH_SUBJECT_NAME = "数学"
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "math_paper_topics.json"
CONFIG_VERSION = 2

VALID_QUESTION_TYPES = frozenset(
    {"single", "multiple", "judgment", "fill", "short_answer"}
)
SECTION_TYPES = ("single", "fill", "short_answer")
SECTION_SHORT_LABELS = {
    "single": "选择题",
    "fill": "填空题",
    "short_answer": "解答题",
}


class MathTopicConfigError(Exception):
    """数学试卷配置缺失、无法解析或格式非法。"""


def _normalize_name(value):
    """与 KnowledgePoint.name_normalized 同口径的名称归一化（不引入 ORM）。"""
    value = unicodedata.normalize("NFKC", value or "")
    return re.sub(r"\s+", " ", value).strip().casefold()


def _is_str_list(value, allow_empty=True):
    if not isinstance(value, list):
        return False
    if not allow_empty and not value:
        return False
    return all(isinstance(item, str) and item.strip() for item in value)


def _validate_slot(slot, prefix, seen_keys, section_type):
    if not isinstance(slot, dict):
        raise MathTopicConfigError("%s 必须是对象" % prefix)

    key = slot.get("key")
    if not isinstance(key, str) or not key.strip():
        raise MathTopicConfigError("%s.key 必须是非空字符串" % prefix)
    if key in seen_keys:
        raise MathTopicConfigError("%s.key 重复：%s" % (prefix, key))
    seen_keys.add(key)

    if not isinstance(slot.get("label"), str) or not slot["label"].strip():
        raise MathTopicConfigError("%s.label 必须是非空字符串" % prefix)

    names = slot.get("knowledge_points")
    if not _is_str_list(names, allow_empty=False):
        raise MathTopicConfigError(
            "%s.knowledge_points 必须是非空字符串数组" % prefix
        )

    if "keywords" in slot and not _is_str_list(slot.get("keywords")):
        raise MathTopicConfigError("%s.keywords 必须是字符串数组" % prefix)

    if "exclude_keywords" in slot and not _is_str_list(slot.get("exclude_keywords")):
        raise MathTopicConfigError("%s.exclude_keywords 必须是字符串数组" % prefix)

    types = slot.get("type_preference")
    if (
        not isinstance(types, list)
        or not types
        or not all(item in VALID_QUESTION_TYPES for item in types)
    ):
        raise MathTopicConfigError(
            "%s.type_preference 必须是非空且合法的题型数组" % prefix
        )
    if types[0] != section_type:
        raise MathTopicConfigError(
            "%s.type_preference 首选题型必须是本节题型 %s" % (prefix, section_type)
        )


def validate_config(config):
    """校验试卷配置结构，非法时抛 MathTopicConfigError。"""
    if not isinstance(config, dict):
        raise MathTopicConfigError("数学试卷配置顶层必须是 JSON 对象")

    version = config.get("version")
    if isinstance(version, bool) or version != CONFIG_VERSION:
        raise MathTopicConfigError(
            "数学试卷配置 version 必须为整数 %d" % CONFIG_VERSION
        )

    if not isinstance(config.get("profile"), str) or not config["profile"].strip():
        raise MathTopicConfigError("数学试卷配置 profile 必须是非空字符串")

    total_slots = config.get("total_slots")
    if isinstance(total_slots, bool) or not isinstance(total_slots, int) or total_slots < 1:
        raise MathTopicConfigError("数学试卷配置 total_slots 必须为正整数")

    sections = config.get("sections")
    if not isinstance(sections, list) or not sections:
        raise MathTopicConfigError("数学试卷配置 sections 必须是非空数组")

    seen_keys = set()
    seen_sections = set()
    slot_count = 0
    for index, section in enumerate(sections, start=1):
        prefix = "sections[%d]" % index
        if not isinstance(section, dict):
            raise MathTopicConfigError("%s 必须是对象" % prefix)

        key = section.get("key")
        if key not in SECTION_TYPES:
            raise MathTopicConfigError(
                "%s.key 必须是 %s 之一" % (prefix, "/".join(SECTION_TYPES))
            )
        if key in seen_sections:
            raise MathTopicConfigError("%s.key 重复：%s" % (prefix, key))
        seen_sections.add(key)

        if not isinstance(section.get("label"), str) or not section["label"].strip():
            raise MathTopicConfigError("%s.label 必须是非空字符串" % prefix)

        section_type = section.get("question_type")
        if section_type != key:
            raise MathTopicConfigError(
                "%s.question_type 必须与 key(%s) 一致" % (prefix, key)
            )

        slots = section.get("slots")
        if not isinstance(slots, list) or not slots:
            raise MathTopicConfigError("%s.slots 必须是非空数组" % prefix)
        for slot_index, slot in enumerate(slots, start=1):
            _validate_slot(
                slot,
                "%s.slots[%d]" % (prefix, slot_index),
                seen_keys,
                section_type,
            )
        slot_count += len(slots)

    if total_slots != slot_count:
        raise MathTopicConfigError(
            "total_slots(%d) 必须等于各节槽位数之和(%d)" % (total_slots, slot_count)
        )
    return config


@lru_cache(maxsize=8)
def _load_and_validate(path_str):
    path = Path(path_str)
    if not path.is_file():
        raise MathTopicConfigError("数学试卷配置文件不存在：%s" % path)
    try:
        with path.open("r", encoding="utf-8") as handle:
            config = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MathTopicConfigError(
            "数学试卷配置无法解析：%s（%s）" % (path, exc)
        ) from exc
    validate_config(config)
    return config


def clear_config_cache():
    """清空配置缓存（测试或运维热更新配置时调用）。"""
    _load_and_validate.cache_clear()


def load_math_topic_config(path=None):
    """读取并校验数学试卷配置；返回深拷贝，调用方修改不影响缓存。"""
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    return copy.deepcopy(_load_and_validate(str(config_path)))


def _candidate_fields(item):
    """把候选题标准化为 dict：dict 直接取键，对象取同名属性。"""
    if isinstance(item, dict):
        get = item.get
    else:
        get = lambda key, default=None: getattr(item, key, default)
    knowledge_points = get("knowledge_points", []) or []
    return {
        "id": get("id"),
        "content": get("content", "") or "",
        "question_type": get("question_type"),
        "difficulty": get("difficulty"),
        "knowledge_points": [
            name for name in knowledge_points if isinstance(name, str) and name.strip()
        ],
    }


def _contains_any(content, words):
    norm_content = _normalize_name(content)
    for word in words:
        if word in content or _normalize_name(word) in norm_content:
            return True
    return False


def _slot_candidates(normalized, slot):
    """按槽位配置筛选候选，返回 (候选列表, matched_by, keyword_miss, kp_hit_count)。"""
    kp_names = {_normalize_name(name) for name in slot["knowledge_points"]}
    kp_candidates = [
        item
        for item in normalized
        if kp_names & {_normalize_name(name) for name in item["knowledge_points"]}
    ]
    keywords = list(slot.get("keywords") or [])
    exclude_keywords = list(slot.get("exclude_keywords") or [])

    pool = kp_candidates
    matched_by = "knowledge_point"
    keyword_miss = False

    if keywords:
        hits = [
            item for item in pool if _contains_any(item["content"], keywords)
        ]
        if hits:
            pool = hits
            matched_by = "keyword"
        else:
            keyword_miss = True

    if exclude_keywords and pool:
        kept = [
            item
            for item in pool
            if not _contains_any(item["content"], exclude_keywords)
        ]
        if len(kept) != len(pool):
            if kept:
                pool = kept
            else:
                # 全部被排除 → 放弃剔除，保留整池，并记录关键词未生效
                keyword_miss = True

    return pool, matched_by, keyword_miss, len(kp_candidates)


def _pick_from_pool(pool, used, excluded, rng):
    """题型内先取未用过，再取复用；返回 (题, reused, reason)。"""
    fresh = [
        item for item in pool
        if item["id"] not in used and item["id"] not in excluded
    ]
    history = [
        item for item in pool
        if item["id"] in used and item["id"] not in excluded
    ]
    if fresh:
        return rng.choice(fresh), False, ""
    if history:
        return rng.choice(history), True, "近 30 天候选题已用尽，按规则复用"
    return None, False, ""


def select_math_paper_questions(
    candidates, recently_used_ids, config=None, rng=None
):
    """按数学「8 单选 + 5 填空 + 6 解答」标准卷规则选题。

    参数:
        candidates: 数学 approved 题列表，元素需含 id/content/question_type/
                    difficulty/knowledge_points（知识点「名称」列表）。
        recently_used_ids: 近 30 天已用题目 ID 集合。
        config: 已校验的试卷配置 dict；None 时从 JSON 文件加载。
        rng: 随机源，需提供 choice(population)；默认 random.Random()。

    返回 dict:
        ok / selected_ids（卷面顺序）/ selection_report（见模块 docstring）
        total_selected / total_missing / total_reused / message / by_difficulty
    """
    config = validate_config(config) if config is not None else load_math_topic_config()
    rng = rng if rng is not None else random.Random()
    used = set(recently_used_ids or [])

    normalized = [_candidate_fields(item) for item in (candidates or [])]
    normalized = [item for item in normalized if item["id"] is not None]

    flat_slots = []
    sections_report = []
    missing_slots = []
    keyword_miss_slots = []
    selected = []
    selected_ids = set()
    reused_total = 0
    slot_number = 0

    for section in config["sections"]:
        section_entries = []
        for slot in section["slots"]:
            slot_number += 1
            pool, matched_by, keyword_miss, kp_hit_count = _slot_candidates(
                normalized, slot
            )
            if keyword_miss:
                keyword_miss_slots.append(slot["key"])

            picked = None
            fallback_level = None
            reused = False
            reuse_reason = ""
            for level, question_type in enumerate(slot["type_preference"]):
                type_pool = [
                    item for item in pool
                    if item["question_type"] == question_type
                ]
                picked, reused, reuse_reason = _pick_from_pool(
                    type_pool, used, selected_ids, rng
                )
                if picked is not None:
                    fallback_level = level
                    break

            entry = {
                "slot": slot_number,
                "section": section["key"],
                "topic": slot["key"],
                "label": slot["label"],
                "question_id": None,
                "question_type": None,
                "matched_by": matched_by,
                "fallback_level": fallback_level,
                "reused": reused,
                "reuse_reason": reuse_reason,
                "difficulty": None,
                "missing": picked is None,
                "missing_reason": "",
                "keywords_used": list(slot.get("keywords") or []),
                "exclude_keywords_used": list(slot.get("exclude_keywords") or []),
            }

            if picked is None:
                missing_slots.append(slot["key"])
                entry["missing_reason"] = (
                    "该知识点无 approved 题"
                    if not kp_hit_count
                    else "该主题各题型均无可用候选"
                )
            else:
                entry["question_id"] = picked["id"]
                entry["question_type"] = picked["question_type"]
                entry["difficulty"] = picked["difficulty"]
                selected.append(picked)
                selected_ids.add(picked["id"])
                if reused:
                    reused_total += 1

            section_entries.append(entry)

        sections_report.append(
            {
                "key": section["key"],
                "label": section["label"],
                "required": len(section["slots"]),
                "selected": sum(1 for entry in section_entries if not entry["missing"]),
                "slots": section_entries,
            }
        )
        flat_slots.extend(section_entries)

    by_difficulty = {}
    for item in selected:
        key = str(item["difficulty"])
        by_difficulty.setdefault(key, {"selected": 0})["selected"] += 1

    report = {
        "profile": config.get("profile") or PROFILE_NAME,
        "degraded": bool(missing_slots),
        "missing_slots": missing_slots,
        "keyword_miss_slots": keyword_miss_slots,
        "total_slots": config["total_slots"],
        "total_selected": len(selected),
        "total_missing": len(missing_slots),
        "reused_total": reused_total,
        "sections": sections_report,
        "slots": flat_slots,
    }

    section_parts = [
        "%s %d/%d"
        % (
            SECTION_SHORT_LABELS.get(section["key"], section["key"]),
            section["selected"],
            section["required"],
        )
        for section in sections_report
    ]
    message = "数学标准卷抽取 %d 题（%s）" % (
        len(selected),
        "、".join(section_parts),
    )
    if missing_slots:
        message += "；缺槽：%s" % "、".join(missing_slots)
    if reused_total:
        message += "；复用近 30 天题目 %d 道（已明确标记）" % reused_total

    return {
        "ok": len(selected) > 0,
        "selected_ids": [item["id"] for item in selected],
        "selection_report": report,
        "by_difficulty": by_difficulty,
        "total_selected": len(selected),
        "total_missing": len(missing_slots),
        "total_reused": reused_total,
        "message": message,
    }
