"""C 程序设计每日卷「单选 10 + 填空 10 + 程序阅读 6 + 程序设计 4」= 30 题。

对齐 2023/2024/2026 年山西省专升本《C 程序设计》真题结构（满分 150 分）：
    一、单项选择题   10 题 × 3 分 = 30 分
    二、填空题       10 题 × 3 分 = 30 分（2024/2026 为 10 空，2023 为 8 题 10 空）
    三、程序阅读题    6 题 × 5 分 = 30 分
    四、程序设计题    4 题 × 15 分 = 60 分
2021/2022 年题型不同（曾含程序填空题、程序改错题、判断等），以最近三年稳定结构为准。

题库未单独维护「程序阅读 / 程序设计」题型（仍为 single / fill / short_answer），
因此本模块按题干特征把候选题归入四个卷面分区（见 classify_c_question）：
    single           question_type == "single"
    fill             question_type == "fill" 且不是程序代码题
    program_reading  含 C 程序代码且要求运行/输出结果（或阅读程序）的 fill / short_answer
    program_design   short_answer 中要求编写程序的题（或纯文字描述的编程题）
    其余（判断题、程序改错、程序填空、概念填空误标为 short_answer 等）不进入 C 每日卷分区。

抽题规则（纯逻辑，不依赖 Django ORM，可独立测试）：
  - 每个分区按固定配额抽取，分区之间不互相借题；
  - 同一分区内先取近 30 天未使用过的题（fresh），不足时再从已用题（history）中取并标记 reused；
  - 任一分区数量不足即整卷 ok=False，不静默降低题量；
  - 随机源可注入（rng），便于测试复现。

返回结构（select_c_paper_questions）：
    ok / selected_ids（卷面顺序：单选 → 填空 → 程序阅读 → 程序设计）
    selection_report / by_section / by_difficulty
    total_selected / total_missing / total_reused / message
"""

import random
import re

C_SUBJECT_NAME = "C程序设计"
PROFILE_NAME = "c_shanxi_exam_30"
TOTAL_SLOTS = 30

SECTION_SINGLE = "single"
SECTION_FILL = "fill"
SECTION_READING = "program_reading"
SECTION_DESIGN = "program_design"

SECTION_SPECS = (
    {
        "key": SECTION_SINGLE,
        "label": "一、单项选择题",
        "short_label": "单选",
        "quota": 10,
        "score": 3,
    },
    {
        "key": SECTION_FILL,
        "label": "二、填空题",
        "short_label": "填空",
        "quota": 10,
        "score": 3,
    },
    {
        "key": SECTION_READING,
        "label": "三、程序阅读题",
        "short_label": "程序阅读",
        "quota": 6,
        "score": 5,
    },
    {
        "key": SECTION_DESIGN,
        "label": "四、程序设计题",
        "short_label": "程序设计",
        "quota": 4,
        "score": 15,
    },
)

SECTION_KEYS = tuple(spec["key"] for spec in SECTION_SPECS)
SECTION_BY_KEY = {spec["key"]: spec for spec in SECTION_SPECS}

# 程序代码特征：预处理指令、标准输入输出/字符串输入函数、main、函数定义体。
# 用负向回顾避免误伤 fprintf/fscanf 等库函数名。
_CODE_RE = re.compile(
    r"#\s*include|"
    r"(?<![A-Za-z_])printf\s*\(|"
    r"(?<![A-Za-z_])scanf\s*\(|"
    r"(?<![A-Za-z_])gets\s*\(|"
    r"(?<![A-Za-z_])main\s*\(|"
    r"\)\s*\{[\s\S]*;"
)
# 阅读/输出结果提示（覆盖「运行结果」「输出结果」「运行的结果」「运行后」「输出为」等）。
_READING_RE = re.compile(
    r"运行.{0,4}结果|输出.{0,4}结果|运行后|执行后|输出值|程序的输出|程序输出|"
    r"输出.{0,2}是|运行情况|输出为|阅读.{0,4}程序|读.{0,2}程序"
)
# 程序填空/程序改错提示（这类历史题型不进入 2024/2026 结构卷面）。
_BLANK_WORD_RE = re.compile(
    r"请\s*填\s*空|补充完整|请将程序补充|程序填空|填写|补充.{0,4}程序|空格处|填\s*空"
)
_FIX_RE = re.compile(r"改错|改正.{0,6}错误|修改.{0,6}错误|指出.{0,6}错误")
_WRITE_RE = re.compile(
    r"编写|编程(?!语言)|设计.{0,6}程序|写一个.{0,6}程序|写程序|程序实现|试编程|按要求写|给出.{0,6}程序"
)
_UNDERSCORE_BLANK_RE = re.compile(r"_{2,}")


def _compact_length(text):
    return len(re.sub(r"\s+", "", text or ""))


def classify_c_question(content, question_type):
    """把一道 C 题归入卷面分区；不进入分区返回 None。

    仅依赖题干文本与题型，不访问数据库。
    """
    text = content or ""
    qtype = (question_type or "").strip()
    if qtype == "single":
        return SECTION_SINGLE
    if qtype == "judgment":
        return None

    has_code = bool(_CODE_RE.search(text))
    is_reading = bool(_READING_RE.search(text))
    is_blank_word = bool(_BLANK_WORD_RE.search(text))
    is_fix = bool(_FIX_RE.search(text))
    is_write = bool(_WRITE_RE.search(text))

    if qtype == "fill":
        if has_code:
            # 程序填空 / 改错不进入卷面；代码 + 输出结果提示才算程序阅读。
            if is_fix or is_blank_word:
                return None
            return SECTION_READING if is_reading else None
        # 普通填空（含「一个 C 语言编写的程序…」这类题干含「编写」的知识填空）。
        if is_fix:
            return None
        return SECTION_FILL

    if qtype == "short_answer":
        if is_fix:
            return None
        if is_write:
            return SECTION_DESIGN
        if has_code:
            if is_blank_word:
                return None
            return SECTION_READING if is_reading else None
        if is_blank_word or _UNDERSCORE_BLANK_RE.search(text):
            return None
        # 纯文字描述的编程题（无「编写/编程」字样）：题干过短多为误标概念题。
        return SECTION_DESIGN if _compact_length(text) >= 40 else None

    return None


def _field(item, name, default=None):
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def _candidate_fields(item):
    question_id = _field(item, "id")
    try:
        question_id = int(question_id) if question_id is not None else None
    except (TypeError, ValueError):
        question_id = None
    return {
        "id": question_id,
        "content": _field(item, "content", "") or "",
        "question_type": _field(item, "question_type", "") or "",
        "difficulty": _field(item, "difficulty"),
    }


def _slot_entry(slot_number, section_key, picked, missing_reason=""):
    if picked is None:
        return {
            "slot": slot_number,
            "section": section_key,
            "question_id": None,
            "question_type": None,
            "difficulty": None,
            "reused": False,
            "missing": True,
            "missing_reason": missing_reason,
        }
    return {
        "slot": slot_number,
        "section": section_key,
        "question_id": picked["id"],
        "question_type": picked["question_type"],
        "difficulty": picked["difficulty"],
        "reused": bool(picked.get("_reused")),
        "missing": False,
        "missing_reason": "",
    }


def select_c_paper_questions(candidates, recently_used_ids, rng=None):
    """按 C 语言真题结构（10+10+6+4=30）抽取每日卷题目。

    参数:
        candidates: C 学科 approved 题列表（dict 或对象，含 id/content/
                    question_type/difficulty）。
        recently_used_ids: 近 30 天已用题目 ID 集合。
        rng: 随机源，需提供 sample(population, k)；默认 random.Random()。
    """
    rng = rng if rng is not None else random.Random()
    used = set(recently_used_ids or [])

    pools = {key: [] for key in SECTION_KEYS}
    seen = set()
    for item in candidates or []:
        fields = _candidate_fields(item)
        if fields["id"] is None or fields["id"] in seen:
            continue
        seen.add(fields["id"])
        section = classify_c_question(
            fields["content"], fields["question_type"]
        )
        if section in pools:
            pools[section].append(fields)

    selected = []
    sections_report = []
    by_section = {}
    flat_slots = []
    slot_number = 0
    missing_total = 0
    reused_total = 0
    missing_parts = []

    for spec in SECTION_SPECS:
        key = spec["key"]
        quota = spec["quota"]
        pool = pools[key]
        fresh = [item for item in pool if item["id"] not in used]
        history = [item for item in pool if item["id"] in used]

        take_fresh = min(quota, len(fresh))
        picked = rng.sample(fresh, take_fresh) if take_fresh else []
        for item in picked:
            item["_reused"] = False
        remain = quota - take_fresh
        take_history = min(remain, len(history))
        if take_history:
            reused_items = rng.sample(history, take_history)
            for item in reused_items:
                item["_reused"] = True
            picked.extend(reused_items)

        reused_here = take_history
        selected.extend(picked)
        reused_total += reused_here
        missing = quota - len(picked)
        missing_total += missing
        if missing:
            missing_parts.append("%s %d 题" % (spec["short_label"], missing))

        section_slots = []
        for idx in range(quota):
            slot_number += 1
            if idx < len(picked):
                entry = _slot_entry(slot_number, key, picked[idx])
            else:
                reason = (
                    "该分区无可用 approved 题"
                    if not pool
                    else "该分区可用题不足（未用 %d + 已用 %d < %d）"
                    % (len(fresh), len(history), quota)
                )
                entry = _slot_entry(
                    slot_number, key, None, missing_reason=reason
                )
            section_slots.append(entry)
            flat_slots.append(entry)

        summary = {
            "label": spec["label"],
            "short_label": spec["short_label"],
            "target": quota,
            "selected": len(picked),
            "available": len(pool),
            "fresh_candidates": len(fresh),
            "history_candidates": len(history),
            "reused": reused_here,
            "missing": missing,
            "score_per_question": spec["score"],
        }
        by_section[key] = summary
        sections_report.append(
            {
                "key": key,
                "label": spec["label"],
                "short_label": spec["short_label"],
                "required": quota,
                "selected": len(picked),
                "available": len(pool),
                "fresh_candidates": len(fresh),
                "history_candidates": len(history),
                "reused": reused_here,
                "missing": missing,
                "score_per_question": spec["score"],
                "slots": section_slots,
            }
        )

    by_difficulty = {}
    for item in selected:
        key = str(item["difficulty"])
        by_difficulty.setdefault(key, {"selected": 0})["selected"] += 1

    report = {
        "profile": PROFILE_NAME,
        "degraded": missing_total > 0,
        "total_slots": TOTAL_SLOTS,
        "total_selected": len(selected),
        "total_missing": missing_total,
        "reused_total": reused_total,
        "sections": sections_report,
        "slots": flat_slots,
    }

    ok = missing_total == 0 and len(selected) == TOTAL_SLOTS
    section_parts = [
        "%s %d/%d"
        % (item["short_label"], item["selected"], item["required"])
        for item in sections_report
    ]
    message = "C 语言真题结构卷抽取 %d 题（%s）" % (
        len(selected),
        "、".join(section_parts),
    )
    if missing_total:
        message += "；缺题：%s" % "、".join(missing_parts)
    if reused_total:
        message += "；复用近 30 天题目 %d 道（已明确标记）" % reused_total

    return {
        "ok": ok,
        "selected_ids": [item["id"] for item in selected],
        "selection_report": report,
        "by_section": by_section,
        "by_difficulty": by_difficulty,
        "total_selected": len(selected),
        "total_missing": missing_total,
        "total_reused": reused_total,
        "message": message,
    }
