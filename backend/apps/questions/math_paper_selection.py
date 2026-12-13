"""数学每日卷「6 主题槽 + 4 附加题」抽题算法（6.9.27）。

本模块是纯逻辑：不依赖 Django ORM，不写数据库。输入为题源列表与近 30 天
已用 ID 集合，输出选题顺序、缺槽报告与可追溯的 selection_report。随机源可
注入，便于测试复现。

与 paper_selection.py 的关系
    C 语言及其余学科仍走 paper_selection.select_paper_questions 的
    6/10/4 难度配比；本模块只在 subject.name == "数学" 的日常卷启用。

主题配置
    配置来自同目录 math_paper_topics.json，知识点按「名称」匹配（不硬编码
    ID，环境间 ID 不同）。关键词用于在知识点内进一步收窄；关键词为空时
    退化为整知识点。配置读不到或格式非法一律抛 MathTopicConfigError，
    绝不静默回退到旧难度配比逻辑。

selection_report 字段含义（给人和前端看，不只给内部 id）
    profile:            固定为 "math_6_topics"，标明本卷采用的出题模式。
    degraded:           bool，存在主题缺槽或附加题不足时为 True。
    missing_slots:      没有落到任何题目的主题 key 列表。
    slots:              6 个主题槽的明细，顺序即卷面顺序。每项含：
        slot            卷面位置（1..6）
        topic           主题 key（与配置一致）
        label           主题中文名（与配置一致）
        question_id     命中的题目 ID；缺槽时为 None
        question_type   short_answer / fill / single；缺槽时为 None
        matched_by      "keyword"（关键词命中）或 "knowledge_point"
                        （整 KP / 关键词未命中回退）
        fallback_level  在 type_preference 中的降级层级，0=首选短答；
                        缺槽时为 None
        reused          bool，是否复用了近 30 天已用过的题
        reuse_reason    复用原因（未复用为空串）
        difficulty      题目难度 1/2/3；缺槽时为 None
        missing         bool，是否缺槽
        missing_reason  缺槽原因；非缺槽为空串
        keywords_used   实际用于收窄的关键词（空表示整 KP）
    extras:             4 道附加题明细（slot / question_id / question_type /
                        matched_by / fallback_level / reused / reuse_reason /
                        difficulty）。fallback_level=0 表示直接从附加池抽。
    keyword_miss_slots: 关键词未命中、退回整知识点的主题 key 列表。
    extras_missing:     附加题实际缺少数（题源不足时 > 0）。
    reused_total:       主题槽 + 附加题中复用题的总数。
    total_slots:        配置声明的目标卷面题量。

降级阶梯
    每个主题按 type_preference 依次尝试 short_answer -> fill -> single。
    同一题型内先取近 30 天未用过的题；不足时才从已用题中取，并标记 reused。
    三级都无候选时该槽位标记 missing，绝不会跨主题借题凑数。
"""

import copy
import json
import random
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

PROFILE_NAME = "math_6_topics"
MATH_SUBJECT_NAME = "数学"
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "math_paper_topics.json"

VALID_QUESTION_TYPES = frozenset(
    {"single", "multiple", "judgment", "fill", "short_answer"}
)


class MathTopicConfigError(Exception):
    """数学主题配置缺失、无法解析或格式非法。"""


def _normalize_name(value):
    """与 KnowledgePoint.name_normalized 同口径的名称归一化（不引入 ORM）。"""
    value = unicodedata.normalize("NFKC", value or "")
    return re.sub(r"\s+", " ", value).strip().casefold()


def validate_config(config):
    """校验主题配置结构，非法时抛 MathTopicConfigError。"""
    if not isinstance(config, dict):
        raise MathTopicConfigError("数学主题配置顶层必须是 JSON 对象")

    if config.get("version") != 1 or isinstance(config.get("version"), bool):
        raise MathTopicConfigError("数学主题配置 version 必须为整数 1")

    total_slots = config.get("total_slots")
    if isinstance(total_slots, bool) or not isinstance(total_slots, int) or total_slots < 1:
        raise MathTopicConfigError("数学主题配置 total_slots 必须为正整数")

    topic_slots = config.get("topic_slots")
    if not isinstance(topic_slots, list) or not topic_slots:
        raise MathTopicConfigError("数学主题配置 topic_slots 必须是非空数组")

    seen_keys = set()
    for index, slot in enumerate(topic_slots, start=1):
        prefix = "topic_slots[%d]" % index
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
        if not isinstance(names, list) or not names or not all(
            isinstance(name, str) and name.strip() for name in names
        ):
            raise MathTopicConfigError(
                "%s.knowledge_points 必须是非空字符串数组" % prefix
            )

        keywords = slot.get("keywords")
        if not isinstance(keywords, list) or not all(
            isinstance(word, str) and word.strip() for word in keywords
        ):
            raise MathTopicConfigError("%s.keywords 必须是字符串数组" % prefix)

        types = slot.get("type_preference")
        if (
            not isinstance(types, list)
            or not types
            or not all(item in VALID_QUESTION_TYPES for item in types)
        ):
            raise MathTopicConfigError(
                "%s.type_preference 必须是非空且合法的题型数组" % prefix
            )

    extra_slots = config.get("extra_slots")
    if not isinstance(extra_slots, dict):
        raise MathTopicConfigError("数学主题配置 extra_slots 必须是对象")
    count = extra_slots.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise MathTopicConfigError("extra_slots.count 必须为非负整数")
    extra_types = extra_slots.get("type_preference")
    if (
        not isinstance(extra_types, list)
        or not all(item in VALID_QUESTION_TYPES for item in extra_types)
    ):
        raise MathTopicConfigError(
            "extra_slots.type_preference 必须是合法的题型数组"
        )

    if total_slots != len(topic_slots) + count:
        raise MathTopicConfigError(
            "total_slots(%d) 必须等于主题槽数(%d) + 附加题数(%d)"
            % (total_slots, len(topic_slots), count)
        )
    return config


@lru_cache(maxsize=8)
def _load_and_validate(path_str):
    path = Path(path_str)
    if not path.is_file():
        raise MathTopicConfigError("数学主题配置文件不存在：%s" % path)
    try:
        with path.open("r", encoding="utf-8") as handle:
            config = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MathTopicConfigError(
            "数学主题配置无法解析：%s（%s）" % (path, exc)
        ) from exc
    validate_config(config)
    return config


def clear_config_cache():
    """清空配置缓存（测试或运维热更新配置时调用）。"""
    _load_and_validate.cache_clear()


def load_math_topic_config(path=None):
    """读取并校验数学主题配置；返回深拷贝，调用方修改不影响缓存。"""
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
    """按数学 6 主题 + 4 附加题规则选题。

    参数:
        candidates: 数学 approved 题列表，元素需含 id/content/question_type/
                    difficulty/knowledge_points（知识点「名称」列表）。
        recently_used_ids: 近 30 天已用题目 ID 集合。
        config: 已校验的主题配置 dict；None 时从 JSON 文件加载。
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

    slots_report = []
    missing_slots = []
    keyword_miss_slots = []
    selected = []
    selected_ids = set()
    reused_total = 0

    # ---- 第 1~6 题：固定主题槽 ------------------------------------------
    for index, topic in enumerate(config["topic_slots"], start=1):
        slot_key = topic["key"]
        kp_names = {_normalize_name(name) for name in topic["knowledge_points"]}
        kp_candidates = [
            item for item in normalized
            if kp_names & {_normalize_name(name) for name in item["knowledge_points"]}
        ]

        keywords = list(topic.get("keywords") or [])
        matched_by = "knowledge_point"
        if keywords:
            normalized_keywords = [(_normalize_name(word), word) for word in keywords]
            keyword_hits = [
                item for item in kp_candidates
                if any(
                    word in item["content"] or norm in _normalize_name(item["content"])
                    for norm, word in normalized_keywords
                )
            ]
            if keyword_hits:
                matched_by = "keyword"
                candidates_for_slot = keyword_hits
            else:
                keyword_miss_slots.append(slot_key)
                candidates_for_slot = kp_candidates
        else:
            candidates_for_slot = kp_candidates

        picked = None
        fallback_level = None
        reused = False
        reuse_reason = ""
        for level, question_type in enumerate(topic["type_preference"]):
            pool = [
                item for item in candidates_for_slot
                if item["question_type"] == question_type
            ]
            picked, reused, reuse_reason = _pick_from_pool(pool, used, selected_ids, rng)
            if picked is not None:
                fallback_level = level
                break

        entry = {
            "slot": index,
            "topic": slot_key,
            "label": topic["label"],
            "question_id": None,
            "question_type": None,
            "matched_by": matched_by,
            "fallback_level": fallback_level,
            "reused": reused,
            "reuse_reason": reuse_reason,
            "difficulty": None,
            "missing": picked is None,
            "missing_reason": "",
            "keywords_used": keywords,
        }

        if picked is None:
            missing_slots.append(slot_key)
            entry["missing_reason"] = (
                "该知识点无 approved 题"
                if not kp_candidates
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

        slots_report.append(entry)

    # ---- 第 7~10 题：附加题（single/fill），不因主题缺槽而少抽 ----------
    extras_report = []
    extra_config = config["extra_slots"]
    extra_types = set(extra_config["type_preference"])
    extra_pool = [item for item in normalized if item["question_type"] in extra_types]
    extras_missing = 0
    for offset in range(extra_config["count"]):
        picked, reused, reuse_reason = _pick_from_pool(
            extra_pool, used, selected_ids, rng
        )
        slot_number = len(config["topic_slots"]) + offset + 1
        if picked is None:
            extras_missing += 1
            continue
        selected.append(picked)
        selected_ids.add(picked["id"])
        if reused:
            reused_total += 1
        extras_report.append(
            {
                "slot": slot_number,
                "question_id": picked["id"],
                "question_type": picked["question_type"],
                "matched_by": "extra_pool",
                "fallback_level": 0,  # 附加题直接从 single/fill 池抽，无主题降级
                "reused": reused,
                "reuse_reason": reuse_reason,
                "difficulty": picked["difficulty"],
            }
        )

    by_difficulty = {}
    for item in selected:
        key = str(item["difficulty"])
        by_difficulty.setdefault(key, {"selected": 0})["selected"] += 1

    report = {
        "profile": PROFILE_NAME,
        "degraded": bool(missing_slots) or extras_missing > 0,
        "missing_slots": missing_slots,
        "slots": slots_report,
        "extras": extras_report,
        "keyword_miss_slots": keyword_miss_slots,
        "extras_missing": extras_missing,
        "reused_total": reused_total,
        "total_slots": config["total_slots"],
    }

    total_missing = len(missing_slots) + extras_missing
    message = "数学主题模式抽取 %d 题" % len(selected)
    if missing_slots:
        message += "；缺槽主题：%s" % "、".join(missing_slots)
    if extras_missing:
        message += "；附加题缺 %d 题" % extras_missing
    if reused_total:
        message += "；复用近 30 天题目 %d 道（已明确标记）" % reused_total

    return {
        "ok": len(selected) > 0,
        "selected_ids": [item["id"] for item in selected],
        "selection_report": report,
        "by_difficulty": by_difficulty,
        "total_selected": len(selected),
        "total_missing": total_missing,
        "total_reused": reused_total,
        "message": message,
    }
